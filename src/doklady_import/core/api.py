"""HTTP client for the Doklady Import server connector API.

Mirrors the backend contract from ``docs/erp-connector.md`` 1:1 (schemas of
``app.models``); extra fields are ignored on purpose so a newer server stays
compatible. All requests carry the company ``X-API-Key`` header.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import TracebackType
from typing import Literal, Self
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from doklady_import import __version__


class _Lenient(BaseModel):
    model_config = ConfigDict(extra="ignore")


class SupplierBankAccountData(_Lenient):
    account: str | None = None
    iban: str | None = None


class SupplierData(_Lenient):
    id: UUID | None = None
    erp_remote_id: str | None = None
    name: str | None = None
    ico: str | None = None
    dic: str | None = None
    email: str | None = None
    bank_accounts: list[SupplierBankAccountData] = Field(default_factory=list)


class InvoiceData(_Lenient):
    id: UUID
    invoice_number: str | None = None
    variable_symbol: str | None = None
    document_type: str | None = None
    issue_date: date | None = None
    delivery_date: date | None = None
    due_date: date | None = None
    kh_date: date | None = None
    payment_method: str | None = None
    currency: str | None = None
    total_price: Decimal | None = None
    total_vat: Decimal | None = None
    total_without_vat: Decimal | None = None
    vat_items: list[dict[str, object]] = Field(default_factory=list)
    supplier: SupplierData
    erp_remote_id: str | None = None
    external_number: str | None = None
    retry_count: int = 0
    attachment_url: str | None = None
    # user-selected accounting prefix / VAT classification code (None = the
    # ERP's own per-company default applies); the document detail URL goes
    # into the ERP's internal note (intNote)
    erp_accounting_code: str | None = None
    erp_classification_vat_code: str | None = None
    document_url: str | None = None


class Batch(_Lenient):
    company_name: str
    company_ico: str
    claimed_at: datetime
    suppliers: list[SupplierData] = Field(default_factory=list)
    invoices: list[InvoiceData] = Field(default_factory=list)


class SyncResult(BaseModel):
    """One connector verdict; ``effective_kh_date`` marks a period shift."""

    entity_type: Literal["invoice", "supplier"]
    local_id: UUID
    status: Literal["synced", "error", "retry_later"]
    remote_id: str | None = Field(default=None, max_length=64)
    remote_number: str | None = Field(default=None, max_length=64)
    error_message: str | None = Field(default=None, max_length=500)
    effective_kh_date: date | None = None

    def wire(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude_none=True)


class AppliedOutcome(_Lenient):
    local_id: UUID
    entity_type: str
    ok: bool
    detail: str | None = None


class ConnectorError(RuntimeError):
    """Base class for every connector-side failure."""


class ApiError(ConnectorError):
    """The server answered with a non-success status.

    ``retry_after_s`` carries the server's rate-limit backoff (429 +
    ``Retry-After``) so the caller can wait instead of hammering on.
    """

    def __init__(
        self, status_code: int, detail: str, retry_after_s: int | None = None
    ) -> None:
        super().__init__(f"HTTP {status_code}: {detail}")
        self.status_code = status_code
        self.detail = detail
        self.retry_after_s = retry_after_s


def _retry_after_s(response: httpx.Response) -> int | None:
    """Seconds from a 429's Retry-After header (date form ignored, clamped)."""
    if response.status_code != 429:
        return None
    try:
        seconds = int(response.headers.get("Retry-After", ""))
    except ValueError:
        return None
    return max(0, min(seconds, 86_400))


class NetworkError(ConnectorError):
    """Server unreachable / timed out – retried without penalty."""


class ServerClient:
    """Small typed facade over the erp-connector + data APIs."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"X-API-Key": api_key, "User-Agent": f"doklady-client/{__version__}"},
            timeout=timeout_s,
            transport=transport,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    # -- erp-connector ------------------------------------------------------

    def pending_batch(self, limit: int = 50) -> Batch:
        payload = self._request(
            "GET", "/api/v1/erp-connector/pending-batch", params={"limit": limit}
        )
        return _parse(Batch, payload)

    def sync_results(self, results: list[SyncResult]) -> list[AppliedOutcome]:
        payload = self._request(
            "POST",
            "/api/v1/erp-connector/sync-results",
            json={"results": [item.wire() for item in results]},
        )
        parsed = _parse(_Results, payload)
        return parsed.applied

    def heartbeat(
        self,
        *,
        mode: str,
        queue_size: int | None = None,
        last_error: str | None = None,
    ) -> None:
        self._request(
            "POST",
            "/api/v1/erp-connector/heartbeat",
            json={
                "system": "pohoda",
                "version": __version__,
                "mode": mode,
                "queue_size": queue_size,
                "last_error": last_error,
            },
            expect=204,
        )

    # -- data API ------------------------------------------------------------

    def download_attachment(self, attachment_url: str, dest: Path) -> Path:
        response = self._raw("GET", attachment_url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        tmp.write_bytes(response.content)
        tmp.replace(dest)
        return dest

    def test_connection(self) -> None:
        """Valid key + reachable server == 204 from the heartbeat endpoint."""
        self.heartbeat(mode="test")

    # -- plumbing -------------------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str | int | float | bool | None] | None = None,
        json: object | None = None,
        expect: int | None = None,
    ) -> object:
        response = self._raw(method, path, params=params, json=json)
        if expect is not None:
            if response.status_code != expect:
                raise ApiError(
                    response.status_code,
                    _error_detail(response),
                    _retry_after_s(response),
                )
            return None
        if response.status_code >= 400:
            raise ApiError(
                response.status_code, _error_detail(response), _retry_after_s(response)
            )
        body: object = response.json()
        return body

    def _raw(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str | int | float | bool | None] | None = None,
        json: object | None = None,
    ) -> httpx.Response:
        try:
            return self._client.request(method, path, params=params, json=json)
        except httpx.TransportError as exc:
            raise NetworkError(f"{method} {path}: {exc}") from exc


class _Results(_Lenient):
    applied: list[AppliedOutcome] = Field(default_factory=list)


def _error_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:300]
    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list) and detail:
        first = detail[0]
        if isinstance(first, dict):
            return str(first.get("msg") or first)
    return response.text[:300]


def _parse[T: BaseModel](model: type[T], payload: object) -> T:
    try:
        return model.model_validate(payload)
    except (ValidationError, TypeError) as exc:
        raise ConnectorError(f"prekvapiva odpoved serveru: {exc}") from exc
