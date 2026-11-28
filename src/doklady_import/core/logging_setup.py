"""Rotating file logging with a stable, filterable event format.

Log lines: ``ts | level | logger | message`` – the message starts with a
stable event code (e.g. ``batch.claimed``) so filtering works regardless of
the UI language.
"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"


def setup_logging(level: str, directory: Path) -> Path:
    """Configure root logging into ``<directory>/logs/connector.log``."""
    log_dir = directory / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / "connector.log"
    handler = RotatingFileHandler(
        path, maxBytes=5_000_000, backupCount=5, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter(_FORMAT))
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    root.addHandler(handler)
    if not getattr(sys, "frozen", False):
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter(_FORMAT))
        root.addHandler(console)
    return path
