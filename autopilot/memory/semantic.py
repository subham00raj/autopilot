import asyncio
import json
import sqlite3
import time
from typing import Any, List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field
from rank_bm25 import BM25Okapi

from logger import get_logger
from autopilot.memory.base import BaseMemory
from autopilot.memory.embeddings import cosine_similarity, embed, pack_embedding, unpack_embedding
from autopilot.memory.store import DEFAULT_DB_PATH, get_connection

logger = get_logger(__name__)

RRF_K = 60


class Fact(BaseModel):
    """A single piece of knowledge the agent has learned, retrievable by meaning, not just keyword."""
    id: str = Field(default_factory=lambda: uuid4().hex)
    text: str
    tags: List[str] = Field(default_factory=list)
    created_at: float = 0.0


class SemanticMemory(BaseMemory[Fact]):
    """
    Long-term knowledge store with hybrid retrieval: BM25 (lexical, exact-term
    precision) and OpenAI-embedding cosine similarity (fuzzy/paraphrase recall),
    fused via Reciprocal Rank Fusion. Both rankers run over the full in-DB corpus
    on every search - fine at the scale this framework targets; a corpus that
    grows into the tens of thousands of facts would need the BM25 index built
    once and kept warm instead of rebuilt per call.
    """

    def __init__(self, conn: Optional[sqlite3.Connection] = None, db_path: str = DEFAULT_DB_PATH) -> None:
        self.conn = conn or get_connection(db_path)

    def _insert(self, fact: Fact, embedding: list[float]) -> None:
        self.conn.execute(
            "INSERT INTO semantic_memory (id, text, embedding, tags, created_at) VALUES (?, ?, ?, ?, ?)",
            (fact.id, fact.text, pack_embedding(embedding), json.dumps(fact.tags), fact.created_at or time.time()),
        )
        self.conn.commit()

    async def add(self, memory: Fact) -> None:
        embedding = await embed(memory.text)
        await asyncio.to_thread(self._insert, memory, embedding)

    @staticmethod
    def _row_to_fact(row: sqlite3.Row) -> Fact:
        data = dict(row)
        return Fact(
            id=data["id"],
            text=data["text"],
            tags=json.loads(data["tags"]) if data.get("tags") else [],
            created_at=data["created_at"],
        )

    def _get_row(self, memory_id: str) -> Optional[sqlite3.Row]:
        cursor = self.conn.execute("SELECT * FROM semantic_memory WHERE id = ?", (memory_id,))
        return cursor.fetchone()

    async def get(self, memory_id: str) -> Optional[Fact]:
        row = await asyncio.to_thread(self._get_row, memory_id)
        return self._row_to_fact(row) if row else None

    def _all_rows(self) -> List[sqlite3.Row]:
        cursor = self.conn.execute("SELECT * FROM semantic_memory")
        return cursor.fetchall()

    async def search(self, query: str, limit: int = 5, **kwargs: Any) -> List[Fact]:
        rows = await asyncio.to_thread(self._all_rows)
        if not rows:
            return []
        logger.info("semantic memory: hybrid search over %d fact(s)", len(rows))

        tokenized_corpus = [row["text"].lower().split() for row in rows]
        bm25 = BM25Okapi(tokenized_corpus)
        bm25_scores = bm25.get_scores(query.lower().split())
        bm25_ranking = sorted(range(len(rows)), key=lambda i: bm25_scores[i], reverse=True)
        bm25_rank_of = {doc_index: rank for rank, doc_index in enumerate(bm25_ranking)}

        query_embedding = await embed(query)
        embed_scores = [
            cosine_similarity(query_embedding, unpack_embedding(row["embedding"]) if row["embedding"] else [])
            for row in rows
        ]
        embed_ranking = sorted(range(len(rows)), key=lambda i: embed_scores[i], reverse=True)
        embed_rank_of = {doc_index: rank for rank, doc_index in enumerate(embed_ranking)}

        fused = sorted(
            range(len(rows)),
            key=lambda i: (1 / (RRF_K + bm25_rank_of[i] + 1)) + (1 / (RRF_K + embed_rank_of[i] + 1)),
            reverse=True,
        )
        return [self._row_to_fact(rows[i]) for i in fused[:limit]]

    def _update(self, memory_id: str, fact: Fact, embedding: list[float]) -> None:
        self.conn.execute(
            "UPDATE semantic_memory SET text=?, embedding=?, tags=? WHERE id=?",
            (fact.text, pack_embedding(embedding), json.dumps(fact.tags), memory_id),
        )
        self.conn.commit()

    async def update(self, memory_id: str, memory: Fact) -> None:
        embedding = await embed(memory.text)
        await asyncio.to_thread(self._update, memory_id, memory, embedding)

    def _delete(self, memory_id: str) -> None:
        self.conn.execute("DELETE FROM semantic_memory WHERE id = ?", (memory_id,))
        self.conn.commit()

    async def delete(self, memory_id: str) -> None:
        await asyncio.to_thread(self._delete, memory_id)

    def _clear(self) -> None:
        self.conn.execute("DELETE FROM semantic_memory")
        self.conn.commit()

    async def clear(self) -> None:
        await asyncio.to_thread(self._clear)
