from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any


class SQLiteCache:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS responses (
                    url TEXT PRIMARY KEY,
                    fetched_at INTEGER NOT NULL,
                    status_code INTEGER NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def get(self, url: str, ttl_seconds: int) -> dict[str, Any] | None:
        now = int(time.time())
        with self._connect() as conn:
            row = conn.execute(
                "SELECT fetched_at, payload FROM responses WHERE url = ?", (url,)
            ).fetchone()
            if row is None:
                return None
            age = now - int(row["fetched_at"])
            if age > ttl_seconds:
                return None
            try:
                return json.loads(row["payload"])
            except json.JSONDecodeError:
                return None

    def set(self, url: str, status_code: int, payload: dict[str, Any] | list[Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO responses(url, fetched_at, status_code, payload)
                VALUES(?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                    fetched_at=excluded.fetched_at,
                    status_code=excluded.status_code,
                    payload=excluded.payload
                """,
                (url, int(time.time()), status_code, json.dumps(payload)),
            )
            conn.commit()
