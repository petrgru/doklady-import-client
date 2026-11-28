"""System tray presence: icon state, menu and the per-profile worker loops.

pystray runs its loop on the main thread (required on Windows); each profile
gets one worker thread executing :class:`doklady_import.core.sync.SyncEngine`
cycles, with pause/run-now controls mirrored into the menu.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from doklady_import.core.api import ApiError
from doklady_import.core.sync import CycleSummary, SyncEngine
from doklady_import.i18n import _

ICON_SIZE = 32
_COLOR_OK = (46, 160, 67)
_COLOR_ERROR = (218, 54, 51)
_COLOR_IDLE = (96, 132, 204)
_COLOR_PAUSED = (219, 171, 9)
_COLOR_UNKNOWN = (130, 130, 130)


def icon_image(status: str) -> Image.Image:
    """Flat circle badge; ``status`` is ok/error/idle/paused/unknown."""
    colors = {
        "ok": _COLOR_OK,
        "error": _COLOR_ERROR,
        "idle": _COLOR_IDLE,
        "paused": _COLOR_PAUSED,
        "unknown": _COLOR_UNKNOWN,
    }
    image = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((2, 2, ICON_SIZE - 2, ICON_SIZE - 2), fill=colors.get(status, _COLOR_UNKNOWN))
    draw.ellipse((12, 8, 22, 18), fill=(255, 255, 255, 220))
    draw.rectangle((12, 14, 20, 24), fill=(255, 255, 255, 220))
    return image


@dataclass
class ProfileState:
    """Mutable per-profile status shared between the worker and the menu."""

    engine: SyncEngine
    summary: CycleSummary | None = None
    last_run: datetime | None = None
    failures: int = 0
    wake: threading.Event = field(default_factory=threading.Event)
    stop: threading.Event = field(default_factory=threading.Event)

    def status_color(self, paused: bool) -> str:
        if paused:
            return "paused"
        if self.failures or (self.summary and self.summary.last_error):
            return "error"
        if self.summary:
            return "ok"
        return "unknown"


class ProfileWorker(threading.Thread):
    """Periodic sync loop of one profile (pause/run-now aware)."""

    def __init__(self, state: ProfileState, paused: threading.Event) -> None:
        super().__init__(name=f"doklady-{state.engine.profile.name}", daemon=True)
        self.state = state
        self._paused = paused

    def run(self) -> None:
        interval = max(self.state.engine.profile.poll_interval_s, 10)
        while not self.state.stop.is_set():
            wait_s = interval
            if not self._paused.is_set():
                try:
                    self.state.summary = self.state.engine.run_once()
                    self.state.last_run = datetime.now()
                    self.state.failures = 0
                    self.state.engine.heartbeat(self.state.summary)
                except ApiError as exc:
                    # the server asked us to back off (rate limit) – honour it
                    self.state.failures += 1
                    self.state.last_run = datetime.now()
                    if exc.retry_after_s:
                        wait_s = max(interval, exc.retry_after_s)
                except Exception:  # noqa: BLE001 - worker must outlive one bad cycle
                    self.state.failures += 1
                    self.state.last_run = datetime.now()
            self._wait(wait_s)

    def _wait(self, interval: int) -> None:
        # wake() gives "run now" priority over the regular interval
        if self.state.wake.wait(timeout=interval):
            self.state.wake.clear()

    def run_now(self) -> None:
        self.state.wake.set()


def status_label(state: ProfileState, paused: bool) -> str:
    """Menu line describing the last run of one profile."""
    if paused:
        return _("Pozastaveno")
    if state.summary is None or state.last_run is None:
        return _("Ceka na prvni synchronizaci")
    summary = state.summary
    stamp = state.last_run.strftime("%H:%M:%S")
    if summary.last_error:
        return _("Naposledy {time}: {error}").format(time=stamp, error=summary.last_error)
    return _(
        "Naposledy {time}: {synced} ok, {errors} chyb, {later} pozdeji"
    ).format(
        time=stamp,
        synced=summary.synced,
        errors=summary.errors,
        later=summary.retry_later,
    )


@dataclass
class TrayCallbacks:
    """Actions triggered from the tray menu (UI modules wire these up)."""

    open_settings: Callable[[], None]
    open_logs: Callable[[], None]
    quit: Callable[[], None]


class TrayApp:
    """Owns the icon, the menu and the worker threads of all profiles."""

    def __init__(
        self,
        states: list[ProfileState],
        callbacks: TrayCallbacks,
    ) -> None:
        self._states = states
        self._callbacks = callbacks
        self._paused = threading.Event()
        self._workers = [ProfileWorker(state, self._paused) for state in states]
        self.update_version: str | None = None
        self.update_asset_path: Path | None = None
        self._icon: Any = None  # pystray.Icon, created in run()

    def quit(self) -> None:
        icon = self._icon
        stop = getattr(icon, "stop", None)
        if callable(stop):  # pragma: no cover - desktop only
            stop()

    @property
    def paused(self) -> threading.Event:
        return self._paused

    def run(self) -> None:
        import pystray

        for worker in self._workers:
            worker.start()
        menu = pystray.Menu(*self._items(pystray))
        self._icon = pystray.Icon(
            "doklady-import",
            icon=icon_image("unknown"),
            title=self._title(),
            menu=menu,
        )
        self._icon.run()

    def notify(self, message: str) -> None:
        icon = self._icon
        notify = getattr(icon, "notify", None)
        if callable(notify):  # pragma: no cover - desktop only
            notify(message, "Doklady Import")

    def refresh(self) -> None:
        icon = self._icon
        if icon is None:
            return
        icon.icon = icon_image(self._aggregate_status())
        icon.title = self._title()
        update_menu = getattr(icon, "update_menu", None)
        if callable(update_menu):  # pragma: no cover
            update_menu()

    # -- menu -----------------------------------------------------------------

    def _items(self, pystray: Any) -> list[Any]:
        menu = pystray.Menu
        item = pystray.MenuItem
        separator = menu.SEPARATOR
        items: list[Any] = []
        for state in self._states:
            items.append(
                item(
                    lambda s=state, checked=False: status_label(s, self._paused.is_set()),
                    None,
                    enabled=False,
                )
            )
        items.append(separator)
        items.append(item(lambda: _("Spustit nyni"), self._run_now))
        items.append(
            item(
                lambda: _("Pozastavit"),
                self._toggle_pause,
                checked=lambda: self._paused.is_set(),
            )
        )
        items.append(separator)
        items.append(item(lambda: _("Nastaveni..."), self._callbacks.open_settings))
        items.append(item(lambda: _("Logy"), self._callbacks.open_logs))
        items.append(
            item(
                lambda: _("Aktualizovat na {version}").format(version=self.update_version),
                self._install_update,
                visible=lambda: self.update_version is not None,
            )
        )
        items.append(separator)
        items.append(item(lambda: _("Ukoncit"), self._callbacks.quit))
        return items

    def _run_now(self) -> None:
        for worker in self._workers:
            worker.run_now()

    def _toggle_pause(self) -> None:
        if self._paused.is_set():
            self._paused.clear()
        else:
            self._paused.set()
        for worker in self._workers:
            worker.run_now()
        self.refresh()

    def _install_update(self) -> None:  # pragma: no cover - desktop only
        from doklady_import.core import updater

        path = self.update_asset_path
        if path is None:
            return
        if updater.is_installer(path):
            updater.Updater.launch_installer(path)
            self._callbacks.quit()

    # -- status -----------------------------------------------------------------

    def _aggregate_status(self) -> str:
        states = self._states
        if self._paused.is_set():
            return "paused"
        if any(state.status_color(False) == "error" for state in states):
            return "error"
        if all(state.summary is not None for state in states):
            return "ok"
        return "idle" if states else "unknown"

    def _title(self) -> str:
        return _("Doklady Import – konektor")
