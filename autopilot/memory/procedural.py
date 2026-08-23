import asyncio
import sqlite3
import time
from typing import Any, List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field

from autopilot.memory.base import BaseMemory
from autopilot.memory.store import DEFAULT_DB_PATH, get_connection


class Procedure(BaseModel):
    """A learned trigger -> procedure rule, e.g. a tool-call sequence that worked before."""
    id: str = Field(default_factory=lambda: uuid4().hex)
    trigger: str
    procedure: str
    success_count: int = 1
    created_at: float = 0.0


class ProceduralMemory(BaseMemory[Procedure]):
    """
    "How to do X" knowledge. `trigger` is unique - adding the same trigger again
    just increments `success_count` on the existing row instead of duplicating it,
    so procedures that keep working rise to the top of `search`.
    """

    def __init__(self, conn: Optional[sqlite3.Connection] = None, db_path: str = DEFAULT_DB_PATH) -> None:
        self.conn = conn or get_connection(db_path)

    def _upsert(self, procedure: Procedure) -> None:
        self.conn.execute(
            "INSERT INTO procedural_memory (id, trigger, procedure, success_count, created_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(trigger) DO UPDATE SET "
            "procedure = excluded.procedure, success_count = procedural_memory.success_count + 1",
            (procedure.id, procedure.trigger, procedure.procedure, procedure.success_count, procedure.created_at or time.time()),
        )
        self.conn.commit()

    async def add(self, memory: Procedure) -> None:
        await asyncio.to_thread(self._upsert, memory)

    def _get_row(self, memory_id: str) -> Optional[sqlite3.Row]:
        cursor = self.conn.execute("SELECT * FROM procedural_memory WHERE id = ?", (memory_id,))
        return cursor.fetchone()

    async def get(self, memory_id: str) -> Optional[Procedure]:
        row = await asyncio.to_thread(self._get_row, memory_id)
        return Procedure(**dict(row)) if row else None

    def _search_rows(self, query: str, limit: int) -> List[sqlite3.Row]:
        like = f"%{query}%"
        cursor = self.conn.execute(
            "SELECT * FROM procedural_memory WHERE trigger LIKE ? ORDER BY success_count DESC LIMIT ?",
            (like, limit),
        )
        return cursor.fetchall()

    async def search(self, query: str, limit: int = 5, **kwargs: Any) -> List[Procedure]:
        rows = await asyncio.to_thread(self._search_rows, query, limit)
        return [Procedure(**dict(row)) for row in rows]

    def _update(self, memory_id: str, procedure: Procedure) -> None:
        self.conn.execute(
            "UPDATE procedural_memory SET trigger=?, procedure=?, success_count=? WHERE id=?",
            (procedure.trigger, procedure.procedure, procedure.success_count, memory_id),
        )
        self.conn.commit()

    async def update(self, memory_id: str, memory: Procedure) -> None:
        await asyncio.to_thread(self._update, memory_id, memory)

    def _delete(self, memory_id: str) -> None:
        self.conn.execute("DELETE FROM procedural_memory WHERE id = ?", (memory_id,))
        self.conn.commit()

    async def delete(self, memory_id: str) -> None:
        await asyncio.to_thread(self._delete, memory_id)

    def _clear(self) -> None:
        self.conn.execute("DELETE FROM procedural_memory")
        self.conn.commit()

    async def clear(self) -> None:
        await asyncio.to_thread(self._clear)
