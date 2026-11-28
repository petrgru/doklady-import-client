"""Accounting-period handling for the year-end boundary.

Pohoda rejects an import whose accounting date falls into a locked period or
an accounting period that was not initialised yet. The connector never
recomputes dates (``kh_date`` is pre-derived by the server) but applies one
of three configurable policies when the ERP reports a period error:

``keep``
    report a plain error – the accountant sees it, opens/reopens the period
    and re-queues the document in the web UI.
``retry_later``
    report ``retry_later`` (costs no automatic attempt) and try again next
    cycle – useful right after the year-end closing.
``shift_open``
    retry the document once with the accounting date moved to *today*
    (normally inside the currently open period) and report the day the ERP
    actually booked on via ``effective_kh_date``.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import date

from doklady_import.core.config import PeriodPolicy

# Pohoda reports the period problem in Czech; matching is case- and
# accent-insensitive so the wording of different versions still matches.
_PERIOD_MARKERS = (
    "ucetni obdobi",
    "obdobi",
    "uzavren",
    "zamcen",
    "period closed",
    "period is closed",
    "accounting period",
)


def _fold(message: str) -> str:
    decomposed = unicodedata.normalize("NFKD", message.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def is_period_error(message: str | None) -> bool:
    if not message:
        return False
    folded = _fold(message)
    return any(marker in folded for marker in _PERIOD_MARKERS)


@dataclass(frozen=True)
class PeriodAction:
    """Verdict for one failed document under the configured policy.

    ``kind`` is ``error`` (counts as an attempt), ``retry_later`` (free)
    or ``shift`` (retry once booked on ``effective_date``).
    """

    kind: str
    message: str
    effective_date: date | None = None


def apply_period_policy(
    policy: PeriodPolicy,
    error_message: str,
    *,
    today: date,
) -> PeriodAction:
    """Decide what to report for a document Pohoda failed to import."""
    if not is_period_error(error_message) or policy == "keep":
        return PeriodAction(kind="error", message=error_message)
    if policy == "retry_later":
        return PeriodAction(kind="retry_later", message=error_message)
    return PeriodAction(kind="shift", message=error_message, effective_date=today)
