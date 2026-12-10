"""Chatbot settings, read from environment variables (and the workspace .env)."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, Field

import autopilot.config  # noqa: F401  (loads .env)


def _bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    value = os.getenv(name)
    return int(value) if value else default


def _float(name: str, default: float) -> float:
    value = os.getenv(name)
    return float(value) if value else default


def _list(name: str) -> list[str]:
    return [item.strip() for item in os.getenv(name, "").split(",") if item.strip()]


class ChatbotSettings(BaseModel):
    # Model
    model: str = "gpt-5.5"
    reasoning_effort: str | None = "low"
    system_prompt: str | None = None

    # Storage. No database_url -> in-process memory (lost on restart).
    database_url: str | None = None
    db_pool_min: int = 1
    db_pool_max: int = 10

    # Short-term memory
    history_messages: int = 40
    history_chars: int = 60_000
    # Running summary of long chats: once the messages after the summary pass
    # summary_trigger_chars (or history_messages), older turns are folded into
    # it, keeping about summary_keep_chars of the newest verbatim.
    summary: bool = True
    summary_trigger_chars: int = 40_000
    summary_keep_chars: int = 12_000
    summary_model: str | None = None  # defaults to the chat model

    # MCP. Empty path disables MCP; a missing file is skipped with a warning.
    mcp_config: str = "mcp.json"

    # Agent budget
    max_iterations: int = 12
    # Seconds each tool-call attempt may take; read-only tools get
    # tool_retries more attempts (tools that change data are never retried).
    tool_timeout: float = 30.0
    tool_retries: int = 1

    # Tools that change data (non read-only MCP tools) need approval: the UI
    # asks the user, and a request nobody answers within approval_timeout
    # seconds is denied. allow_write_tools skips asking and allows them all.
    allow_write_tools: bool = False
    approval_timeout: float = 300.0

    # HTTP API auth: JWT bearer tokens (sub claim = user id) ...
    jwt_secret: str | None = None
    jwt_algorithms: list[str] = Field(default_factory=lambda: ["HS256"])
    jwt_audience: str | None = None
    jwt_issuer: str | None = None
    # ... or, for local development only, a trusted X-User-Id header.
    dev_auth: bool = False

    cors_origins: list[str] = Field(default_factory=list)
    max_message_chars: int = 32_000

    @property
    def mcp_config_path(self) -> Path | None:
        return Path(self.mcp_config) if self.mcp_config else None

    @classmethod
    def from_env(cls) -> ChatbotSettings:
        d = cls()
        return cls(
            model=os.getenv("AUTOPILOT_MODEL", d.model),
            reasoning_effort=os.getenv("AUTOPILOT_REASONING_EFFORT", d.reasoning_effort) or None,
            system_prompt=os.getenv("AUTOPILOT_SYSTEM_PROMPT") or None,
            database_url=os.getenv("AUTOPILOT_DATABASE_URL") or None,
            db_pool_min=_int("AUTOPILOT_DB_POOL_MIN", d.db_pool_min),
            db_pool_max=_int("AUTOPILOT_DB_POOL_MAX", d.db_pool_max),
            history_messages=_int("AUTOPILOT_HISTORY_MESSAGES", d.history_messages),
            history_chars=_int("AUTOPILOT_HISTORY_CHARS", d.history_chars),
            summary=_bool("AUTOPILOT_SUMMARY", d.summary),
            summary_trigger_chars=_int("AUTOPILOT_SUMMARY_TRIGGER_CHARS", d.summary_trigger_chars),
            summary_keep_chars=_int("AUTOPILOT_SUMMARY_KEEP_CHARS", d.summary_keep_chars),
            summary_model=os.getenv("AUTOPILOT_SUMMARY_MODEL") or None,
            mcp_config=os.getenv("AUTOPILOT_MCP_CONFIG", d.mcp_config),
            max_iterations=_int("AUTOPILOT_MAX_ITERATIONS", d.max_iterations),
            tool_timeout=_float("AUTOPILOT_TOOL_TIMEOUT", d.tool_timeout),
            tool_retries=_int("AUTOPILOT_TOOL_RETRIES", d.tool_retries),
            allow_write_tools=_bool("AUTOPILOT_ALLOW_WRITE_TOOLS"),
            approval_timeout=_float("AUTOPILOT_APPROVAL_TIMEOUT", d.approval_timeout),
            jwt_secret=os.getenv("AUTOPILOT_JWT_SECRET") or None,
            jwt_algorithms=_list("AUTOPILOT_JWT_ALGORITHMS") or d.jwt_algorithms,
            jwt_audience=os.getenv("AUTOPILOT_JWT_AUDIENCE") or None,
            jwt_issuer=os.getenv("AUTOPILOT_JWT_ISSUER") or None,
            dev_auth=_bool("AUTOPILOT_DEV_AUTH"),
            cors_origins=_list("AUTOPILOT_CORS_ORIGINS"),
            max_message_chars=_int("AUTOPILOT_MAX_MESSAGE_CHARS", d.max_message_chars),
        )
