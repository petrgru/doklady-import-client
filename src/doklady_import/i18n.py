"""Gettext-based localisation (Czech + English) for all user-facing strings.

Catalogs live next to the package in ``locales/<lang>/LC_MESSAGES`` and are
bundled by PyInstaller. UI code must call the imported ``_()``/``ngettext()``
never raw literals, so Babel can extract them (see ``babel.cfg``).
"""

from __future__ import annotations

import gettext
import os
import sys
from pathlib import Path
from typing import Literal

Language = Literal["auto", "cs", "en"]

CATALOG = "doklady_client"
SUPPORTED: tuple[str, ...] = ("cs", "en")
DEFAULT_LANGUAGE = "cs"

_translation: gettext.NullTranslations = gettext.NullTranslations()
_current_language = DEFAULT_LANGUAGE


def locales_root() -> Path:
    """Locales directory, resolved for both source runs and PyInstaller."""
    bundle = getattr(sys, "_MEIPASS", None)
    root = Path(bundle) if bundle else Path(__file__).resolve().parent
    return root / "locales"


def detect_language(preference: Language) -> str:
    """Pick the effective language from the preference, OS and defaults."""
    if preference in SUPPORTED:
        return str(preference)
    if sys.platform == "win32":  # pragma: no cover - Windows only
        primary = _windows_ui_language()
        if primary:
            return primary
    env = os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
    code = env.split(".")[0].split("_")[0].lower()
    return code if code in SUPPORTED else DEFAULT_LANGUAGE


def _windows_ui_language() -> str | None:  # pragma: no cover - Windows only
    import ctypes

    langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()  # type: ignore[attr-defined]
    return {1029: "cs", 1033: "en"}.get(int(langid))


def install(preference: Language = "auto") -> str:
    """Activate the translation for the resolved language; return it."""
    global _translation, _current_language
    language = detect_language(preference)
    try:
        _translation = gettext.translation(
            CATALOG,
            localedir=str(locales_root()),
            languages=[language],
        )
    except OSError:
        _translation = gettext.NullTranslations()
    _current_language = language
    return language


def current_language() -> str:
    return _current_language


def _(message: str) -> str:
    return _translation.gettext(message)


def ngettext(singular: str, plural: str, n: int) -> str:
    return _translation.ngettext(singular, plural, n)
