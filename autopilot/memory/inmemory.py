"""Process-local memory backend for tests and local runs. Nothing is persisted."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import replace
from datetime import UTC, datetime

from autopilot.llm.message import ChatMessage
from autopilot.memory.backend import DEFAULT_SESSION_TITLE, Session, StoredMessage, Summary


def _now() -> datetime:
    return datetime.now(UTC)


class InMemoryBackend:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}
        self._messages: dict[str, list[StoredMessage]] = {}
        self._summaries: dict[str, Summary] = {}
        self._next_message_id = 1
        self._lock = asyncio.Lock()

    async def setup(self) -> None:
        pass

    async def close(self) -> None:
        pass

    def _owned(self, user_id: str, session_id: str) -> Session | None:
        session = self._sessions.get(session_id)
        return session if session is not None and session.user_id == user_id else None

    # ------------------------------------------------------------ sessions
    async def create_session(self, user_id: str, title: str = DEFAULT_SESSION_TITLE) -> Session:
        now = _now()
        session = Session(str(uuid.uuid4()), user_id, title, now, now)
        self._sessions[session.id] = session
        self._messages[session.id] = []
        return replace(session)

    async def get_session(self, user_id: str, session_id: str) -> Session | None:
        session = self._owned(user_id, session_id)
        return replace(session) if session else None

    async def list_sessions(self, user_id: str, limit: int = 50) -> list[Session]:
        owned = [s for s in self._sessions.values() if s.user_id == user_id]
        owned.sort(key=lambda s: s.updated_at, reverse=True)
        return [replace(s) for s in owned[:limit]]

    async def rename_session(self, user_id: str, session_id: str, title: str) -> bool:
        session = self._owned(user_id, session_id)
        if session is None:
            return False
        session.title = title
        session.updated_at = _now()
        return True

    async def delete_session(self, user_id: str, session_id: str) -> bool:
        if self._owned(user_id, session_id) is None:
            return False
        del self._sessions[session_id]
        del self._messages[session_id]
        self._summaries.pop(session_id, None)
        return True

    # ------------------------------------------------------------ short-term memory
    async def append_messages(
        self, user_id: str, session_id: str, messages: list[ChatMessage]
    ) -> None:
        async with self._lock:
            session = self._owned(user_id, session_id)
            if session is None:
                raise KeyError("unknown session")
            now = _now()
            for message in messages:
                stored = StoredMessage(self._next_message_id, session_id, message, now)
                self._next_message_id += 1
                self._messages[session_id].append(stored)
            session.updated_at = now

    async def recent_messages(
        self, user_id: str, session_id: str, limit: int
    ) -> list[StoredMessage]:
        if self._owned(user_id, session_id) is None:
            raise KeyError("unknown session")
        return list(self._messages[session_id][-limit:]) if limit > 0 else []

    async def truncate_from_turn(self, user_id: str, session_id: str, turn: int) -> int:
        async with self._lock:
            session = self._owned(user_id, session_id)
            if session is None:
                raise KeyError("unknown session")
            messages = self._messages[session_id]
            user_positions = [i for i, m in enumerate(messages) if m.message.role == "user"]
            if turn < 0 or turn >= len(user_positions):
                return 0
            cut = user_positions[turn]
            deleted = len(messages) - cut
            summary = self._summaries.get(session_id)
            if summary is not None and summary.through_id >= messages[cut].id:
                del self._summaries[session_id]
            del messages[cut:]
            session.updated_at = _now()
            return deleted

    async def messages_after(
        self, user_id: str, session_id: str, after_id: int, limit: int
    ) -> list[StoredMessage]:
        if self._owned(user_id, session_id) is None:
            raise KeyError("unknown session")
        newer = [m for m in self._messages[session_id] if m.id > after_id]
        return newer[-limit:] if limit > 0 else []

    # ------------------------------------------------------------ summary
    async def get_summary(self, user_id: str, session_id: str) -> Summary | None:
        if self._owned(user_id, session_id) is None:
            return None
        summary = self._summaries.get(session_id)
        return replace(summary) if summary else None

    async def save_summary(
        self, user_id: str, session_id: str, text: str, through_id: int
    ) -> bool:
        async with self._lock:
            if self._owned(user_id, session_id) is None:
                return False
            if not any(m.id == through_id for m in self._messages[session_id]):
                return False
            current = self._summaries.get(session_id)
            if current is not None and current.through_id >= through_id:
                return False
            self._summaries[session_id] = Summary(text, through_id, _now())
            return True
