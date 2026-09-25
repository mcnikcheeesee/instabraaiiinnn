from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from instaflow.models import ProcessedNote


class Database:
    """Shortcode gate. One row per Instagram shortcode, one note path."""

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
