"""ServerClient against a mocked httpx transport (contract of docs/erp-connector.md)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from doklady_import.core.api import (
    ApiError,
    Batch,
    ConnectorError,
    NetworkError,
    ServerClient,
    SyncResult,
)

SUPPLIER_ID = UUID("33333333-3333-3333-3333-333333333333")
INVOICE_ID = UUID("11111111-1111-1111-1111-111111111111")

BATCH_JSON: dict[str, object] = {
    "company_name": "Firma s.r.o.",
    "company_ico": "27171456",
    "claimed_at": datetime.now(UTC).isoformat(),
    "suppliers": [
        {
            "id": str(SUPPLIER_ID),
            "erp_remote_id": None,
            "name": "Dodavatel a.s.",
            "ico": "12345678",
            "dic": "CZ12345678",
            "email": None,
            "bank_accounts": [{"account": "123456/0100", "iban": None}],
            "created_at": "2026-01-01T00:00:00+00:00",
            "updated_at": "2026-01-01T00:00:00+00:00",
        }
    ],
    "invoices": [
        {
            "id": str(INVOICE_ID),
            "invoice_number": "2026001",
            "variable_symbol": "2026001",
            "document_type": "invoice",
            "issue_date": "2026-01-10",
            "delivery_date": "2026-01-09",
            "due_date": "2026-01-24",
            "kh_date": "2026-01-31",
            "payment_method": "splatna",
            "currency": "CZK",
            "total_price": 12100.0,
            "total_vat": 2100.0,
            "total_without_vat": 10000.0,
            "vat_items": [{"rate": 21, "base": 10000, "amount": 2100}],
            "supplier": {"name": "Dodavatel a.s.", "ico": "12345678"},
            "erp_remote_id": None,
            "external_number": None,
            "retry_count": 1,
            "attachment_url": "/api/v1/data/invoices/11111111-1111-1111-1111-111111111111/file",
            "notes": None,
            "items": [{"text": "polozka", "quantity": 1, "unit_price": 10000}],
            "extra": {"je-neco-navic": True},
        }
    ],
}


def make_client(
    handler: Callable[[httpx.Request], httpx.Response], api_key: str = "klic"
) -> ServerClient:
    return ServerClient(
        "https://erp.example.test", api_key, transport=httpx.MockTransport(handler)
    )


def test_pending_batch_parses_and_ignores_extras() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.url.path == "/api/v1/erp-connector/pending-batch"
        assert request.headers["X-API-Key"] == "klic"
        return httpx.Response(200, json=BATCH_JSON)

    with make_client(handler) as client:
        batch = client.pending_batch(limit=10)
    assert seen[0].url.params["limit"] == "10"
    assert isinstance(batch, Batch)
    assert batch.company_ico == "27171456"
    assert batch.invoices[0].total_price == 12100
    assert batch.invoices[0].kh_date is not None
    assert batch.suppliers[0].bank_accounts[0].account == "123456/0100"


def test_sync_results_sends_wire_format() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "applied": [
                    {
                        "local_id": str(INVOICE_ID),
                        "entity_type": "invoice",
                        "ok": True,
                        "detail": None,
                    },
                    {
                        "local_id": str(SUPPLIER_ID),
                        "entity_type": "supplier",
                        "ok": False,
                        "detail": "neznam ID",
                    },
                ]
            },
        )

    result = SyncResult(
        entity_type="invoice",
        local_id=INVOICE_ID,
        status="synced",
        remote_id="123",
        remote_number="001",
        effective_kh_date=None,
    )
    with make_client(handler) as client:
        applied = client.sync_results([result])
    body = captured["body"]
    assert isinstance(body, dict)
    sent = body["results"][0]
    assert sent["local_id"] == str(INVOICE_ID)
    assert "effective_kh_date" not in sent  # None values are omitted
    assert [o.ok for o in applied] == [True, False]
    assert applied[1].detail == "neznam ID"


def test_heartbeat_sends_system_and_version() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content)
        return httpx.Response(204)

    with make_client(handler) as client:
        client.heartbeat(mode="mserver", queue_size=3)
    assert captured["path"] == "/api/v1/erp-connector/heartbeat"
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["system"] == "pohoda"
    assert body["mode"] == "mserver"
    assert body["queue_size"] == 3


def test_api_error_detail_from_server() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "Neplatny API klic"})

    with make_client(handler, api_key="spatny") as client:
        with pytest.raises(ApiError) as exc_info:
            client.pending_batch()
    assert exc_info.value.status_code == 401
    assert "Neplatny API klic" in str(exc_info.value)


def test_rate_limit_carries_retry_after() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            429,
            json={"detail": "errors.rate_limited|30"},
            headers={"Retry-After": "30"},
        )

    with make_client(handler) as client:
        with pytest.raises(ApiError) as exc_info:
            client.pending_batch()
    assert exc_info.value.status_code == 429
    assert exc_info.value.retry_after_s == 30


def test_retry_after_absent_on_other_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "Neplatny API klic"})

    with make_client(handler, api_key="spatny") as client:
        with pytest.raises(ApiError) as exc_info:
            client.pending_batch()
    assert exc_info.value.retry_after_s is None


def test_network_error_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("odmitnuto", request=request)

    with make_client(handler) as client:
        with pytest.raises(NetworkError):
            client.heartbeat(mode="mserver")


def test_unexpected_payload_raises_connector_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"nesmysl": True})

    with make_client(handler) as client:
        with pytest.raises(ConnectorError):
            client.pending_batch()


def test_download_attachment_atomic(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"%PDF-1.4 data")

    dest = tmp_path / "a" / "faktura.pdf"
    with make_client(handler) as client:
        client.download_attachment("/api/v1/data/invoices/1/file", dest)
    assert dest.read_bytes() == b"%PDF-1.4 data"
    assert not list(dest.parent.glob("*.part"))
