import asyncio
import sqlite3
import time
from typing import Any, List, Optional

from pydantic import BaseModel

from autopilot.memory.base import BaseMemory
from autopilot.memory.store import DEFAULT_DB_PATH, get_connection


class WorkingItem(BaseModel):
    """A single key/value slot in the current task's scratchpad."""
    key: str
    value: str
    updated_at: float = 0.0


class WorkingMemory(BaseMemory[WorkingItem]):
    """
    Per-session scratchpad for the current task: intermediate results, extracted
    variables, anything the agent needs to remember for the rest of *this* run
    but that isn't worth keeping once the run is over. Scoped to one `session_id`.
    """

    def __init__(
        self,
        session_id: str = "default",
        conn: Optional[sqlite3.Connection] = None,
        db_path: str = DEFAULT_DB_PATH,
    ) -> None:
        self.session_id = session_id
        self.conn = conn or get_connection(db_path)

    def _upsert(self, key: str, value: str, updated_at: float) -> None:
        self.conn.execute(
            "INSERT INTO working_memory (session_id, key, value, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(session_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (self.session_id, key, value, updated_at),
        )
        self.conn.commit()

    async def add(self, memory: WorkingItem) -> None:
        await asyncio.to_thread(self._upsert, memory.key, memory.value, memory.updated_at or time.time())

    def _get_row(self, key: str) -> Optional[sqlite3.Row]:
        cursor = self.conn.execute(
            "SELECT key, value, updated_at FROM working_memory WHERE session_id = ? AND key = ?",
            (self.session_id, key),
        )
        return cursor.fetchone()

    async def get(self, memory_id: str) -> Optional[WorkingItem]:
        row = await asyncio.to_thread(self._get_row, memory_id)
        return WorkingItem(**dict(row)) if row else None

    def _search_rows(self, query: str, limit: int) -> List[sqlite3.Row]:
        like = f"%{query}%"
        cursor = self.conn.execute(
            "SELECT key, value, updated_at FROM working_memory "
            "WHERE session_id = ? AND (key LIKE ? OR value LIKE ?) "
            "ORDER BY updated_at DESC LIMIT ?",
            (self.session_id, like, like, limit),
        )
        return cursor.fetchall()

    async def search(self, query: str, limit: int = 5, **kwargs: Any) -> List[WorkingItem]:
        rows = await asyncio.to_thread(self._search_rows, query, limit)
        return [WorkingItem(**dict(row)) for row in rows]

    async def update(self, memory_id: str, memory: WorkingItem) -> None:
        await self.add(memory)

    def _delete_row(self, key: str) -> None:
        self.conn.execute(
            "DELETE FROM working_memory WHERE session_id = ? AND key = ?", (self.session_id, key)
        )
        self.conn.commit()

    async def delete(self, memory_id: str) -> None:
        await asyncio.to_thread(self._delete_row, memory_id)

    def _clear_rows(self) -> None:
        self.conn.execute("DELETE FROM working_memory WHERE session_id = ?", (self.session_id,))
        self.conn.commit()

    async def clear(self) -> None:
        await asyncio.to_thread(self._clear_rows)
