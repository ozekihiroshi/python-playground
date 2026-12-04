from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import time


class PlaygroundStorage:
    def __init__(self, db_path: str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS user_notebooks (
                    user_id TEXT NOT NULL,
                    lesson_id TEXT NOT NULL,
                    cells_json TEXT NOT NULL,
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY (user_id, lesson_id)
                );
                CREATE TABLE IF NOT EXISTS lti_states (
                    state TEXT PRIMARY KEY,
                    nonce TEXT NOT NULL,
                    target_lesson TEXT NOT NULL DEFAULT '',
                    expires_at INTEGER NOT NULL
                );
                """
            )

    def get_lesson_cells(self, user_id: str, lesson_id: str) -> list[dict[str, str]] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT cells_json FROM user_notebooks WHERE user_id = ? AND lesson_id = ?",
                (user_id, lesson_id),
            ).fetchone()
        if row is None:
            return None
        try:
            data = json.loads(row["cells_json"])
            return data if isinstance(data, list) else None
        except Exception:
            return None

    def save_lesson_cells(self, user_id: str, lesson_id: str, cells: list[dict[str, str]]) -> None:
        now = int(time.time())
        payload = json.dumps(cells, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_notebooks (user_id, lesson_id, cells_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id, lesson_id) DO UPDATE SET
                    cells_json = excluded.cells_json,
                    updated_at = excluded.updated_at
                """,
                (user_id, lesson_id, payload, now),
            )

    def reset_lesson_cells(self, user_id: str, lesson_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM user_notebooks WHERE user_id = ? AND lesson_id = ?",
                (user_id, lesson_id),
            )

    def create_lti_state(self, state: str, nonce: str, target_lesson: str, ttl: int = 300) -> None:
        now = int(time.time())
        with self._connect() as conn:
            conn.execute("DELETE FROM lti_states WHERE expires_at < ?", (now,))
            conn.execute(
                "INSERT INTO lti_states (state, nonce, target_lesson, expires_at) VALUES (?, ?, ?, ?)",
                (state, nonce, target_lesson, now + ttl),
            )

    def consume_lti_state(self, state: str) -> tuple[str, str] | None:
        now = int(time.time())
        with self._connect() as conn:
            row = conn.execute(
                "SELECT nonce, target_lesson, expires_at FROM lti_states WHERE state = ?",
                (state,),
            ).fetchone()
            conn.execute("DELETE FROM lti_states WHERE state = ? OR expires_at < ?", (state, now))
        if row is None or int(row["expires_at"]) < now:
            return None
        return str(row["nonce"]), str(row["target_lesson"])
