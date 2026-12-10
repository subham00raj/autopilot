"""PostgreSQL memory backend for production: chat sessions and their messages.

Security:
- Every query filters by ``user_id``, and row-level security (RLS) enforces the
  same rule inside the database: each transaction sets ``app.user_id`` and the
  policies only expose rows whose ``user_id`` matches. A bug that drops a WHERE
  clause still cannot read another user's rows.
- RLS is FORCEd, so it also applies to the table owner. It does not apply to
  superusers or roles with BYPASSRLS: run the app as an ordinary role.
- Use TLS in production: put ``sslmode=verify-full`` in the DSN, or pass an
  ``ssl`` context.

Scaling: asyncpg connection pool and indexes on every per-user lookup.
Migrations take an advisory lock, so several app instances can start at once.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import asyncpg

from autopilot.llm.message import ChatMessage
from autopilot.memory.backend import DEFAULT_SESSION_TITLE, Session, StoredMessage, Summary
from autopilot.memory.serialization import message_from_dict, message_to_dict

_MIGRATION_LOCK = 0x6175746F70696C6F  # "autopilo"

_TABLES = ("chat_sessions", "chat_messages", "chat_summaries")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_sessions (
    id uuid PRIMARY KEY,
    user_id text NOT NULL,
    title text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS chat_sessions_user_updated
    ON chat_sessions (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS chat_messages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES chat_sessions (id) ON DELETE CASCADE,
    user_id text NOT NULL,
    role text NOT NULL,
    body jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS chat_messages_session_id
    ON chat_messages (session_id, id DESC);

-- One running summary per session, of its messages up to through_id.
CREATE TABLE IF NOT EXISTS chat_summaries (
    session_id uuid PRIMARY KEY REFERENCES chat_sessions (id) ON DELETE CASCADE,
    user_id text NOT NULL,
    summary text NOT NULL,
    through_id bigint NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
"""


_RLS = """
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE tablename = '{table}' AND policyname = '{table}_owner'
    ) THEN
        CREATE POLICY {table}_owner ON {table}
            USING (user_id = current_setting('app.user_id', true))
            WITH CHECK (user_id = current_setting('app.user_id', true));
    END IF;
END $$;
"""


def _uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except (ValueError, TypeError, AttributeError):
        return None


