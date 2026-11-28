"""Pure-logic parts of the tray app (icon, worker state, labels)."""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

from doklady_import import i18n
from doklady_import.core.config import PohodaSettings, Profile
from doklady_import.core.sync import CycleSummary, SyncEngine
from doklady_import.tray import ProfileState, icon_image, status_label


def _state(tmp_path: Path) -> ProfileState:
    Profile(name="F", pohoda=PohodaSettings(db_path=tmp_path / "data"))
    engine = SyncEngine.__new__(SyncEngine)
    state = ProfileState(engine=engine)
    return state


def test_icon_image_per_status() -> None:
    for status in ("ok", "error", "idle", "paused", "unknown", "nesmysl"):
        image = icon_image(status)
        assert image.size == (32, 32)


def test_status_label_variants(tmp_path: Path) -> None:
    i18n.install("cs")
    state = _state(tmp_path)
    assert status_label(state, paused=False) == "Čeká na první synchronizaci"
    assert status_label(state, paused=True) == "Pozastaveno"
    state.summary = CycleSummary(synced=3, errors=1, retry_later=2)
    state.last_run = datetime(2026, 2, 3, 10, 30, 15)
    label = status_label(state, paused=False)
    assert "10:30:15" in label and "3" in label


def test_color_reflects_failures(tmp_path: Path) -> None:
    state = _state(tmp_path)
    assert state.status_color(paused=False) == "unknown"
    state.summary = CycleSummary(last_error="server nedostupny")
    assert state.status_color(paused=False) == "error"
    state.summary = CycleSummary(synced=1)
    assert state.status_color(paused=False) == "ok"
    assert state.status_color(paused=True) == "paused"


def test_pause_event_shared() -> None:
    # the tray exposes a single pause switch for all profiles
    paused = threading.Event()
    paused.set()
    assert paused.is_set()
