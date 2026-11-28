"""Entry-point behaviour, incl. windowed EXE (no stdout/stderr at all)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from doklady_import.__main__ import main


def _no_streams(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdout", None, raising=False)
    monkeypatch.setattr(sys, "stderr", None, raising=False)


def _no_dialogs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Force the no-console path to fall back to logging only."""
    monkeypatch.setitem(sys.modules, "tkinter", None)


def test_version_without_console(
    app_dirs: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_streams(monkeypatch)
    assert main(["--version"]) == 0


def test_once_without_profiles_headless(
    app_dirs: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Frozen windowed build + no config: exit 2, no AttributeError."""
    _no_streams(monkeypatch)
    _no_dialogs(monkeypatch)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert main(["--once"]) == 2


def test_invalid_config_headless(
    app_dirs: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    from doklady_import.core.config import config_path

    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().write_text("[profiles]\nname = 5\n", encoding="utf-8")
    _no_streams(monkeypatch)
    _no_dialogs(monkeypatch)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert main(["--once"]) == 2


def test_first_gui_start_opens_settings(
    app_dirs: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No config + plain start: the settings dialog is shown, then exit 0."""
    _no_streams(monkeypatch)
    opened: list[bool] = []

    def fake_open_dialog(settings: Any, store: Any, on_saved: Any = None) -> None:
        opened.append(True)

    import doklady_import.settings_ui as settings_ui

    monkeypatch.setattr(settings_ui, "open_dialog", fake_open_dialog)
    assert main([]) == 0
    assert opened == [True]
