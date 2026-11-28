"""Tkinter settings dialog (opened from the tray or ``--configure``).

Everything the user must be able to configure lives here: server + API key,
the target Pohoda database file, poll interval, accounting-period policy,
attachments folder, language, autostart and updates. Profiles map 1:1 to a
company on the server (one API key each).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tkinter import END, Entry, IntVar, messagebox, ttk
from typing import Any, Literal, cast

from doklady_import.core.api import ApiError, NetworkError, ServerClient
from doklady_import.core.config import (
    DEFAULT_SERVER_URL,
    PeriodPolicy,
    PohodaMode,
    PohodaSettings,
    Profile,
    Settings,
    save_settings,
)
from doklady_import.core.keystore import KeyStore
from doklady_import.i18n import _

_POLICY_LABELS: dict[str, PeriodPolicy] = {
    "Ponechati data (chyba)": "keep",
    "Zkusit pozdeji (bez pokusu)": "retry_later",
    "Posunuti na otevrene obdobi": "shift_open",
}
_MODE_LABELS: dict[str, PohodaMode] = {
    "Na pozadi (vicedusevnost)": "background",
    "Vypnout otevrenou Pohodu": "exclusive",
}
_LANGUAGE_LABELS: dict[str, Literal["auto", "cs", "en"]] = {
    "Auto": "auto",
    "Cestina": "cs",
    "English": "en",
}


class SettingsDialog:
    """Modal-ish window editing the whole configuration document."""

    def __init__(
        self,
        root: Any,
        settings: Settings,
        store: KeyStore,
        on_saved: Callable[[Settings], None] | None = None,
    ) -> None:
        self._root = root
        self._settings = settings.model_copy(deep=True)
        self._profiles: list[Profile] = [
            p.model_copy(deep=True) for p in self._settings.profiles
        ]
        self._store = store
        self._on_saved = on_saved
        self._current: Profile | None = None
        root.title(_("Nastaveni – Doklady Import"))
        root.geometry("560x640")
        self._build()
        self._show_profile(self._profiles[0] if self._profiles else None)

    # -- construction -----------------------------------------------------------

    def _build(self) -> None:
        # Containers first: every widget is created with the frame it is later
        # managed in as its master, so a container never mixes grid and pack.
        self._outer = ttk.Frame(self._root)
        self._outer.pack(fill="both", expand=True, padx=6, pady=6)
        self._outer.columnconfigure(1, weight=1)

        profile_frame = ttk.LabelFrame(self._outer, text=_("Profil (firma na serveru)"))
        profile_frame.columnconfigure(1, weight=1)
        self._profile_bar = ttk.Frame(profile_frame)

        self._fields = ttk.LabelFrame(self._outer, text=_("Nastaveni profilu"))
        self._fields.columnconfigure(1, weight=1)
        self._general = ttk.LabelFrame(self._outer, text=_("Obecne"))
        self._general.columnconfigure(1, weight=1)
        self._actions = ttk.Frame(self._outer)

        self._combo_profiles = ttk.Combobox(
            profile_frame, state="readonly", width=42
        )
        self._combo_profiles.bind("<<ComboboxSelected>>", self._on_select_profile)

        form = self._fields
        self._entry_name = Entry(form)
        self._entry_server = Entry(form)
        self._entry_server.insert(0, DEFAULT_SERVER_URL)
        self._entry_key = Entry(form, show="*")
        self._spin_interval = ttk.Spinbox(form, from_=10, to=86400, increment=10, width=8)
        self._spin_batch = ttk.Spinbox(form, from_=1, to=200, width=6)
        self._combo_policy = ttk.Combobox(
            form, state="readonly", values=list(_POLICY_LABELS), width=42
        )
        self._entry_attachments = Entry(form)
        self._entry_exe = Entry(form)
        self._entry_db = Entry(form)
        self._entry_ico = Entry(form, width=12)
        self._combo_mode = ttk.Combobox(
            form, state="readonly", values=list(_MODE_LABELS), width=30
        )
        self._spin_timeout = ttk.Spinbox(form, from_=30, to=3600, increment=30, width=6)
        self._entry_type = Entry(form, width=8)

        self._combo_language = ttk.Combobox(
            self._general, state="readonly", values=list(_LANGUAGE_LABELS), width=12
        )
        self._combo_loglevel = ttk.Combobox(
            self._general,
            state="readonly",
            values=["DEBUG", "INFO", "WARNING", "ERROR"],
            width=10,
        )
        self._var_autostart = IntVar(value=int(self._settings.autostart))
        self._var_updates = IntVar(value=int(self._settings.update_check))

        self._refresh_profile_combo()
        self._layout()

    def _row(self, frame: Any, row: int, label: str, *widgets: Any) -> None:
        ttk.Label(frame, text=label).grid(
            row=row, column=0, sticky="w", padx=8, pady=3
        )
        for column, widget in enumerate(widgets, start=1):
            widget.grid(row=row, column=column, sticky="ew", padx=4, pady=3)

    def _layout(self) -> None:
        profile_frame: Any = self._combo_profiles.master
        profile_frame.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self._combo_profiles.grid(row=0, column=0, columnspan=2, sticky="ew", padx=8, pady=4)
        self._profile_bar.grid(row=1, column=0, columnspan=2, sticky="ew", padx=8)
        ttk.Button(self._profile_bar, text=_("Pridat"), command=self._add_profile).pack(
            side="left"
        )
        ttk.Button(self._profile_bar, text=_("Odebrat"), command=self._remove_profile).pack(
            side="left", padx=4
        )

        fields = self._fields
        fields.grid(row=1, column=0, columnspan=2, sticky="ew")
        self._row(fields, 0, _("Nazev profilu"), self._entry_name)
        self._row(fields, 1, _("Server"), self._entry_server)
        self._row(fields, 2, _("API klic"), self._entry_key)
        self._row(fields, 3, _("Interval synchronizace (s)"), self._spin_interval)
        self._row(fields, 4, _("Maximalni davka"), self._spin_batch)
        self._row(fields, 5, _("Prelom obdobi"), self._combo_policy)
        self._row(
            fields,
            6,
            _("Slozka priloh"),
            self._entry_attachments,
            ttk.Button(
                fields, text="...", command=lambda: self._browse(self._entry_attachments, True)
            ),
        )
        self._row(
            fields,
            7,
            _("Pohoda exe"),
            self._entry_exe,
            ttk.Button(
                fields, text="...", command=lambda: self._browse(self._entry_exe, False)
            ),
        )
        self._row(
            fields,
            8,
            _("Databaze firmy (soubor)"),
            self._entry_db,
            ttk.Button(
                fields, text="...", command=lambda: self._browse(self._entry_db, False)
            ),
        )
        self._row(fields, 9, _("Ocekavane ICO"), self._entry_ico)
        self._row(fields, 10, _("Rezim importu"), self._combo_mode)
        self._row(fields, 11, _("Timeout importu (s)"), self._spin_timeout)
        self._row(fields, 12, _("Typ faktury (kod)"), self._entry_type)
        buttons = ttk.Frame(fields)
        buttons.grid(row=13, column=0, columnspan=2, pady=6)
        ttk.Button(buttons, text=_("Vyzkouset server"), command=self._test_server).pack(
            side="left", padx=4
        )
        ttk.Button(buttons, text=_("Zkontrolovat Pohodu"), command=self._test_pohoda).pack(
            side="left", padx=4
        )

        general = self._general
        general.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self._row(general, 0, _("Jazyk (po restartu)"), self._combo_language)
        self._row(general, 1, _("Uroven logu"), self._combo_loglevel)
        ttk.Checkbutton(
            general,
            text=_("Spoustet pri prihlaseni"),
            variable=self._var_autostart,
        ).grid(row=2, column=0, columnspan=2, sticky="w", padx=8)
        ttk.Checkbutton(
            general,
            text=_("Kontrolovat aktualizace"),
            variable=self._var_updates,
        ).grid(row=3, column=0, columnspan=2, sticky="w", padx=8)

        self._actions.grid(row=3, column=0, columnspan=2, pady=10)
        ttk.Button(self._actions, text=_("Ulozit"), command=self._save).pack(
            side="right", padx=4
        )
        ttk.Button(self._actions, text=_("Zavrit"), command=self._root.destroy).pack(
            side="right"
        )

        lang_index = list(_LANGUAGE_LABELS).index(
            {v: k for k, v in _LANGUAGE_LABELS.items()}[self._settings.language]
        )
        self._combo_language.current(lang_index)
        self._combo_loglevel.set(self._settings.log_level)

    # -- profile switching -------------------------------------------------------

    def _refresh_profile_combo(self) -> None:
        names = [p.name or "?" for p in self._profiles]
        self._combo_profiles["values"] = names

    def _on_select_profile(self, _event: object = None) -> None:
        index = self._combo_profiles.current()
        if 0 <= index < len(self._profiles):
            self._commit_form()
            self._show_profile(self._profiles[index])

    def _add_profile(self) -> None:
        self._commit_form()
        placeholder = Profile(
            name=_("Novy profil"),
            pohoda=PohodaSettings(db_path=Path(".")),
        )
        self._profiles.append(placeholder)
        self._show_profile(placeholder)
        self._refresh_profile_combo()

    def _remove_profile(self) -> None:
        index = self._combo_profiles.current()
        if 0 <= index < len(self._profiles):
            del self._profiles[index]
            self._refresh_profile_combo()
            self._show_profile(self._profiles[0] if self._profiles else None)

    def _show_profile(self, profile: Profile | None) -> None:
        self._current = profile
        state: Literal["normal", "disabled"] = "normal" if profile else "disabled"
        editable: list[Any] = [
            self._entry_name,
            self._entry_server,
            self._entry_key,
            self._combo_policy,
            self._entry_attachments,
            self._entry_exe,
            self._entry_db,
            self._entry_ico,
            self._combo_mode,
            self._spin_timeout,
            self._entry_type,
        ]
        for widget in editable:
            widget.configure(state=state)
        if profile is None:
            for widget in (self._entry_name, self._entry_server, self._entry_key):
                widget.delete(0, END)
            return
        self._entry_name.delete(0, END)
        self._entry_name.insert(0, profile.name)
        self._entry_server.delete(0, END)
        self._entry_server.insert(0, profile.server_url)
        api_key = self._store.get(profile.name) or ""
        self._entry_key.delete(0, END)
        self._entry_key.insert(0, api_key)
        self._spin_interval.delete(0, END)
        self._spin_interval.insert(0, str(profile.poll_interval_s))
        self._spin_batch.delete(0, END)
        self._spin_batch.insert(0, str(profile.batch_limit))
        self._combo_policy.set(
            next(k for k, v in _POLICY_LABELS.items() if v == profile.period_policy)
        )
        self._entry_attachments.delete(0, END)
        if profile.attachments_dir:
            self._entry_attachments.insert(0, str(profile.attachments_dir))
        self._entry_exe.delete(0, END)
        self._entry_exe.insert(0, str(profile.pohoda.exe_path))
        self._entry_db.delete(0, END)
        self._entry_db.insert(0, str(profile.pohoda.db_path))
        self._entry_ico.delete(0, END)
        if profile.pohoda.ico:
            self._entry_ico.insert(0, profile.pohoda.ico)
        self._combo_mode.set(
            next(k for k, v in _MODE_LABELS.items() if v == profile.pohoda.mode)
        )
        self._spin_timeout.delete(0, END)
        self._spin_timeout.insert(0, str(profile.pohoda.import_timeout_s))
        self._entry_type.delete(0, END)
        self._entry_type.insert(0, profile.pohoda.invoice_type_code)

    def _commit_form(self) -> None:
        profile = self._current
        if profile is None:
            return
        profile.name = self._entry_name.get().strip() or profile.name
        profile.server_url = self._entry_server.get().strip().rstrip("/")
        profile.poll_interval_s = int(self._spin_interval.get() or 60)
        profile.batch_limit = int(self._spin_batch.get() or 50)
        profile.period_policy = _POLICY_LABELS[self._combo_policy.get()]
        attachments = self._entry_attachments.get().strip()
        profile.attachments_dir = Path(attachments) if attachments else None
        profile.pohoda.exe_path = Path(self._entry_exe.get().strip())
        profile.pohoda.db_path = Path(self._entry_db.get().strip())
        ico = self._entry_ico.get().strip()
        profile.pohoda.ico = ico or None
        profile.pohoda.mode = _MODE_LABELS[self._combo_mode.get()]
        profile.pohoda.import_timeout_s = int(self._spin_timeout.get() or 180)
        profile.pohoda.invoice_type_code = self._entry_type.get().strip() or "001"
        self._refresh_profile_combo()

    # -- actions --------------------------------------------------------------------

    def _browse(self, target: Entry, folder: bool) -> None:
        from tkinter import filedialog

        picked = (
            filedialog.askdirectory(parent=self._root)
            if folder
            else filedialog.askopenfilename(parent=self._root)
        )
        if picked:
            target.delete(0, END)
            target.insert(0, picked)

    def _test_server(self) -> None:
        url = self._entry_server.get().strip()
        key = self._entry_key.get().strip() or (
            self._store.get(self._entry_name.get().strip()) or ""
        )
        if not url or not key:
            messagebox.showwarning(_("Test serveru"), _("Vypln server a API klic"), parent=self._root)
            return
        try:
            with ServerClient(url, key) as client:
                client.test_connection()
        except (ApiError, NetworkError) as exc:
            messagebox.showerror(_("Test serveru"), str(exc), parent=self._root)
            return
        messagebox.showinfo(_("Test serveru"), _("Klic platny, server odpovida."), parent=self._root)

    def _test_pohoda(self) -> None:
        exe = Path(self._entry_exe.get().strip())
        db = Path(self._entry_db.get().strip())
        if not exe.is_file():
            messagebox.showerror(
                _("Test Pohody"), _("Soubor Pohoda.exe nenalezen: ") + str(exe), parent=self._root
            )
            return
        if not db.exists():
            messagebox.showerror(
                _("Test Pohody"), _("Databaze firmy nenalezena: ") + str(db), parent=self._root
            )
            return
        messagebox.showinfo(
            _("Test Pohody"),
            _("Cesty OK – skutecznost overi aksam importu (Spustit nyni)."),
            parent=self._root,
        )

    def _save(self) -> None:
        try:
            self._commit_form()
        except (ValueError, KeyError) as exc:
            messagebox.showerror(_("Ulozeni"), _("Neplatna hodnota: ") + str(exc), parent=self._root)
            return
        names = [p.name for p in self._profiles]
        if len(names) != len(set(names)):
            messagebox.showerror(_("Ulozeni"), _("Nazvy profilu musi byt unikativni"), parent=self._root)
            return
        self._settings.profiles = self._profiles
        self._settings.language = _LANGUAGE_LABELS[self._combo_language.get()]
        self._settings.log_level = cast(
            Literal["DEBUG", "INFO", "WARNING", "ERROR"],
            self._combo_loglevel.get(),
        )
        self._settings.autostart = bool(self._var_autostart.get())
        self._settings.update_check = bool(self._var_updates.get())
        try:
            save_settings(self._settings)
        except OSError as exc:
            messagebox.showerror(_("Ulozeni"), str(exc), parent=self._root)
            return
        key = self._entry_key.get().strip()
        if key and self._current is not None:
            self._store.set(self._current.name, key)
        from doklady_import.core import autostart

        autostart.apply(self._settings.autostart)
        if self._on_saved is not None:
            self._on_saved(self._settings)
        self._root.destroy()


def open_dialog(
    settings: Settings, store: KeyStore, on_saved: Callable[[Settings], None] | None = None
) -> None:
    """Create the dialog in its own Tk instance (safe from tray threads)."""
    import tkinter as tk

    root = tk.Tk()
    SettingsDialog(root, settings, store, on_saved)
    root.mainloop()