def _session(row: asyncpg.Record) -> Session:
    return Session(
        id=str(row["id"]),
        user_id=row["user_id"],
        title=row["title"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def _init_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


class PostgresBackend:
    def __init__(
        self,
        dsn: str,
        *,
        min_pool_size: int = 1,
        max_pool_size: int = 10,
        migrate: bool = True,
        **pool_kwargs: Any,
    ) -> None:
        self.dsn = dsn
        self.min_pool_size = min_pool_size
        self.max_pool_size = max_pool_size
        self.migrate = migrate
        self.pool_kwargs = pool_kwargs
        self._pool: asyncpg.Pool | None = None

    # ------------------------------------------------------------ lifecycle
    async def setup(self) -> None:
        if self._pool is not None:
            return
        if self.migrate:
            await self._migrate()
        self._pool = await asyncpg.create_pool(
            self.dsn,
            min_size=self.min_pool_size,
            max_size=self.max_pool_size,
            init=_init_connection,
            **self.pool_kwargs,
        )

    async def _migrate(self) -> None:
        conn = await asyncpg.connect(self.dsn, **self.pool_kwargs)
        try:
            async with conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock($1)", _MIGRATION_LOCK)
                await conn.execute(_SCHEMA)
                for table in _TABLES:
                    await conn.execute(_RLS.format(table=table))
        finally:
            await conn.close()

    async def close(self) -> None:
        if self._pool is not None:
            pool, self._pool = self._pool, None
            await pool.close()

    def _acquire(self) -> Any:
        if self._pool is None:
            raise RuntimeError("PostgresBackend.setup() has not been called")
        return self._pool.acquire()

    @staticmethod
    async def _as_user(conn: asyncpg.Connection, user_id: str) -> None:
        """Scope this transaction to one user for the RLS policies."""
        await conn.execute("SELECT set_config('app.user_id', $1, true)", user_id)

    # ------------------------------------------------------------ sessions
    async def create_session(self, user_id: str, title: str = DEFAULT_SESSION_TITLE) -> Session:
        async with self._acquire() as conn, conn.transaction():
            await self._as_user(conn, user_id)
            row = await conn.fetchrow(
                "INSERT INTO chat_sessions (id, user_id, title) VALUES ($1, $2, $3) RETURNING *",
                uuid.uuid4(), user_id, title,
            )
        return _session(row)

    async def get_session(self, user_id: str, session_id: str) -> Session | None:
        sid = _uuid(session_id)
        if sid is None:
            return None
        async with self._acquire() as conn, conn.transaction():
            await self._as_user(conn, user_id)
            row = await conn.fetchrow(
                "SELECT * FROM chat_sessions WHERE id = $1 AND user_id = $2", sid, user_id
            )
        return _session(row) if row else None

    async def list_sessions(self, user_id: str, limit: int = 50) -> list[Session]:
        async with self._acquire() as conn, conn.transaction():
            await self._as_user(conn, user_id)
            rows = await conn.fetch(
                "SELECT * FROM chat_sessions WHERE user_id = $1 ORDER BY updated_at DESC LIMIT $2",
                user_id, limit,
            )
        return [_session(row) for row in rows]

    async def rename_session(self, user_id: str, session_id: str, title: str) -> bool:
        sid = _uuid(session_id)
        if sid is None:
            return False
        async with self._acquire() as conn, conn.transaction():
            await self._as_user(conn, user_id)
            status = await conn.execute(
                "UPDATE chat_sessions SET title = $3, updated_at = now() "
                "WHERE id = $1 AND user_id = $2",
                sid, user_id, title,
            )
        return bool(status.endswith(" 1"))

    async def delete_session(self, user_id: str, session_id: str) -> bool:
        sid = _uuid(session_id)
        if sid is None:
            return False
        async with self._acquire() as conn, conn.transaction():
            await self._as_user(conn, user_id)
            status = await conn.execute(
                "DELETE FROM chat_sessions WHERE id = $1 AND user_id = $2", sid, user_id
            )
        return bool(status.endswith(" 1"))

    # ------------------------------------------------------------ short-term memory
    async def append_messages(
        self, user_id: str, session_id: str, messages: list[ChatMessage]
    ) -> None:
        sid = _uuid(session_id)
        if sid is None:
            raise KeyError("unknown session")
        async with self._acquire() as conn, conn.transaction():
            await self._as_user(conn, user_id)
            # Locks the session row: concurrent turns in one session append in order.
            found = await conn.fetchval(
                "SELECT 1 FROM chat_sessions WHERE id = $1 AND user_id = $2 FOR UPDATE",
                sid, user_id,
            )
            if not found:
                raise KeyError("unknown session")
            if messages:
                await conn.executemany(
                    "INSERT INTO chat_messages (session_id, user_id, role, body) "
                    "VALUES ($1, $2, $3, $4)",
                    [(sid, user_id, m.role, message_to_dict(m)) for m in messages],
                )
            await conn.execute("UPDATE chat_sessions SET updated_at = now() WHERE id = $1", sid)

    async def truncate_from_turn(self, user_id: str, session_id: str, turn: int) -> int:
        sid = _uuid(session_id)
        if sid is None:
            raise KeyError("unknown session")
        async with self._acquire() as conn, conn.transaction():
            await self._as_user(conn, user_id)
            # Same row lock as append_messages, so a cut never interleaves with a turn.
            found = await conn.fetchval(
                "SELECT 1 FROM chat_sessions WHERE id = $1 AND user_id = $2 FOR UPDATE",
                sid, user_id,
            )
            if not found:
                raise KeyError("unknown session")
            if turn < 0:
                return 0
            first = await conn.fetchval(
                "SELECT id FROM chat_messages WHERE session_id = $1 AND user_id = $2 "
                "AND role = 'user' ORDER BY id OFFSET $3 LIMIT 1",
                sid, user_id, turn,
            )
            if first is None:
                return 0
            status = await conn.execute(
                "DELETE FROM chat_messages WHERE session_id = $1 AND user_id = $2 AND id >= $3",
                sid, user_id, first,
            )
            await conn.execute(
                "DELETE FROM chat_summaries WHERE session_id = $1 AND user_id = $2 "
                "AND through_id >= $3",
                sid, user_id, first,
            )
            await conn.execute("UPDATE chat_sessions SET updated_at = now() WHERE id = $1", sid)
        return int(status.split()[-1])

    async def recent_messages(
        self, user_id: str, session_id: str, limit: int
    ) -> list[StoredMessage]:
        sid = _uuid(session_id)
        if sid is None:
            raise KeyError("unknown session")
        async with self._acquire() as conn, conn.transaction():
            await self._as_user(conn, user_id)
            if not await conn.fetchval(
                "SELECT 1 FROM chat_sessions WHERE id = $1 AND user_id = $2", sid, user_id
            ):
                raise KeyError("unknown session")
            rows = await conn.fetch(
                "SELECT id, body, created_at FROM chat_messages "
                "WHERE session_id = $1 AND user_id = $2 ORDER BY id DESC LIMIT $3",
                sid, user_id, limit,
            )
        return [
            StoredMessage(row["id"], session_id, message_from_dict(row["body"]), row["created_at"])
            for row in reversed(rows)
        ]

    async def messages_after(
        self, user_id: str, session_id: str, after_id: int, limit: int
    ) -> list[StoredMessage]:
        sid = _uuid(session_id)
        if sid is None:
            raise KeyError("unknown session")
        async with self._acquire() as conn, conn.transaction():
            await self._as_user(conn, user_id)
            if not await conn.fetchval(
                "SELECT 1 FROM chat_sessions WHERE id = $1 AND user_id = $2", sid, user_id
            ):
                raise KeyError("unknown session")
            rows = await conn.fetch(
                "SELECT id, body, created_at FROM chat_messages "
                "WHERE session_id = $1 AND user_id = $2 AND id > $3 ORDER BY id DESC LIMIT $4",
                sid, user_id, after_id, limit,
            )
        return [
            StoredMessage(row["id"], session_id, message_from_dict(row["body"]), row["created_at"])
            for row in reversed(rows)
        ]

    # ------------------------------------------------------------ summary
    async def get_summary(self, user_id: str, session_id: str) -> Summary | None:
        sid = _uuid(session_id)
        if sid is None:
            return None
        async with self._acquire() as conn, conn.transaction():
            await self._as_user(conn, user_id)
            row = await conn.fetchrow(
                "SELECT summary, through_id, updated_at FROM chat_summaries "
                "WHERE session_id = $1 AND user_id = $2",
                sid, user_id,
            )
        return Summary(row["summary"], row["through_id"], row["updated_at"]) if row else None

    async def save_summary(
        self, user_id: str, session_id: str, text: str, through_id: int
    ) -> bool:
        sid = _uuid(session_id)
        if sid is None:
            return False
        async with self._acquire() as conn, conn.transaction():
            await self._as_user(conn, user_id)
            # Same row lock as append and truncate: an edit can't slip in between
            # the check below and the write.
            if not await conn.fetchval(
                "SELECT 1 FROM chat_sessions WHERE id = $1 AND user_id = $2 FOR UPDATE",
                sid, user_id,
            ):
                return False
            if not await conn.fetchval(
                "SELECT 1 FROM chat_messages WHERE session_id = $1 AND user_id = $2 AND id = $3",
                sid, user_id, through_id,
            ):
                return False
            status = await conn.execute(
                "INSERT INTO chat_summaries (session_id, user_id, summary, through_id) "
                "VALUES ($1, $2, $3, $4) "
                "ON CONFLICT (session_id) DO UPDATE SET summary = EXCLUDED.summary, "
                "through_id = EXCLUDED.through_id, updated_at = now() "
                "WHERE chat_summaries.through_id < EXCLUDED.through_id",
                sid, user_id, text, through_id,
            )
        return bool(status.endswith(" 1"))
