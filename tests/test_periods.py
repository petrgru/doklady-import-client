"""Accounting-period error detection and policy decisions."""

from __future__ import annotations

from datetime import date

import pytest

from doklady_import.connectors.pohoda.periods import (
    apply_period_policy,
    is_period_error,
)

TODAY = date(2026, 2, 3)


@pytest.mark.parametrize(
    "message",
    [
        "Účetní období nebylo založeno",
        "Ucetni obdobi nebylo zalozeno",
        "Období bylo uzavřeno",
        "Doklad spadá do zamčené period",
        "Accounting period is closed",
    ],
)
def test_detects_period_errors(message: str) -> None:
    assert is_period_error(message) is True


@pytest.mark.parametrize("message", [None, "", "Adresar jiz existuje", "Chyba souboru"])
def test_ignores_other_errors(message: str | None) -> None:
    assert is_period_error(message) is False


def test_keep_policy_reports_plain_error() -> None:
    action = apply_period_policy(
        "keep", "Období bylo uzavřeno", today=TODAY
    )
    assert action.kind == "error"
    assert action.effective_date is None


def test_retry_later_policy_costs_no_attempt() -> None:
    action = apply_period_policy(
        "retry_later", "Období bylo uzavřeno", today=TODAY
    )
    assert action.kind == "retry_later"


def test_shift_policy_moves_to_open_period() -> None:
    action = apply_period_policy(
        "shift_open", "Období bylo uzavřeno", today=TODAY
    )
    assert action.kind == "shift"
    assert action.effective_date == TODAY


def test_non_period_error_never_shifts() -> None:
    action = apply_period_policy("shift_open", "Chybí sklad", today=TODAY)
    assert action.kind == "error"
