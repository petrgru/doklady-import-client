"""Launch-at-login support.

Windows: ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`` (no admin
rights needed, settable straight from the settings dialog). Linux (dev mode):
an XDG autostart desktop entry.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_KEY = "DokladyImport"
_WIN_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def launch_command() -> str:
    """Command line starting the tray app for the current installation."""
    executable = sys.executable if getattr(sys, "frozen", False) else sys.executable
    entry = Path(executable)
    if entry.name.startswith("python"):
        return f'"{entry}" -m doklady_import --run'
    return f'"{entry}" --run'


def is_enabled() -> bool:
    if sys.platform == "win32":
        return _win_enabled()
    return _desktop_entry_path().is_file()


def enable() -> None:
    if sys.platform == "win32":
        _win_set(launch_command())
    else:
        path = _desktop_entry_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "[Desktop Entry]\nType=Application\nName=Doklady Import\n"
            f"Exec={launch_command()}\nX-GNOME-Autostart-enabled=true\n",
            encoding="utf-8",
        )


def disable() -> None:
    if sys.platform == "win32":
        _win_delete()
    else:
        _desktop_entry_path().unlink(missing_ok=True)


def apply(enabled: bool) -> None:
    """Idempotently sync the autostart entry with the configured value."""
    if enabled and not is_enabled():
        enable()
    if not enabled and is_enabled():
        disable()


def _desktop_entry_path() -> Path:
    config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return config / "autostart" / "doklady-import.desktop"


if sys.platform == "win32":  # pragma: no cover - exercised on the target OS
    import winreg

    def _win_enabled() -> bool:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _WIN_RUN_KEY) as key:
                winreg.QueryValueEx(key, APP_KEY)
            return True
        except OSError:
            return False

    def _win_set(command: str) -> None:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _WIN_RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, APP_KEY, 0, winreg.REG_SZ, command)

    def _win_delete() -> None:
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, _WIN_RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, APP_KEY)
        except FileNotFoundError:
            pass

else:

    def _win_enabled() -> bool:
        raise RuntimeError("winreg is only available on Windows")

    def _win_set(_command: str) -> None:
        raise RuntimeError("winreg is only available on Windows")

    def _win_delete() -> None:
        raise RuntimeError("winreg is only available on Windows")
