import asyncio
import json
import sqlite3
import time
from typing import Any, List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field

from autopilot.memory.base import BaseMemory
from autopilot.memory.store import DEFAULT_DB_PATH, get_connection


class Episode(BaseModel):
    """One completed agent run: what was asked, what happened, how it ended."""
    id: str = Field(default_factory=lambda: uuid4().hex)
    session_id: str = "default"
    query: str
    answer: str
    status: str
    created_at: float = 0.0
    metadata: dict = Field(default_factory=dict)


class EpisodicMemory(BaseMemory[Episode]):
    """
    Recall of past interactions/events. Retrieval here is deliberately simple -
    recency plus substring matching on query/answer - because "have I seen this
    before / what did I just do" doesn't need fuzzy semantic ranking the way
    open-ended fact lookup does (see SemanticMemory for that case).
    """

    def __init__(self, conn: Optional[sqlite3.Connection] = None, db_path: str = DEFAULT_DB_PATH) -> None:
        self.conn = conn or get_connection(db_path)

    def _insert(self, episode: Episode) -> None:
        self.conn.execute(
            "INSERT INTO episodic_memory (id, session_id, query, answer, status, created_at, metadata) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                episode.id,
                episode.session_id,
                episode.query,
                episode.answer,
                episode.status,
                episode.created_at or time.time(),
                json.dumps(episode.metadata),
            ),
        )
        self.conn.commit()

    async def add(self, memory: Episode) -> None:
        await asyncio.to_thread(self._insert, memory)

    @staticmethod
    def _row_to_episode(row: sqlite3.Row) -> Episode:
        data = dict(row)
        data["metadata"] = json.loads(data["metadata"]) if data.get("metadata") else {}
        return Episode(**data)

    def _get_row(self, memory_id: str) -> Optional[sqlite3.Row]:
        cursor = self.conn.execute("SELECT * FROM episodic_memory WHERE id = ?", (memory_id,))
        return cursor.fetchone()

    async def get(self, memory_id: str) -> Optional[Episode]:
        row = await asyncio.to_thread(self._get_row, memory_id)
        return self._row_to_episode(row) if row else None

    def _search_rows(self, query: str, limit: int, session_id: Optional[str]) -> List[sqlite3.Row]:
        like = f"%{query}%"
        if session_id is not None:
            cursor = self.conn.execute(
                "SELECT * FROM episodic_memory WHERE session_id = ? AND (query LIKE ? OR answer LIKE ?) "
                "ORDER BY created_at DESC LIMIT ?",
                (session_id, like, like, limit),
            )
        else:
            cursor = self.conn.execute(
                "SELECT * FROM episodic_memory WHERE query LIKE ? OR answer LIKE ? "
                "ORDER BY created_at DESC LIMIT ?",
                (like, like, limit),
            )
        return cursor.fetchall()

    async def search(
        self,
        query: str,
        limit: int = 5,
        session_id: Optional[str] = None,
        **kwargs: Any,
    ) -> List[Episode]:
        rows = await asyncio.to_thread(self._search_rows, query, limit, session_id)
        return [self._row_to_episode(row) for row in rows]

    def _update(self, memory_id: str, episode: Episode) -> None:
        self.conn.execute(
            "UPDATE episodic_memory SET session_id=?, query=?, answer=?, status=?, metadata=? WHERE id=?",
            (episode.session_id, episode.query, episode.answer, episode.status, json.dumps(episode.metadata), memory_id),
        )
        self.conn.commit()

    async def update(self, memory_id: str, memory: Episode) -> None:
        await asyncio.to_thread(self._update, memory_id, memory)

    def _delete(self, memory_id: str) -> None:
        self.conn.execute("DELETE FROM episodic_memory WHERE id = ?", (memory_id,))
        self.conn.commit()

    async def delete(self, memory_id: str) -> None:
        await asyncio.to_thread(self._delete, memory_id)

    def _clear(self) -> None:
        self.conn.execute("DELETE FROM episodic_memory")
        self.conn.commit()

    async def clear(self) -> None:
        await asyncio.to_thread(self._clear)
