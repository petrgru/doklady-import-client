"""Built-in log viewer: the SQLite import log with filters.

Readable, filterable and self-contained – no external viewer needed for the
basic "what happened to my documents" question. Full files remain in
``<data>/logs`` for support.
"""

from __future__ import annotations

from collections.abc import Callable
from tkinter import ttk
from typing import Any

from doklady_import.core.state import StateStore
from doklady_import.i18n import _

_COLUMNS = ("ts", "profile", "event", "status", "ref", "message")


class LogWindow:
    """Treeview window over :class:`doklady_import.core.state.StateStore`."""

    def __init__(self, root: Any, state: StateStore) -> None:
        self._state = state
        root.title(_("Log importu – Doklady Import"))
        root.geometry("980x520")
        self._build(root)
        self.refresh()

    def _build(self, root: Any) -> None:
        toolbar = ttk.Frame(root)
        toolbar.pack(fill="x", padx=6, pady=4)
        self._filter_text = ttk.Entry(toolbar, width=40)
        self._filter_text.pack(side="left", padx=4)
        self._filter_text.bind("<Return>", lambda _e: self.refresh())
        self._filter_status = ttk.Combobox(
            toolbar,
            state="readonly",
            values=["", "synced", "error", "retry_later"],
            width=12,
        )
        self._filter_status.pack(side="left", padx=4)
        self._filter_status.bind("<<ComboboxSelected>>", lambda _e: self.refresh())
        ttk.Button(toolbar, text=_("Filtrovat"), command=self.refresh).pack(side="left", padx=4)
        ttk.Button(toolbar, text=_("Otevrit slozku logu"), command=self._open_folder).pack(
            side="right", padx=4
        )

        table_frame = ttk.Frame(root)
        table_frame.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        self._tree = ttk.Treeview(
            table_frame, columns=_COLUMNS, show="headings", selectmode="browse"
        )
        headings = {
            "ts": _("Cas"),
            "profile": _("Profil"),
            "event": _("Udlost"),
            "status": _("Stav"),
            "ref": _("Doklad"),
            "message": _("Zprava"),
        }
        widths = {"ts": 150, "profile": 110, "event": 150, "status": 90, "ref": 160, "message": 320}
        for column in _COLUMNS:
            self._tree.heading(column, text=headings[column])
            self._tree.column(column, width=widths[column], anchor="w")
        vertical = ttk.Scrollbar(table_frame, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=vertical.set)
        self._tree.pack(side="left", fill="both", expand=True)
        vertical.pack(side="right", fill="y")
        self._tree.tag_configure("error", background="#fde1e0")
        self._tree.tag_configure("retry_later", background="#fff4d6")

    def refresh(self) -> None:
        for row in self._tree.get_children():
            self._tree.delete(row)
        entries = self._state.recent(
            limit=500,
            status=self._filter_status.get() or None,
            text=self._filter_text.get().strip() or None,
        )
        for entry in entries:
            tags = (entry.status,) if entry.status in ("error", "retry_later") else ()
            self._tree.insert(
                "",
                "end",
                values=(
                    entry.ts.replace("T", " ").split(".")[0].replace("+00:00", ""),
                    entry.profile,
                    entry.event,
                    entry.status or "",
                    entry.ref or "",
                    entry.message or "",
                ),
                tags=tags,
            )

    def _open_folder(self) -> None:  # pragma: no cover - desktop only
        import os
        import subprocess
        import sys

        from doklady_import.core.config import data_dir

        folder = data_dir() / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(folder))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", str(folder)], check=False)
        else:
            subprocess.run(["xdg-open", str(folder)], check=False)


def open_log_window(state: StateStore, on_close: Callable[[], None] | None = None) -> None:
    """Show the log window in its own Tk mainloop (tray-safe)."""
    import tkinter as tk

    root = tk.Tk()
    LogWindow(root, state)
    if on_close is not None:

        def _close() -> None:
            root.destroy()
            on_close()

        root.protocol("WM_DELETE_WINDOW", _close)
    root.mainloop()
