"""Configuration load/save round-trip, validation and TOML writer."""

from __future__ import annotations

from pathlib import Path

import pytest

from doklady_import.core.config import (
    DEFAULT_SERVER_URL,
    ConfigError,
    PohodaSettings,
    Profile,
    Settings,
    config_path,
    dump_toml,
    load_settings,
    save_settings,
)


def _profile(name: str = "Firma s.r.o.") -> Profile:
    return Profile(
        name=name,
        pohoda=PohodaSettings(db_path=Path("C:/pohoda/data")),
    )


def test_defaults_without_file(app_dirs: tuple[Path, Path]) -> None:
    settings = load_settings()
    assert settings.profiles == []
    assert settings.language == "auto"
    assert settings.log_level == "INFO"


def test_roundtrip_keeps_profiles(app_dirs: tuple[Path, Path]) -> None:
    settings = Settings(profiles=[_profile()])
    written = save_settings(settings)
    assert written == config_path()
    loaded = load_settings()
    assert len(loaded.profiles) == 1
    profile = loaded.profiles[0]
    assert profile.name == "Firma s.r.o."
    assert profile.server_url == DEFAULT_SERVER_URL
    assert profile.pohoda.db_path == Path("C:/pohoda/data")
    assert profile.period_policy == "keep"


def test_dump_toml_writes_table_array() -> None:
    text = dump_toml(
        {
            "language": "cs",
            "profiles": [
                {"name": "A", "pohoda": {"db_path": "d1", "mode": "background"}},
                {"name": "B", "pohoda": {"db_path": "d2", "mode": "exclusive"}},
            ],
        }
    )
    assert "[[profiles]]" in text
    assert "[profiles.pohoda]" in text
    assert 'db_path = "d1"' in text
    assert 'db_path = "d2"' in text


def test_invalid_values_raise_config_error(app_dirs: tuple[Path, Path]) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[profiles]\nname = 5\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_settings()


def test_server_url_normalized_and_validated() -> None:
    profile = Profile(
        name="x", server_url="https://a.test/", pohoda=PohodaSettings(db_path=Path("."))
    )
    assert profile.server_url == "https://a.test"
    with pytest.raises(ValueError, match="http"):
        Profile(name="x", server_url="ftp://a.test", pohoda=PohodaSettings(db_path=Path(".")))


def test_ico_must_be_digits() -> None:
    settings = PohodaSettings(db_path=Path("."), ico="12345678")
    assert settings.ico == "12345678"
    with pytest.raises(ValueError, match="ICO"):
        PohodaSettings(db_path=Path("."), ico="1234567A")


def test_attachments_dir_default(app_dirs: tuple[Path, Path]) -> None:
    _, data = app_dirs
    profile = _profile("Firma A")
    assert profile.resolved_attachments_dir == data / "attachments" / "Firma_A"
