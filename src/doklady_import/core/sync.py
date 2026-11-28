"""One sync cycle of one profile: claim -> import -> report.

The engine keeps no document workflow of its own: the server tracks claims
and retries, this module only makes sure every claimed record receives a
result – even when Pohoda or the report call itself failed (``retry_later``
costs no attempt, the watchdog releases anything left dangling).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from pathlib import Path
from time import monotonic
from uuid import UUID

from doklady_import.connectors.base import ErpImporter
from doklady_import.connectors.pohoda.datapack import DataPackOptions
from doklady_import.connectors.pohoda.importer import (
    ImportOutcome,
    PohodaError,
    PohodaLicenseBusy,
    outcome_by_id,
)
from doklady_import.connectors.pohoda.periods import apply_period_policy
from doklady_import.connectors.pohoda.response import ResponseItem
from doklady_import.core.api import (
    AppliedOutcome,
    Batch,
    ConnectorError,
    InvoiceData,
    ServerClient,
    SyncResult,
)
from doklady_import.core.config import Profile
from doklady_import.core.state import StateStore

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass
class CycleSummary:
    """Per-run counters shown in the tray menu and reported via heartbeat."""

    claimed: int = 0
    synced: int = 0
    errors: int = 0
    retry_later: int = 0
    last_error: str | None = None


class SyncEngine:
    """Runs a single claim-import-report cycle for one company profile."""

    def __init__(
        self,
        profile: Profile,
        server: ServerClient,
        importer: ErpImporter,
        state: StateStore,
        *,
        today: Callable[[], date] = date.today,
    ) -> None:
        self._profile = profile
        self._server = server
        self._importer = importer
        self._state = state
        self._today = today

    @property
    def profile(self) -> Profile:
        return self._profile

    def run_once(self) -> CycleSummary:
        summary = CycleSummary()
        started = monotonic()
        try:
            batch = self._server.pending_batch(self._profile.batch_limit)
        except ConnectorError as exc:
            summary.last_error = str(exc)
            self._log("server.unavailable", str(exc))
            return summary
        summary.claimed = len(batch.invoices)
        self._log("batch.claimed", str(summary.claimed))
        if not batch.invoices:
            return summary
        self._download_attachments(batch, summary)
        try:
            outcome = self._importer.import_batch(batch)
        except PohodaError as exc:
            summary.last_error = str(exc)
            self._log(
                "pohoda.license_busy"
                if isinstance(exc, PohodaLicenseBusy)
                else "pohoda.unavailable",
                str(exc),
            )
            results = self._all_retry_later(batch, str(exc))
        else:
            results = self._map_results(batch, outcome, summary)
        self._report(results, summary)
        self._log(
            "batch.finished",
            f"synced={summary.synced} errors={summary.errors}"
            f" retry_later={summary.retry_later}",
            duration_ms=int((monotonic() - started) * 1000),
        )
        return summary

    def heartbeat(self, summary: CycleSummary) -> None:
        try:
            self._server.heartbeat(mode="mserver", last_error=summary.last_error)
        except ConnectorError as exc:
            self._log("heartbeat.failed", str(exc))

    # -- attachments ----------------------------------------------------------

    def _download_attachments(self, batch: Batch, summary: CycleSummary) -> None:
        for invoice in batch.invoices:
            if not invoice.attachment_url:
                continue
            if self._state.attachment_path(str(invoice.id)) is not None:
                continue
            dest = self._attachment_path(invoice)
            try:
                self._server.download_attachment(invoice.attachment_url, dest)
            except ConnectorError as exc:
                self._log(
                    "attachment.failed",
                    str(exc),
                    entity_id=str(invoice.id),
                    ref=invoice.invoice_number,
                )
                summary.last_error = summary.last_error or str(exc)
                continue
            self._state.remember_attachment(str(invoice.id), dest)
            self._log(
                "attachment.saved",
                str(dest),
                entity_id=str(invoice.id),
                ref=invoice.invoice_number,
            )

    def _attachment_path(self, invoice: InvoiceData) -> Path:
        stamp = invoice.delivery_date or invoice.issue_date or self._today()
        name = _safe_name(invoice.invoice_number, str(invoice.id))
        return (
            self._profile.resolved_attachments_dir
            / f"{stamp.year:04d}"
            / f"{stamp.month:02d}"
            / f"{name}.pdf"
        )

    # -- result mapping ---------------------------------------------------------

    def _map_results(
        self, batch: Batch, outcome: ImportOutcome, summary: CycleSummary
    ) -> list[SyncResult]:
        items = outcome_by_id(outcome)
        results: list[SyncResult] = []
        for supplier in batch.suppliers:
            if supplier.id is None:
                continue
            results.append(
                self._supplier_result(supplier.id, items.get(str(supplier.id)), summary)
            )
        for invoice in batch.invoices:
            results.append(
                self._invoice_result(invoice, items.get(str(invoice.id)), summary)
            )
        return results

    def _supplier_result(
        self, supplier_id: UUID, item: ResponseItem | None, summary: CycleSummary
    ) -> SyncResult:
        if item is None:
            summary.retry_later += 1
            return SyncResult(
                entity_type="supplier",
                local_id=supplier_id,
                status="retry_later",
                error_message="Pohoda nevrátila výsledek dodavatele",
            )
        if item.ok and item.remote_id:
            summary.synced += 1
            return SyncResult(
                entity_type="supplier",
                local_id=supplier_id,
                status="synced",
                remote_id=item.remote_id[:64],
            )
        if item.ok:
            # accepted but the response carried no record code – do not report
            # a link we could not use for later updates
            summary.retry_later += 1
            return SyncResult(
                entity_type="supplier",
                local_id=supplier_id,
                status="retry_later",
                error_message="Pohoda nevrátila kód dodavatele",
            )
        summary.errors += 1
        return SyncResult(
            entity_type="supplier",
            local_id=supplier_id,
            status="error",
            error_message=(item.message or "chyba importu dodavatele")[:500],
        )

    def _invoice_result(
        self, invoice: InvoiceData, item: ResponseItem | None, summary: CycleSummary
    ) -> SyncResult:
        if item is None:
            summary.retry_later += 1
            return SyncResult(
                entity_type="invoice",
                local_id=invoice.id,
                status="retry_later",
                error_message="Pohoda nevrátila výsledek dokladu",
            )
        if item.ok:
            summary.synced += 1
            return SyncResult(
                entity_type="invoice",
                local_id=invoice.id,
                status="synced",
                remote_id=item.remote_id[:64] if item.remote_id else None,
                remote_number=self._document_number(invoice, item),
            )
        action = apply_period_policy(
            self._profile.period_policy,
            item.message or "chyba importu dokladu",
            today=self._today(),
        )
        if action.kind == "retry_later":
            summary.retry_later += 1
            return SyncResult(
                entity_type="invoice",
                local_id=invoice.id,
                status="retry_later",
                error_message=action.message[:500],
            )
        if action.kind == "shift" and action.effective_date is not None:
            return self._retry_shifted(invoice, action.effective_date, action.message, summary)
        summary.errors += 1
        summary.last_error = summary.last_error or action.message
        return SyncResult(
            entity_type="invoice",
            local_id=invoice.id,
            status="error",
            error_message=action.message[:500],
        )

    def _retry_shifted(
        self,
        invoice: InvoiceData,
        effective: date,
        original_message: str,
        summary: CycleSummary,
    ) -> SyncResult:
        """One retry with the accounting date moved into the open period."""
        single = Batch(
            company_name=self._profile.name,
            company_ico="",
            claimed_at=datetime.now(UTC),
            suppliers=[],
            invoices=[invoice],
        )
        options = replace(
            DataPackOptions.from_settings(self._importer.settings),
            accounting_date_override=effective,
        )
        try:
            outcome = self._importer.import_batch(single, options)
        except PohodaError as exc:
            summary.errors += 1
            return SyncResult(
                entity_type="invoice",
                local_id=invoice.id,
                status="error",
                error_message=(f"{original_message}; posun {effective}: {exc}")[:500],
            )
        item = outcome_by_id(outcome).get(str(invoice.id))
        if item is None or not item.ok:
            summary.errors += 1
            detail = item.message if item is not None and item.message else original_message
            return SyncResult(
                entity_type="invoice",
                local_id=invoice.id,
                status="error",
                error_message=(f"{detail} (posun {effective} selhal)")[:500],
            )
        summary.synced += 1
        return SyncResult(
            entity_type="invoice",
            local_id=invoice.id,
            status="synced",
            remote_id=item.remote_id[:64] if item.remote_id else None,
            remote_number=self._document_number(invoice, item),
            effective_kh_date=effective,
        )

    @staticmethod
    def _document_number(invoice: InvoiceData, item: ResponseItem) -> str:
        """Pohoda assigns its own number; when the response omits it we keep
        the server-side number so the accountant can still do the pairing."""
        number = item.remote_id or invoice.external_number or invoice.invoice_number
        return (number or str(invoice.id))[:64]

    def _all_retry_later(self, batch: Batch, reason: str) -> list[SyncResult]:
        results = [
            SyncResult(
                entity_type="invoice",
                local_id=invoice.id,
                status="retry_later",
                error_message=reason[:500],
            )
            for invoice in batch.invoices
        ]
        results += [
            SyncResult(
                entity_type="supplier",
                local_id=supplier.id,
                status="retry_later",
                error_message=reason[:500],
            )
            for supplier in batch.suppliers
            if supplier.id is not None
        ]
        return results

    # -- reporting ------------------------------------------------------------

    def _report(self, results: list[SyncResult], summary: CycleSummary) -> None:
        try:
            applied = self._server.sync_results(results)
        except ConnectorError as exc:
            # the claim stays until the watchdog releases it – surface it loudly
            summary.last_error = str(exc)
            self._log("report.failed", str(exc))
            return
        for outcome in applied:
            self._log_applied(outcome)

    def _log_applied(self, outcome: AppliedOutcome) -> None:
        if outcome.ok:
            return
        self._log(
            "report.rejected",
            outcome.detail or "odmítnuto serverem",
            entity_id=str(outcome.local_id),
            ref=outcome.entity_type,
        )

    def _log(
        self,
        event: str,
        message: str | None,
        *,
        entity_id: str | None = None,
        ref: str | None = None,
        status: str | None = None,
        duration_ms: int | None = None,
    ) -> None:
        self._state.log(
            self._profile.name,
            event,
            entity_id=entity_id,
            ref=ref,
            status=status,
            message=message,
            duration_ms=duration_ms,
        )


def _safe_name(value: str | None, fallback: str) -> str:
    cleaned = _UNSAFE.sub("_", value or "")
    return cleaned or fallback
