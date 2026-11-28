"""Pohoda importer: argv construction, response handling, licence busy."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest

from doklady_import.connectors.pohoda.importer import (
    PohodaLicenseBusy,
    PohodaUnavailable,
    PohodaXmlImporter,
    ProcessResult,
)
from doklady_import.core.api import Batch
from doklady_import.core.config import PohodaSettings

RESPONSE_OK = (
    "<res><responsePackItem id='11111111-1111-1111-1111-111111111111'>"
    "<idInvoice>42</idInvoice></responsePackItem></res>"
)


def _batch() -> Batch:
    return Batch(company_name="F", company_ico="12345678", claimed_at=datetime.now(UTC))


def _settings(tmp_path: Path) -> PohodaSettings:
    return PohodaSettings(
        exe_path=Path("C:/Pohoda/Pohoda.exe"),
        db_path=tmp_path / "data",
        ico="27171456",
    )


def test_argv_contains_xml_switch_and_db() -> None:
    importer = PohodaXmlImporter(_settings(Path("/tmp")), Path("/tmp/work"))
    argv = importer.build_argv(Path("/tmp/work/import.xml"))
    assert argv[0] == "C:/Pohoda/Pohoda.exe"
    assert "/XML" in argv
    assert "/tmp/work/import.xml" in argv
    assert "/i:27171456" in argv
    assert str(argv[-1]).startswith("/db:")


def test_import_writes_request_and_parses_response(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def runner(argv: Sequence[str], timeout_s: float) -> ProcessResult:
        calls.append(list(argv))
        request = Path(argv[2])
        request.with_name(request.stem + ".response.xml").write_text(
            RESPONSE_OK, encoding="windows-1250"
        )
        return ProcessResult(0)

    importer = PohodaXmlImporter(_settings(tmp_path), tmp_path / "work", runner)
    outcome = importer.import_batch(_batch())
    assert [item.correlation_id for item in outcome.items] == [
        "11111111-1111-1111-1111-111111111111"
    ]
    assert outcome.items[0].remote_id == "42"
    assert calls and calls[0][1] == "/XML"


def test_missing_response_raises_unavailable(tmp_path: Path) -> None:
    importer = PohodaXmlImporter(
        _settings(tmp_path),
        tmp_path / "work",
        lambda argv, timeout_s: ProcessResult(0),
    )
    with pytest.raises(PohodaUnavailable, match="odpoved"):
        importer.import_batch(_batch())


def test_license_busy_stderr_maps_to_busy(tmp_path: Path) -> None:
    importer = PohodaXmlImporter(
        _settings(tmp_path),
        tmp_path / "work",
        lambda argv, timeout_s: ProcessResult(2, "Nedostatek licenci pro prihlaseni"),
    )
    with pytest.raises(PohodaLicenseBusy):
        importer.import_batch(_batch())


def test_nonzero_code_maps_to_unavailable(tmp_path: Path) -> None:
    importer = PohodaXmlImporter(
        _settings(tmp_path),
        tmp_path / "work",
        lambda argv, timeout_s: ProcessResult(3, "zkaza parametru"),
    )
    with pytest.raises(PohodaUnavailable, match="kodem 3"):
        importer.import_batch(_batch())


def test_subprocess_runner_missing_exe(tmp_path: Path) -> None:
    settings = PohodaSettings(exe_path=tmp_path / "nope.sh", db_path=tmp_path)
    importer = PohodaXmlImporter(settings, tmp_path / "work")
    with pytest.raises(PohodaUnavailable, match="nainstalovana"):
        importer.import_batch(_batch())
