import os
import sqlite3

DEFAULT_DB_PATH = os.path.join(os.path.dirname(__file__), "store.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS working_memory (
    session_id TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (session_id, key)
);

CREATE TABLE IF NOT EXISTS episodic_memory (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    query TEXT NOT NULL,
    answer TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at REAL NOT NULL,
    metadata TEXT
);
CREATE INDEX IF NOT EXISTS idx_episodic_session ON episodic_memory(session_id, created_at);

CREATE TABLE IF NOT EXISTS semantic_memory (
    id TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    embedding BLOB,
    tags TEXT,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS procedural_memory (
    id TEXT PRIMARY KEY,
    trigger TEXT NOT NULL UNIQUE,
    procedure TEXT NOT NULL,
    success_count INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL
);
"""


def get_connection(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    init_schema(conn)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
    conn.commit()
