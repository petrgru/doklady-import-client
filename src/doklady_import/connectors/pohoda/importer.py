"""Runs the Pohoda file-based XML import as a background instance.

The Pohoda GUI may stay open: a second instance is spawned for the import as
long as the licence pool has a free connection. ``ProcessRunner`` is
injectable so the whole flow is unit-testable on Linux with a fake CLI.
"""

from __future__ import annotations

import subprocess
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from doklady_import.connectors.pohoda.datapack import DataPackOptions, build_data_pack
from doklady_import.connectors.pohoda.response import ResponseItem, parse_response_pack
from doklady_import.core.api import Batch
from doklady_import.core.config import PohodaSettings


class PohodaError(RuntimeError):
    """Something prevented the import from running."""


class PohodaUnavailable(PohodaError):
    """The executable is missing, crashed or returned no response file."""


class PohodaLicenseBusy(PohodaError):
    """No free concurrent licence – a second instance could not start."""


@dataclass(frozen=True)
class ProcessResult:
    returncode: int
    stderr: str = ""


class ProcessRunner(Protocol):
    def __call__(self, argv: Sequence[str], timeout_s: float) -> ProcessResult: ...


_LICENSE_MARKERS = ("licenc", "licen", "kapacit", "pocet uzivatelu", "license")


def _fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def subprocess_runner(argv: Sequence[str], timeout_s: float) -> ProcessResult:
    """Default runner: no console window, captured output."""
    creation = 0x08000000 if Path(argv[0]).suffix == ".exe" else 0  # CREATE_NO_WINDOW
    try:
        completed = subprocess.run(  # noqa: S603 - argv is our own construction
            argv,
            capture_output=True,
            timeout=timeout_s,
            creationflags=creation,
            check=False,
        )
    except FileNotFoundError as exc:
        raise PohodaUnavailable(f"Pohoda neni nainstalovana: {argv[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise PohodaUnavailable(f"Pohoda import prekrocil cas {timeout_s}s") from exc
    return ProcessResult(
        returncode=completed.returncode,
        stderr=completed.stderr.decode("utf-8", "replace"),
    )


@dataclass(frozen=True)
class ImportOutcome:
    """Per-record results of one dataPack; correlated by local UUID."""

    items: list[ResponseItem]


class PohodaXmlImporter:
    """Builds a dataPack, spawns ``Pohoda.exe /XML`` and parses the response."""

    def __init__(
        self,
        settings: PohodaSettings,
        work_dir: Path,
        runner: ProcessRunner = subprocess_runner,
    ) -> None:
        self._settings = settings
        self._work_dir = work_dir
        self._runner = runner

    @property
    def settings(self) -> PohodaSettings:
        return self._settings

    def build_argv(self, request: Path) -> list[str]:
        argv = [str(self._settings.exe_path), "/XML", str(request)]
        if self._settings.ico:
            argv.append(f"/i:{self._settings.ico}")
        argv.append(f"/db:{self._settings.db_path}")
        return argv

    def import_batch(
        self,
        batch: Batch,
        options: DataPackOptions | None = None,
    ) -> ImportOutcome:
        self._work_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        request = self._work_dir / f"import-{stamp}.xml"
        response = self._work_dir / f"import-{stamp}{self._settings.response_suffix}"
        request.write_text(
            build_data_pack(
                batch.suppliers,
                batch.invoices,
                options,
                batch_ref=f"import-{stamp}",
                ico=self._settings.ico,
            ),
            encoding="windows-1250",
        )
        result = self._runner(self.build_argv(request), self._settings.import_timeout_s)
        if result.returncode != 0:
            folded = _fold(result.stderr)
            if any(marker in folded for marker in _LICENSE_MARKERS):
                raise PohodaLicenseBusy(
                    f"Pohoda nema volnou licenci (navratovy kod {result.returncode})"
                )
            raise PohodaUnavailable(
                f"Pohoda skoncila s kodem {result.returncode}"
                + (f": {result.stderr.strip()[:200]}" if result.stderr.strip() else "")
            )
        if not response.is_file():
            raise PohodaUnavailable(
                f"chybi odpoved importu (navratovy kod {result.returncode})"
            )
        items = parse_response_pack(response.read_text(encoding="windows-1250"))
        if not items:
            raise PohodaUnavailable("prazdna odpoved importu")
        return ImportOutcome(items=items)


def outcome_by_id(outcome: ImportOutcome) -> dict[str, ResponseItem]:
    return {item.correlation_id: item for item in outcome.items}
