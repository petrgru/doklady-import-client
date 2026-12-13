"""Typed TOML configuration of the connector.

The file lives in the per-user app config directory (``%APPDATA%`` on
Windows, XDG on Linux). Secrets (API key) are *not* stored here – they go to
the OS keyring (see :mod:`doklady_import.core.keystore`). Tests may point the
``DOKLADY_CLIENT_CONFIG_DIR`` / ``DOKLADY_CLIENT_DATA_DIR`` env vars at a
temporary directory.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

APP_NAME = "Doklady Import"
# hard-coded test instance of the Doklady Import server (overridable per profile)
DEFAULT_SERVER_URL = "https://doklady.kube.sspu-opava.cz"

PeriodPolicy = Literal["keep", "shift_open", "retry_later"]
PohodaMode = Literal["background", "exclusive"]


class ConfigError(RuntimeError):
    """The configuration file is missing keys or holds invalid values."""


def _dir_from_env(env: str, fallback: Path) -> Path:
    override = os.environ.get(env)
    return Path(override) if override else fallback


def config_dir() -> Path:
    """Directory holding ``config.toml`` (created on first save)."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        fallback = base / "DokladyImport"
    else:
        xdg = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        fallback = xdg / "doklady-import"
    return _dir_from_env("DOKLADY_CLIENT_CONFIG_DIR", fallback)


def data_dir() -> Path:
    """Writable state: logs, attachments, work files, SQLite state."""
    if sys.platform == "win32":
        base = Path(
            os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")
        )
        fallback = base / "DokladyImport"
    else:
        xdg = Path(
            os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
        )
        fallback = xdg / "doklady-import"
    return _dir_from_env("DOKLADY_CLIENT_DATA_DIR", fallback)


def config_path() -> Path:
    return config_dir() / "config.toml"


class PohodaSettings(BaseModel):
    """How to reach the local Pohoda installation for the XML import."""

    exe_path: Path = Field(default=Path("C:/Program Files (x86)/STORMWARE/POHODA/Pohoda.exe"))
    db_path: Path
    ico: str | None = None  # expected accounting-unit ICO (cross-check only)
    mode: PohodaMode = "background"
    import_timeout_s: int = Field(default=180, ge=10, le=3600)
    # code of the document type (ciselnik "typy faktur") used for imports
    invoice_type_code: str = "001"
    # server payment_method -> Pohoda paymentType value
    payment_type_map: dict[str, str] = Field(
        default_factory=lambda: {
            "splatna": "draft",
            "zaplacena": "draft",
            "inkasem": "draft",
            "hotove": "cash",
        }
    )
    default_payment_type: str = "draft"
    # where Pohoda writes the import response next to the request file
    response_suffix: str = ".response.xml"
    # write accountingType="withoutAccounting" when no code is selected
    # (otherwise the accounting element is omitted and Pohoda applies its
    # own per-company default)
    accounting_without_fallback: bool = False
    # value of the classificationVATType element written with every selected
    # VAT classification code (inland | nonSubsume)
    classification_vat_type: str = "inland"

    @field_validator("ico")
    @classmethod
    def _ico_digits(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip()
        if not cleaned.isdigit():
            raise ValueError("ICO must be digits only")
        return cleaned


class Profile(BaseModel):
    """One server company (one API key) with its Pohoda target."""

    name: str = Field(min_length=1, max_length=64)
    server_url: str = DEFAULT_SERVER_URL
    poll_interval_s: int = Field(default=60, ge=10, le=86_400)
    batch_limit: int = Field(default=50, ge=1, le=200)
    period_policy: PeriodPolicy = "keep"
    attachments_dir: Path | None = None
    pohoda: PohodaSettings

    @field_validator("server_url")
    @classmethod
    def _absolute_url(cls, value: str) -> str:
        url = value.strip().rstrip("/")
        if not url.startswith(("http://", "https://")):
            raise ValueError("server_url must start with http:// or https://")
        return url

    @property
    def resolved_attachments_dir(self) -> Path:
        return self.attachments_dir or (
            data_dir() / "attachments" / _safe_dir_name(self.name)
        )


class Settings(BaseSettings):
    """Root configuration document."""

    language: Literal["auto", "cs", "en"] = "auto"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    autostart: bool = False
    update_check: bool = True
    update_check_interval_s: int = Field(default=86_400, ge=600)
    profiles: list[Profile] = Field(default_factory=list)

    model_config = SettingsConfigDict(env_prefix="DOKLADY_CLIENT_")


def load_settings(path: Path | None = None) -> Settings:
    """Parse + validate ``config.toml``; absent file yields defaults."""
    file = path or config_path()

    class _Loaded(Settings):
        model_config = SettingsConfigDict(
            env_prefix="DOKLADY_CLIENT_", toml_file=str(file)
        )

        @classmethod
        def settings_customise_sources(
            cls,
            settings_cls: type[BaseSettings],
            init_settings: PydanticBaseSettingsSource,
            env_settings: PydanticBaseSettingsSource,
            dotenv_settings: PydanticBaseSettingsSource,
            file_secret_settings: PydanticBaseSettingsSource,
        ) -> tuple[PydanticBaseSettingsSource, ...]:
            return (
                init_settings,
                env_settings,
                TomlConfigSettingsSource(settings_cls),
            )

    try:
        return _Loaded()
    except (ValidationError, OSError) as exc:
        raise ConfigError(f"{file}: {exc}") from exc


def save_settings(settings: Settings, path: Path | None = None) -> Path:
    """Persist the whole document back to TOML (atomic replace)."""
    file = path or config_path()
    file.parent.mkdir(parents=True, exist_ok=True)
    text = dump_toml(settings.model_dump(mode="json", exclude_none=True))
    tmp = file.with_suffix(".toml.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(file)
    return file


def dump_toml(data: dict[str, Any]) -> str:
    """Minimal TOML writer covering the shapes used by :class:`Settings`."""
    lines: list[str] = []
    _dump_scalars(data, lines)
    _dump_tables(data, lines, prefix=[])
    return "\n".join(lines) + "\n"


def _dump_scalars(data: dict[str, Any], lines: list[str]) -> None:
    for key, value in data.items():
        if isinstance(value, dict):
            continue
        if isinstance(value, list):
            if not value or not all(isinstance(item, dict) for item in value):
                lines.append(f"{key} = {_toml_literal(value)}")
            continue
        lines.append(f"{key} = {_toml_literal(value)}")


def _dump_tables(data: dict[str, Any], lines: list[str], prefix: list[str]) -> None:
    for key, value in data.items():
        if isinstance(value, dict):
            header = ".".join([*prefix, key])
            if lines and lines[-1]:
                lines.append("")
            lines.append(f"[{header}]")
            _dump_scalars(value, lines)
            _dump_tables(value, lines, [*prefix, key])
        elif isinstance(value, list) and value and all(isinstance(i, dict) for i in value):
            header = ".".join([*prefix, key])
            for item in value:
                if lines and lines[-1]:
                    lines.append("")
                lines.append(f"[[{header}]]")
                _dump_scalars(item, lines)
                _dump_tables(item, lines, [*prefix, key])


def _toml_literal(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    if isinstance(value, list):
        return "[" + ", ".join(_toml_literal(item) for item in value) + "]"
    raise TypeError(f"unsupported TOML value: {type(value).__name__}")


def _safe_dir_name(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in name).strip("._")
