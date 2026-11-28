"""Shared fixtures for the connector tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest


@pytest.fixture
def app_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Path, Path]]:
    """Point config + data directories at a temp directory."""
    config = tmp_path / "config"
    data = tmp_path / "data"
    monkeypatch.setenv("DOKLADY_CLIENT_CONFIG_DIR", str(config))
    monkeypatch.setenv("DOKLADY_CLIENT_DATA_DIR", str(data))
    monkeypatch.delenv("DOKLADY_CLIENT_LANGUAGE", raising=False)
    yield config, data
