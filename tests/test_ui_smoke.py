"""Real-tkinter smoke build of both windows (catches grid/pack conflicts).

Runs whenever a display is available (Windows CI would too, Ubuntu CI has no
X server and skips); the geometry-manager conflict that broke the 0.1.1
dialog raises TclError right during construction.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from doklady_import.core.config import PohodaSettings, Profile, Settings


def _display_available() -> bool:
    return sys.platform == "win32" or bool(
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    )


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        profiles=[
            Profile(name="Firma s.r.o.", pohoda=PohodaSettings(db_path=Path("C:/pohoda/data")))
        ]
    )


@pytest.mark.skipif(not _display_available(), reason="GUI smoke needs a display")
def test_settings_dialog_constructs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import tkinter as tk

    from doklady_import.core.keystore import FileKeyStore
    from doklady_import.settings_ui import SettingsDialog

    monkeypatch.setenv("DOKLADY_CLIENT_CONFIG_DIR", str(tmp_path / "cfg"))
    root = tk.Tk()
    try:
        SettingsDialog(root, _settings(tmp_path), FileKeyStore(tmp_path / "keys.json"))
        root.update_idletasks()
    finally:
        root.destroy()


@pytest.mark.skipif(not _display_available(), reason="GUI smoke needs a display")
def test_log_window_constructs(tmp_path: Path) -> None:
    import tkinter as tk

    from doklady_import.core.state import StateStore
    from doklady_import.log_ui import LogWindow

    store = StateStore(tmp_path / "state.sqlite3")
    store.log("F", "batch.claimed", message="1")
    root = tk.Tk()
    try:
        LogWindow(root, store)
        root.update_idletasks()
    finally:
        root.destroy()
        store.close()
