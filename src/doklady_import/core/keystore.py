"""Secret storage for per-profile API keys.

Uses the OS credential store (Windows Credential Locker via ``keyring``).
When no usable keyring backend exists (e.g. headless CI on Linux) it falls
back to a plain file protected by a warning – never the TOML config.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Protocol

from doklady_import.core.config import APP_NAME, config_dir

SERVICE = f"{APP_NAME} connector"


class KeyStore(Protocol):
    def get(self, profile: str) -> str | None: ...

    def set(self, profile: str, api_key: str) -> None: ...

    def delete(self, profile: str) -> None: ...


class KeyringStore:
    """Windows Credential Locker / freedesktop secrets."""

    def get(self, profile: str) -> str | None:
        import keyring

        return keyring.get_password(SERVICE, profile)

    def set(self, profile: str, api_key: str) -> None:
        import keyring

        keyring.set_password(SERVICE, profile, api_key)

    def delete(self, profile: str) -> None:
        import keyring

        try:
            keyring.delete_password(SERVICE, profile)
        except keyring.errors.PasswordDeleteError:
            pass


class FileKeyStore:
    """Last-resort store: a 0600 JSON file next to the config."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or (config_dir() / "secrets.json")

    def _read(self) -> dict[str, str]:
        if not self._path.is_file():
            return {}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return {}
        return {k: str(v) for k, v in data.items()} if isinstance(data, dict) else {}

    def _write(self, data: dict[str, str]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(
            json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        os.chmod(self._path, 0o600)

    def get(self, profile: str) -> str | None:
        return self._read().get(profile)

    def set(self, profile: str, api_key: str) -> None:
        data = self._read()
        data[profile] = api_key
        self._write(data)

    def delete(self, profile: str) -> None:
        data = self._read()
        if data.pop(profile, None) is not None:
            self._write(data)


def default_store() -> KeyStore:
    """Prefer the system keyring; fall back to the file store when broken."""
    try:
        import keyring

        backend = keyring.get_keyring()
        # the plaintext fallback backend raises when it cannot store anything
        if backend.__class__.__name__ == "fail":
            raise RuntimeError("no keyring backend")
        keyring.get_password(SERVICE, "__probe__")
        return KeyringStore()
    except Exception:
        return FileKeyStore()
