"""SQLite state: audit log with filters, attachment cache, purge."""

from __future__ import annotations

from pathlib import Path

from doklady_import.core.state import StateStore


def _store(tmp_path: Path) -> StateStore:
    return StateStore(tmp_path / "state.sqlite3")


def test_log_and_recent_order(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.log("F1", "batch.claimed", message="3")
    store.log("F2", "invoice.synced", entity_id="abc", status="synced")
    entries = store.recent()
    assert [e.event for e in entries] == ["invoice.synced", "batch.claimed"]
    assert entries[0].profile == "F2"
    store.close()


def test_filters(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.log("F1", "invoice.synced", entity_id="a1", ref="2026001", status="synced")
    store.log("F1", "invoice.failed", entity_id="a2", ref="2026002", status="error")
    assert [e.status for e in store.recent(status="error")] == ["error"]
    assert [e.entity_id for e in store.recent(text="2026001")] == ["a1"]
    assert store.recent(profile="jinny") == []
    store.close()


def test_attachment_cache_tracks_file(tmp_path: Path) -> None:
    store = _store(tmp_path)
    file = tmp_path / "f.pdf"
    file.write_bytes(b"%PDF")
    store.remember_attachment("inv-1", file)
    assert store.attachment_path("inv-1") == file
    file.unlink()
    assert store.attachment_path("inv-1") is None
    assert store.attachment_path("inv-2") is None
    store.close()


def test_purge_older_than(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.log("F1", "batch.claimed", message="1")
    assert store.purge_log_older_than(365) == 0  # fresh entry survives
    import sqlite3

    with sqlite3.connect(tmp_path / "state.sqlite3") as conn:
        conn.execute(
            "INSERT INTO import_log (ts, profile, event) VALUES ('2020-01-01T00:00:00','F1','old')"
        )
        conn.commit()
    assert store.purge_log_older_than(365) == 1
    assert [e.event for e in store.recent()] == ["batch.claimed"]
    store.close()
