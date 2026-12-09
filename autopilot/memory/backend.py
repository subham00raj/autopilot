"""Storage interface for chatbot memory.

Short-term memory is the conversation itself: sessions and their messages.

Every method takes ``user_id`` and only ever touches that user's rows, so a
caller cannot read or change another user's data by guessing an id.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

from autopilot.llm.message import ChatMessage

DEFAULT_SESSION_TITLE = "New chat"


@dataclass(slots=True)
class Session:
    id: str
    user_id: str
    title: str
    created_at: datetime
    updated_at: datetime


@dataclass(slots=True)
class StoredMessage:
    id: int
    session_id: str
    message: ChatMessage
    created_at: datetime


@runtime_checkable
class MemoryBackend(Protocol):
    async def setup(self) -> None:
        """Create tables, indexes and connections. Safe to call more than once."""

    async def close(self) -> None: ...

    # ------------------------------------------------------------ sessions
    async def create_session(self, user_id: str, title: str = DEFAULT_SESSION_TITLE) -> Session: ...

    async def get_session(self, user_id: str, session_id: str) -> Session | None: ...

    async def list_sessions(self, user_id: str, limit: int = 50) -> list[Session]: ...

    async def rename_session(self, user_id: str, session_id: str, title: str) -> bool: ...

    async def delete_session(self, user_id: str, session_id: str) -> bool:
        """Delete a session and its messages."""

    # ------------------------------------------------------------ short-term memory
    async def append_messages(
        self, user_id: str, session_id: str, messages: list[ChatMessage]
    ) -> None: ...

    async def recent_messages(
        self, user_id: str, session_id: str, limit: int
    ) -> list[StoredMessage]:
        """The last ``limit`` messages of a session, oldest first."""

    async def truncate_from_turn(self, user_id: str, session_id: str, turn: int) -> int:
        """Delete the session's ``turn``-th user message (0-based) and every message
        after it, to edit or regenerate from there. Returns how many were deleted;
        raises KeyError if the session is not this user's."""

