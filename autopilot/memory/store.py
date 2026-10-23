"""Local SQLite persistence with explicit branch heads and ordered event replay."""

import sqlite3
from pathlib import Path
from uuid import uuid4

from autopilot.core.events import EventEnvelope
from autopilot.core.messages import Message


class ConversationStore:
    def __init__(self, path: Path) -> None:
        self.path = path.resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, head_id TEXT,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
            );
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
                parent_id TEXT REFERENCES messages(id), body TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
                run_id TEXT NOT NULL, sequence INTEGER NOT NULL, body TEXT NOT NULL,
                UNIQUE(run_id, sequence)
            );
            CREATE INDEX IF NOT EXISTS events_session ON events(session_id, run_id, sequence);
        """)

    def create(self, title: str = "New chat") -> str:
        session_id = uuid4().hex
        with self.db:
            self.db.execute("INSERT INTO sessions(id,title) VALUES (?,?)", (session_id, title))
        return session_id

    def sessions(self) -> list[tuple[str, str]]:
        return self.db.execute(
            "SELECT id,title FROM sessions ORDER BY created_at DESC, rowid DESC"
        ).fetchall()

    def head(self, session_id: str) -> str | None:
        row = self.db.execute("SELECT head_id FROM sessions WHERE id=?", (session_id,)).fetchone()
        if row is None:
            raise KeyError("Unknown session")
        return row[0]  # type: ignore[no-any-return]

    def append(self, session_id: str, message: Message) -> None:
        self.head(session_id)
        if message.parent_id:
            parent = self.db.execute(
                "SELECT session_id FROM messages WHERE id=?", (message.parent_id,)
            ).fetchone()
            if parent is None or parent[0] != session_id:
                raise ValueError("Parent must belong to this conversation")
        with self.db:
            self.db.execute(
                "INSERT INTO messages VALUES (?,?,?,?)",
                (
                    message.id,
                    session_id,
                    message.parent_id,
                    message.model_dump_json(),
                ),
            )
            self.db.execute("UPDATE sessions SET head_id=? WHERE id=?", (message.id, session_id))

    def history(self, session_id: str, head_id: str | None = None) -> list[Message]:
        current = head_id or self.head(session_id)
        messages: list[Message] = []
        while current:
            row = self.db.execute(
                "SELECT body FROM messages WHERE id=? AND session_id=?", (current, session_id)
            ).fetchone()
            if row is None:
                raise ValueError("Invalid branch head")
            message = Message.model_validate_json(row[0])
            messages.append(message)
            current = message.parent_id
        return list(reversed(messages))

    def record(self, event: EventEnvelope) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO events VALUES (?,?,?,?,?)",
                (
                    event.event_id,
                    event.session_id,
                    event.run_id,
                    event.sequence,
                    event.model_dump_json(),
                ),
            )

    def events(self, session_id: str) -> list[EventEnvelope]:
        return [
            EventEnvelope.model_validate_json(row[0])
            for row in self.db.execute(
                "SELECT body FROM events WHERE session_id=? ORDER BY rowid",
                (session_id,),
            )
        ]

    def select_head(self, session_id: str, head_id: str | None) -> None:
        self.head(session_id)
        if head_id is not None:
            self.history(session_id, head_id)
        with self.db:
            self.db.execute("UPDATE sessions SET head_id=? WHERE id=?", (head_id, session_id))

    def rename(self, session_id: str, title: str) -> None:
        self.head(session_id)
        with self.db:
            self.db.execute("UPDATE sessions SET title=? WHERE id=?", (title, session_id))

    def branches(self, session_id: str) -> list[Message]:
        self.head(session_id)
        return [
            Message.model_validate_json(row[0])
            for row in self.db.execute(
                "SELECT m.body FROM messages m WHERE m.session_id=? AND NOT EXISTS "
                "(SELECT 1 FROM messages child WHERE child.parent_id=m.id) ORDER BY m.rowid",
                (session_id,),
            )
        ]

    def run_events(self, session_id: str, run_id: str, after: int = 0) -> list[EventEnvelope]:
        return [
            EventEnvelope.model_validate_json(row[0])
            for row in self.db.execute(
                "SELECT body FROM events WHERE session_id=? AND run_id=? AND sequence>? ORDER BY sequence",
                (session_id, run_id, after),
            )
        ]

    def close(self) -> None:
        self.db.close()
