"""Local SQLite state: import audit log + attachment cache.

The server owns the document workflow; this store only backs the in-app log
viewer, keeps a record of what was reported and avoids re-downloading
attachments that are already on disk.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS import_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    profile TEXT NOT NULL,
    event TEXT NOT NULL,
    entity_type TEXT,
    entity_id TEXT,
    ref TEXT,
    status TEXT,
    message TEXT,
    duration_ms INTEGER
);
CREATE TABLE IF NOT EXISTS attachments (
    invoice_id TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    downloaded_at TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class LogEntry:
    id: int
    ts: str
    profile: str
    event: str
    entity_type: str | None
    entity_id: str | None
    ref: str | None
    status: str | None
    message: str | None
    duration_ms: int | None


class StateStore:
    """Thread-safe wrapper (tray worker + UI read from different threads)."""

    def __init__(self, db_path: Path) -> None:
        self._lock = threading.Lock()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def log(
        self,
        profile: str,
        event: str,
        *,
        entity_type: str | None = None,
        entity_id: str | None = None,
        ref: str | None = None,
        status: str | None = None,
        message: str | None = None,
        duration_ms: int | None = None,
    ) -> LogEntry:
        ts = datetime.now(UTC).isoformat(timespec="seconds")
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO import_log (ts, profile, event, entity_type, entity_id,"
                " ref, status, message, duration_ms) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    ts,
                    profile,
                    event,
                    entity_type,
                    entity_id,
                    ref,
                    status,
                    message,
                    duration_ms,
                ),
            )
            self._conn.commit()
        return LogEntry(
            id=int(cursor.lastrowid or 0),
            ts=ts,
            profile=profile,
            event=event,
            entity_type=entity_type,
            entity_id=entity_id,
            ref=ref,
            status=status,
            message=message,
            duration_ms=duration_ms,
        )

    def recent(
        self,
        *,
        limit: int = 200,
        profile: str | None = None,
        status: str | None = None,
        text: str | None = None,
    ) -> list[LogEntry]:
        query = "SELECT id, ts, profile, event, entity_type, entity_id, ref, status,"
        query += " message, duration_ms FROM import_log"
        conditions: list[str] = []
        params: list[object] = []
        if profile:
            conditions.append("profile = ?")
            params.append(profile)
        if status:
            conditions.append("status = ?")
            params.append(status)
        if text:
            conditions.append(
                "(event LIKE ? OR message LIKE ? OR ref LIKE ? OR entity_id LIKE ?)"
            )
            like = f"%{text}%"
            params.extend([like, like, like, like])
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
        return [LogEntry(*row) for row in rows]

    def remember_attachment(self, invoice_id: str, path: Path) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO attachments (invoice_id, path, downloaded_at)"
                " VALUES (?,?,?)",
                (invoice_id, str(path), datetime.now(UTC).isoformat(timespec="seconds")),
            )
            self._conn.commit()

    def attachment_path(self, invoice_id: str) -> Path | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT path FROM attachments WHERE invoice_id = ?", (invoice_id,)
            ).fetchone()
        if not row:
            return None
        path = Path(row[0])
        return path if path.is_file() else None

    def purge_log_older_than(self, days: int) -> int:
        with self._lock:
            cursor = self._conn.execute(
                "DELETE FROM import_log WHERE ts < datetime('now', ?)",
                (f"-{int(days)} days",),
            )
            self._conn.commit()
        return int(cursor.rowcount)

    def to_json(self, entries: list[LogEntry]) -> str:
        return json.dumps([asdict(entry) for entry in entries], ensure_ascii=False)
