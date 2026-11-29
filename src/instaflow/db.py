from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from instaflow.models import ProcessedNote


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    """Shortcode gate and capture inbox. One row per Instagram shortcode."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notes (
                    shortcode TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    note_path TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    status TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS inbox (
                    shortcode TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'api',
                    status TEXT NOT NULL DEFAULT 'pending',
                    error TEXT,
                    queued_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    @contextmanager
    def _connect(self):
        with self._lock:
            conn = sqlite3.connect(self.path, timeout=30.0)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    def get(self, shortcode: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM notes WHERE shortcode = ?",
                (shortcode,),
            ).fetchone()
            return dict(row) if row else None

    def upsert(self, note: ProcessedNote, note_path: str) -> None:
        payload = note.model_dump_json()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO notes (shortcode, url, note_path, payload, status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(shortcode) DO UPDATE SET
                    url = excluded.url,
                    note_path = excluded.note_path,
                    payload = excluded.payload,
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (note.shortcode, note.url, note_path, payload, note.status, note.updated_at),
            )

    def load_note(self, shortcode: str) -> tuple[ProcessedNote, str] | None:
        row = self.get(shortcode)
        if row is None:
            return None
        return ProcessedNote.model_validate_json(row["payload"]), row["note_path"]

    def get_inbox(self, shortcode: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM inbox WHERE shortcode = ?",
                (shortcode,),
            ).fetchone()
            return dict(row) if row else None

    def enqueue_inbox(self, shortcode: str, url: str, source: str = "api") -> tuple[str, dict]:
        """Queue a shortcode if not already saved or pending/ingesting. Returns (outcome, row)."""
        with self._connect() as conn:
            existing_note = conn.execute(
                "SELECT shortcode, url, note_path, status, updated_at FROM notes WHERE shortcode = ?",
                (shortcode,),
            ).fetchone()
            if existing_note is not None:
                return "already_saved", dict(existing_note)

            existing_inbox = conn.execute(
                "SELECT * FROM inbox WHERE shortcode = ?",
                (shortcode,),
            ).fetchone()
            if existing_inbox is not None and existing_inbox["status"] in {"pending", "ingesting"}:
                return "already_queued", dict(existing_inbox)

            now = _utc_now()
            conn.execute(
                """
                INSERT INTO inbox (shortcode, url, source, status, error, queued_at, updated_at)
                VALUES (?, ?, ?, 'pending', NULL, ?, ?)
                ON CONFLICT(shortcode) DO UPDATE SET
                    url = excluded.url,
                    source = excluded.source,
                    status = 'pending',
                    error = NULL,
                    queued_at = excluded.queued_at,
                    updated_at = excluded.updated_at
                """,
                (shortcode, url, source, now, now),
            )
            row = conn.execute(
                "SELECT * FROM inbox WHERE shortcode = ?",
                (shortcode,),
            ).fetchone()
            return "stacked", dict(row)

    def list_inbox(self, status: str | None = None) -> list[dict]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM inbox WHERE status = ? ORDER BY queued_at DESC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM inbox ORDER BY CASE status "
                    "WHEN 'ingesting' THEN 0 WHEN 'pending' THEN 1 WHEN 'failed' THEN 2 ELSE 3 END, queued_at DESC"
                ).fetchall()
            return [dict(row) for row in rows]

    def inbox_counts(self) -> dict[str, int]:
        counts = {"pending": 0, "ingesting": 0, "done": 0, "failed": 0, "total": 0}
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM inbox GROUP BY status"
            ).fetchall()
            for row in rows:
                st = row["status"]
                cnt = int(row["cnt"])
                if st in counts:
                    counts[st] = cnt
                counts["total"] += cnt
        return counts

    def claim_pending_inbox(self) -> list[dict]:
        """Atomically transition pending inbox items to ingesting and return them."""
        now = _utc_now()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM inbox WHERE status = 'pending' ORDER BY queued_at ASC"
            ).fetchall()
            if not rows:
                return []
            conn.execute(
                "UPDATE inbox SET status = 'ingesting', error = NULL, updated_at = ? WHERE status = 'pending'",
                (now,),
            )
            return [dict(row) for row in rows]

    def mark_inbox_status(self, shortcode: str, status: str, error: str | None = None) -> None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                "UPDATE inbox SET status = ?, error = ?, updated_at = ? WHERE shortcode = ?",
                (status, error, now, shortcode),
            )

    def delete_inbox(self, shortcode: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM inbox WHERE shortcode = ?", (shortcode,))
            return cur.rowcount > 0
