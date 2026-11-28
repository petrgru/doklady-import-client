"""SyncEngine: claim -> import -> report with fake server + fake Pohoda."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx

from doklady_import.connectors.pohoda.datapack import DataPackOptions
from doklady_import.connectors.pohoda.importer import (
    ImportOutcome,
    PohodaLicenseBusy,
    PohodaXmlImporter,
    ProcessResult,
)
from doklady_import.connectors.pohoda.response import ResponseItem
from doklady_import.core.api import ServerClient
from doklady_import.core.config import PohodaSettings, Profile
from doklady_import.core.state import StateStore
from doklady_import.core.sync import SyncEngine

SUPPLIER_ID = UUID("33333333-3333-3333-3333-333333333333")
INVOICE_ID = UUID("11111111-1111-1111-1111-111111111111")
TODAY = date(2026, 2, 3)

# FakeImporter overrides import_batch, so the real runner never fires
def _ignore_runner(argv: Sequence[str], timeout_s: float) -> ProcessResult:
    return ProcessResult(0)

BATCH_JSON: dict[str, object] = {
    "company_name": "Firma s.r.o.",
    "company_ico": "27171456",
    "claimed_at": datetime.now(UTC).isoformat(),
    "suppliers": [
        {
            "id": str(SUPPLIER_ID),
            "name": "Dodavatel a.s.",
            "ico": "12345678",
            "bank_accounts": [],
        }
    ],
    "invoices": [
        {
            "id": str(INVOICE_ID),
            "invoice_number": "2026001",
            "kh_date": "2026-01-31",
            "total_price": 1210.5,
            "supplier": {"name": "Dodavatel a.s.", "ico": "12345678"},
        }
    ],
}


class FakeImporter(PohodaXmlImporter):
    """Returns canned outcomes; records options of every call."""

    def __init__(self, outcomes: Sequence[ImportOutcome | Exception]) -> None:
        super().__init__(
            PohodaSettings(db_path=Path("C:/data")), Path("work"), _ignore_runner
        )
        self.outcomes = list(outcomes)
        self.calls: list[DataPackOptions | None] = []

    def import_batch(
        self, batch: object, options: DataPackOptions | None = None
    ) -> ImportOutcome:
        self.calls.append(options)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _outcome(items: list[ResponseItem]) -> ImportOutcome:
    return ImportOutcome(items=items)


def _engine(
    tmp_path: Path,
    outcomes: Sequence[ImportOutcome | Exception],
    *,
    period_policy: str = "keep",
    sync_results: object = None,
) -> tuple[SyncEngine, FakeImporter, list[dict[str, Any]]]:
    profile = Profile(
        name="Firma",
        period_policy=period_policy,
        pohoda=PohodaSettings(db_path=tmp_path / "data"),
    )
    importer = FakeImporter(outcomes)
    requests: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        requests.append({"path": request.url.path, "body": body})
        if request.url.path.endswith("pending-batch"):
            return httpx.Response(200, json=BATCH_JSON)
        return httpx.Response(200, json=sync_results or {"applied": []})

    server = ServerClient(
        "https://erp.test", "klic", transport=httpx.MockTransport(handler)
    )
    engine = SyncEngine(
        profile, server, importer, StateStore(tmp_path / "state.sqlite3"), today=lambda: TODAY
    )
    return engine, importer, requests


def _applied_ok() -> dict[str, object]:
    return {
        "applied": [
            {"local_id": str(i), "entity_type": t, "ok": True}
            for i, t in [
                (INVOICE_ID, "invoice"),
                (SUPPLIER_ID, "supplier"),
            ]
        ]
    }


def test_happy_path_reports_synced(tmp_path: Path) -> None:
    outcomes = [
        _outcome(
            [
                ResponseItem(str(SUPPLIER_ID), ok=True, remote_id="777"),
                ResponseItem(str(INVOICE_ID), ok=True, remote_id="1234"),
            ]
        )
    ]
    engine, _, requests = _engine(tmp_path, outcomes, sync_results=_applied_ok())
    summary = engine.run_once()
    assert (summary.claimed, summary.synced, summary.errors, summary.retry_later) == (1, 2, 0, 0)
    report = next(r for r in requests if str(r["path"]).endswith("sync-results"))
    results = report["body"]["results"]
    by_id = {row["local_id"]: row for row in results}
    assert by_id[str(INVOICE_ID)]["status"] == "synced"
    assert by_id[str(INVOICE_ID)]["remote_number"] == "1234"
    assert by_id[str(SUPPLIER_ID)]["status"] == "synced"
    assert by_id[str(SUPPLIER_ID)]["remote_id"] == "777"


def test_license_busy_reports_retry_later_without_attempt(tmp_path: Path) -> None:
    engine, _, requests = _engine(
        tmp_path, [PohodaLicenseBusy("obsazeno")], sync_results=_applied_ok()
    )
    summary = engine.run_once()
    assert summary.errors == 0
    report = next(r for r in requests if str(r["path"]).endswith("sync-results"))
    results = report["body"]["results"]
    assert {row["status"] for row in results} == {"retry_later"}


def test_period_error_keep_policy_reports_error(tmp_path: Path) -> None:
    outcomes = [
        _outcome(
            [
                ResponseItem(str(SUPPLIER_ID), ok=True, remote_id="777"),
                ResponseItem(str(INVOICE_ID), ok=False, message="Účetní období nebylo založeno"),
            ]
        )
    ]
    engine, importer, requests = _engine(
        tmp_path, outcomes, period_policy="keep", sync_results=_applied_ok()
    )
    summary = engine.run_once()
    assert summary.errors == 1
    report = next(r for r in requests if str(r["path"]).endswith("sync-results"))
    invoice_row = next(
        row for row in report["body"]["results"] if row["local_id"] == str(INVOICE_ID)
    )
    assert invoice_row["status"] == "error"
    assert len(importer.calls) == 1  # no retry


def test_period_shift_policy_retries_with_open_date(tmp_path: Path) -> None:
    outcomes = [
        _outcome(
            [
                ResponseItem(str(SUPPLIER_ID), ok=True, remote_id="777"),
                ResponseItem(str(INVOICE_ID), ok=False, message="Období bylo uzavřeno"),
            ]
        ),
        _outcome([ResponseItem(str(INVOICE_ID), ok=True, remote_id="1234")]),
    ]
    engine, importer, requests = _engine(
        tmp_path,
        outcomes,
        period_policy="shift_open",
        sync_results=_applied_ok(),
    )
    summary = engine.run_once()
    assert summary.synced == 2 and summary.errors == 0
    assert len(importer.calls) == 2
    assert importer.calls[1] is not None
    assert importer.calls[1].accounting_date_override == TODAY
    report = next(r for r in requests if str(r["path"]).endswith("sync-results"))
    invoice_row = next(
        row for row in report["body"]["results"] if row["local_id"] == str(INVOICE_ID)
    )
    assert invoice_row["status"] == "synced"
    assert invoice_row["effective_kh_date"] == TODAY.isoformat()


def test_period_shift_retry_failure_reports_error(tmp_path: Path) -> None:
    outcomes = [
        _outcome([ResponseItem(str(INVOICE_ID), ok=False, message="Období bylo uzavřeno")]),
        _outcome(
            [ResponseItem(str(INVOICE_ID), ok=False, message="Období bylo uzavřeno")]
        ),
    ]
    engine, _, requests = _engine(
        tmp_path,
        outcomes,
        period_policy="shift_open",
        sync_results=_applied_ok(),
    )
    summary = engine.run_once()
    assert summary.errors == 1
    report = next(r for r in requests if str(r["path"]).endswith("sync-results"))
    row = next(
        row for row in report["body"]["results"] if row["local_id"] == str(INVOICE_ID)
    )
    assert row["status"] == "error"
    assert "selhal" in row["error_message"]


def test_missing_response_item_is_retry_later(tmp_path: Path) -> None:
    outcomes = [_outcome([ResponseItem("jine-id", ok=True, remote_id="1")])]
    engine, _, _ = _engine(tmp_path, outcomes, sync_results=_applied_ok())
    summary = engine.run_once()
    assert summary.retry_later == 2


def test_report_failure_surfaces_error(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("pending-batch"):
            return httpx.Response(200, json=BATCH_JSON)
        return httpx.Response(500, json={"detail": "patrol"})

    profile = Profile(name="F", pohoda=PohodaSettings(db_path=tmp_path / "data"))
    importer = FakeImporter(
        [_outcome([ResponseItem(str(INVOICE_ID), ok=True, remote_id="1")])]
    )
    engine = SyncEngine(
        profile,
        ServerClient("https://erp.test", "k", transport=httpx.MockTransport(handler)),
        importer,
        StateStore(tmp_path / "state.sqlite3"),
        today=lambda: TODAY,
    )
    summary = engine.run_once()
    assert summary.last_error is not None
    assert "patrol" in summary.last_error


def test_heartbeat_sends_last_error(tmp_path: Path) -> None:
    captured: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            captured.append(json.loads(request.content))
            return httpx.Response(204)
        return httpx.Response(
            200,
            json={
                "company_name": "F",
                "company_ico": "12345678",
                "claimed_at": datetime.now(UTC).isoformat(),
            },
        )

    profile = Profile(name="F", pohoda=PohodaSettings(db_path=tmp_path / "data"))
    engine = SyncEngine(
        profile,
        ServerClient("https://erp.test", "k", transport=httpx.MockTransport(handler)),
        FakeImporter([]),
        StateStore(tmp_path / "state.sqlite3"),
        today=lambda: TODAY,
    )
    engine.heartbeat(engine.run_once())
    assert captured[0]["system"] == "pohoda"


def test_empty_batch_finishes_clean(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "company_name": "F",
                "company_ico": "12345678",
                "claimed_at": datetime.now(UTC).isoformat(),
            },
        )

    profile = Profile(name="F", pohoda=PohodaSettings(db_path=tmp_path / "data"))
    engine = SyncEngine(
        profile,
        ServerClient("https://erp.test", "k", transport=httpx.MockTransport(handler)),
        FakeImporter([]),
        StateStore(tmp_path / "state.sqlite3"),
        today=lambda: TODAY,
    )
    summary = engine.run_once()
    assert summary.claimed == 0


def test_server_unavailable_is_retry_later_semantics(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("dočasně nedostupný", request=request)

    profile = Profile(name="F", pohoda=PohodaSettings(db_path=tmp_path / "data"))
    engine = SyncEngine(
        profile,
        ServerClient("https://erp.test", "k", transport=httpx.MockTransport(handler)),
        FakeImporter([]),
        StateStore(tmp_path / "state.sqlite3"),
        today=lambda: TODAY,
    )
    summary = engine.run_once()
    assert summary.last_error is not None
    assert summary.claimed == 0
