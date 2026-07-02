"""
A.C.E Long-Term Memory
Durable user preferences and standing facts: key -> value, persisted across
sessions in SQLite. Populated explicitly (CLI 'remember' command) or
automatically by the auto-learn extractor after a conversation turn.
"""
from datetime import datetime, timezone
from typing import Optional

from ace.memory.db import MemoryDB


class LongTermMemory:
    def __init__(self, db: MemoryDB):
        self._db = db

    def set(self, key: str, value: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._db.lock:
            self._db.conn.execute(
                "INSERT INTO preferences (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (key.strip(), value.strip(), now),
            )
            self._db.conn.commit()

    def get(self, key: str) -> Optional[str]:
        row = self._db.conn.execute(
            "SELECT value FROM preferences WHERE key = ?", (key.strip(),)
        ).fetchone()
        return row[0] if row else None

    def all(self) -> dict:
        rows = self._db.conn.execute(
            "SELECT key, value FROM preferences ORDER BY updated_at DESC"
        ).fetchall()
        return {k: v for k, v in rows}

    def delete(self, key: str) -> bool:
        with self._db.lock:
            cur = self._db.conn.execute("DELETE FROM preferences WHERE key = ?", (key.strip(),))
            self._db.conn.commit()
            return cur.rowcount > 0
