"""Entry point: tray app, ``--once`` sync and configuration helpers."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
from types import ModuleType
from typing import Any

import httpx

from doklady_import import __version__, i18n
from doklady_import.connectors.pohoda.importer import PohodaXmlImporter
from doklady_import.core.api import ServerClient
from doklady_import.core.config import (
    ConfigError,
    Profile,
    Settings,
    data_dir,
    load_settings,
)
from doklady_import.core.keystore import KeyStore, default_store
from doklady_import.core.logging_setup import setup_logging
from doklady_import.core.state import StateStore
from doklady_import.core.sync import SyncEngine
from doklady_import.core.updater import UpdateError, Updater

log = logging.getLogger("doklady.main")


def build_engine(profile: Profile, store: KeyStore, state: StateStore) -> SyncEngine:
    """Wire one configured profile to the server + Pohoda importer."""
    api_key = store.get(profile.name) or ""
    if not api_key:
        log.warning("profile %s has no stored API key", profile.name)
    server = ServerClient(profile.server_url, api_key)
    importer = PohodaXmlImporter(profile.pohoda, data_dir() / "pohoda")
    return SyncEngine(profile, server, importer, state)


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="doklady-import", description="Doklady Import -> Pohoda connector"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true", help="run the tray app (default)")
    mode.add_argument("--once", action="store_true", help="run one sync cycle per profile")
    mode.add_argument("--configure", action="store_true", help="open the settings dialog")
    mode.add_argument(
        "--check-update", action="store_true", help="query GitHub Releases for an update"
    )
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    return parser.parse_args(argv)


def _out_stream() -> Any | None:
    """The console stream, or ``None`` in a windowed (console-less) EXE."""
    return sys.stdout or sys.stderr


def _echo(message: str) -> None:
    """Log the message and print it when a console exists."""
    log.info(message)
    stream = _out_stream()
    if stream is not None:
        stream.write(message + "\n")


def _notify(title: str, message: str, *, error: bool = False) -> None:
    """User-visible notice that also works without a console (GUI builds).

    Falls back to the log alone when no dialog can be shown (CI, headless).
    """
    log.error("%s: %s", title, message) if error else log.info("%s: %s", title, message)
    stream = _out_stream()
    if stream is not None:
        stream.write(message + "\n")
        return
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        (messagebox.showerror if error else messagebox.showinfo)(title, message)
        root.destroy()
    except Exception:  # noqa: BLE001 - a missing display must never crash startup
        log.info("(no console, no display: message logged only)")


def _acquire_single_instance() -> int | None:
    """Keep exactly one connector running; returns the held lock fd."""
    path = data_dir() / "connector.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(str(path), os.O_CREAT | os.O_RDWR)
    try:
        if sys.platform == "win32":  # pragma: no cover - platform branch
            import msvcrt

            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(handle)
        return None
    return handle


def _start_updater(app: object) -> None:
    def check() -> None:
        threading.Event().wait(10)
        try:
            with httpx.Client() as client:
                updater = Updater(client, __version__, data_dir() / "updates")
                release = updater.check()
                if release is None:
                    return
                app.update_version = release.version  # type: ignore[attr-defined]
                try:
                    app.update_asset_path = updater.download(release)  # type: ignore[attr-defined]
                except UpdateError as exc:
                    log.info("update download failed: %s", exc)
                app.refresh()  # type: ignore[attr-defined]
                app.notify(  # type: ignore[attr-defined]
                    i18n._("Dostupna aktualizace {version}").format(
                        version=release.version
                    )
                )
        except UpdateError as exc:
            log.info("update check skipped: %s", exc)

    threading.Thread(target=check, name="doklady-updater", daemon=True).start()


def _run_tray(settings: Settings, store: KeyStore, state: StateStore) -> int:
    from doklady_import import settings_ui
    from doklady_import.tray import ProfileState, TrayApp, TrayCallbacks

    states = [ProfileState(engine=build_engine(p, store, state)) for p in settings.profiles]

    def open_settings() -> None:
        settings_ui.open_dialog(load_settings(), store)

    def open_logs() -> None:
        from doklady_import import log_ui

        log_ui.open_log_window(state)

    callbacks = TrayCallbacks(
        open_settings=open_settings, open_logs=open_logs, quit=lambda: app.quit()
    )
    app = TrayApp(states, callbacks)
    if settings.update_check:
        _start_updater(app)
    app.run()
    return 0


def _run_once(settings: Settings, store: KeyStore, state: StateStore) -> int:
    exit_code = 0
    for profile in settings.profiles:
        engine = build_engine(profile, store, state)
        summary = engine.run_once()
        engine.heartbeat(summary)
        _echo(
            f"[{profile.name}] claimed={summary.claimed} synced={summary.synced}"
            f" errors={summary.errors} retry_later={summary.retry_later}"
            + (f" last_error={summary.last_error}" if summary.last_error else "")
        )
        if summary.last_error:
            exit_code = 1
    return exit_code


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.version:
        _echo(__version__)
        return 0
    i18n.install("auto")
    try:
        settings = load_settings()
    except ConfigError as exc:
        _notify(
            i18n._("Nastaveni"),
            i18n._("Neplatny config: ") + str(exc),
            error=True,
        )
        return 2
    i18n.install(settings.language)
    setup_logging(settings.log_level, data_dir())
    if args.configure:
        settings_module = _import_settings_ui()
        settings_module.open_dialog(settings, default_store())
        return 0
    if not settings.profiles:
        if args.once or args.check_update:
            _notify(
                i18n._("Nastaveni"),
                i18n._("Zadny profil – spustte --configure nebo vyplnte config.toml"),
                error=True,
            )
            return 2
        # first start of the GUI app: take the user straight to the setup
        _import_settings_ui().open_dialog(settings, default_store())
        settings = load_settings()
        if not settings.profiles:
            log.info("no profile configured, exiting")
            return 0
    store = default_store()
    state = StateStore(data_dir() / "state.sqlite3")
    try:
        if args.once:
            return _run_once(settings, store, state)
        if args.check_update:
            return _cli_check_update()
        lock = _acquire_single_instance()
        if lock is None:
            log.info("another connector instance holds the lock, exiting")
            return 0
        return _run_tray(settings, store, state)
    finally:
        state.close()


def _import_settings_ui() -> ModuleType:
    from doklady_import import settings_ui

    return settings_ui


def _cli_check_update() -> int:
    with httpx.Client() as client:
        updater = Updater(client, __version__, data_dir() / "updates")
        try:
            release = updater.check()
        except UpdateError as exc:
            _echo(f"update: {exc}")
            return 1
        if release is None:
            _echo(f"update: {__version__} is current")
            return 0
        _echo(f"update: {release.version} available at {release.html_url}")
        return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
