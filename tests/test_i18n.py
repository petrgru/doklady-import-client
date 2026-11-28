"""Translation catalogs: compiled, complete in both languages, wired up."""

from __future__ import annotations

import re

from doklady_import import i18n

PO_RE = re.compile(r'^msgid "(.+)"', re.MULTILINE)


def _msgids(language: str) -> set[str]:
    po = i18n.locales_root() / language / "LC_MESSAGES" / "doklady_client.po"
    assert po.is_file(), f"chýbí katalog {po}"
    return set(PO_RE.findall(po.read_text(encoding="utf-8")))


def test_both_catalogs_compiled() -> None:
    for language in i18n.SUPPORTED:
        mo = i18n.locales_root() / language / "LC_MESSAGES" / "doklady_client.mo"
        assert mo.is_file(), f"spustte pybabel compile – chýbí {mo}"


def test_catalog_parity() -> None:
    assert _msgids("cs") == _msgids("en")


def test_czech_translation_active() -> None:
    i18n.install("cs")
    assert i18n.current_language() == "cs"
    assert i18n._("Ukoncit") == "Ukončit"
    assert i18n._("Nastaveni...") == "Nastavení…"


def test_english_translation_active() -> None:
    i18n.install("en")
    assert i18n._("Ukoncit") == "Quit"


def test_detect_language_preference() -> None:
    assert i18n.detect_language("en") == "en"
    assert i18n.detect_language("auto") in i18n.SUPPORTED


def test_tray_labels_are_translatable() -> None:
    # labels come from the catalog, not raw literals
    missing = {
        "Spustit nyni",
        "Pozastavit",
        "Nastaveni...",
        "Logy",
        "Ukoncit",
    } - _msgids("cs")
    assert not missing
