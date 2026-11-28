"""File keystore fallback and autostart on Linux (dev mode)."""

from __future__ import annotations

from pathlib import Path

import pytest

from doklady_import.core import autostart
from doklady_import.core.keystore import FileKeyStore


def test_file_keystore_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "secrets.json"
    store = FileKeyStore(path)
    assert store.get("F1") is None
    store.set("F1", "tajemny-klic")
    assert FileKeyStore(path).get("F1") == "tajemny-klic"
    store.delete("F1")
    assert FileKeyStore(path).get("F1") is None
    store.delete("F1")  # deleting a missing key must not raise


def test_file_keystore_survives_corruption(tmp_path: Path) -> None:
    path = tmp_path / "secrets.json"
    path.write_text("{spatny json", encoding="utf-8")
    store = FileKeyStore(path)
    assert store.get("F1") is None
    store.set("F1", "klic")
    assert store.get("F1") == "klic"


def test_autostart_linux_desktop_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert autostart.is_enabled() is False
    autostart.enable()
    assert autostart.is_enabled() is True
    entry = tmp_path / "autostart" / "doklady-import.desktop"
    assert "--run" in entry.read_text(encoding="utf-8")
    autostart.apply(False)
    assert autostart.is_enabled() is False
    autostart.apply(True)
    assert autostart.is_enabled() is True
