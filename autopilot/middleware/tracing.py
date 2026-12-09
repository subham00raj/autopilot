"""Langfuse tracing.

One chat turn is one Langfuse trace:

    chat-turn (agent)            user, session, input = user text, output = answer
    ├── openai.astream (generation)   model, parameters, usage -> cost, time to first token
    ├── <tool name> (tool)            arguments, result
    └── openai.astream (generation)   ...

`trace_turn` opens the root observation and makes it current for the turn (a
ContextVar, so concurrent turns in one process stay apart). `TracingMiddleware`
and `trace_tool` attach their observations under it. Every observation carries
the user id, session id, tags and metadata: Langfuse's per-user and
per-session aggregates only count observations that have them.

Everything here is a no-op unless `config.tracing_enabled`.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from typing import Any

from langfuse import Langfuse, propagate_attributes

from autopilot import config
from autopilot.middleware.base import BaseMiddleware, MiddlewareContext

TURN_NAME = "chat-turn"

_langfuse: Langfuse | None = None


def _release() -> str | None:
    if release := os.getenv("LANGFUSE_RELEASE"):
        return release
    try:
        return package_version("autopilot")
    except PackageNotFoundError:
        return None


def _get_client() -> Langfuse:
    global _langfuse
    if _langfuse is None:
        # Environment comes from LANGFUSE_TRACING_ENVIRONMENT (read by the SDK).
        _langfuse = Langfuse(
            public_key=config.langfuse_public_key,
            secret_key=config.langfuse_secret_key,
            host=config.langfuse_host,
            release=_release(),
        )
    return _langfuse


def flush() -> None:
    """Send any buffered Langfuse events. No-op if tracing never started."""
    if _langfuse is not None:
        _langfuse.flush()


# ------------------------------------------------------------------ turns


@dataclass
class _Turn:
    root: Any  # LangfuseAgent
    # Arguments for `propagate_attributes`: trace-level fields that every
    # observation in the turn must carry.
    attributes: dict[str, Any]
    output: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)


_current_turn: ContextVar[_Turn | None] = ContextVar("langfuse_turn", default=None)


class TurnTrace:
    """Handle `trace_turn` yields: lets the caller record the turn's outcome."""

    def __init__(self, turn: _Turn | None) -> None:
        self._turn = turn

    def set_output(self, output: Any, **metadata: Any) -> None:
        if self._turn is not None:
            self._turn.output = output
            self._turn.metadata.update(metadata)


def _start_observation(name: str, as_type: str, **kwargs: Any) -> Any:
    """Start an observation under the current turn, if any, else as a new trace.

    `propagate_attributes` is entered and left synchronously here, never held
    across an `await`/`yield`: it attaches an OpenTelemetry context, and that
    must be detached in the same context it was attached in.
    """
    turn = _current_turn.get()
    if turn is None:
        return _get_client().start_observation(name=name, as_type=as_type, **kwargs)  # type: ignore[call-overload]
    with propagate_attributes(**turn.attributes):
        return turn.root.start_observation(name=name, as_type=as_type, **kwargs)


@asynccontextmanager
async def trace_turn(
    *,
    user_id: str,
    session_id: str,
    input: Any,
    metadata: dict[str, str] | None = None,
    tags: list[str] | None = None,
) -> AsyncIterator[TurnTrace]:
    """Trace one chat turn. LLM and tool observations made inside nest under it.

    Safe to use around an async generator body: the ContextVar is set and reset
    in the task that iterates the generator.
    """
    if not config.tracing_enabled:
        yield TurnTrace(None)
        return

    attributes: dict[str, Any] = {
        "user_id": user_id,
        "session_id": session_id,
        "trace_name": TURN_NAME,
        "tags": tags or [],
        # Propagated metadata values must be short strings (<= 200 chars).
        "metadata": {k: str(v)[:200] for k, v in (metadata or {}).items()},
    }
    if version := _release():
        attributes["version"] = version

    with propagate_attributes(**attributes):
        root = _get_client().start_observation(name=TURN_NAME, as_type="agent", input=input)
    turn = _Turn(root=root, attributes=attributes)
    token = _current_turn.set(turn)
    try:
        yield TurnTrace(turn)
    except BaseException as error:
        # CancelledError (user pressed stop) is a BaseException.
        cancelled = not isinstance(error, Exception)
        root.update(
            level="WARNING" if cancelled else "ERROR",
            status_message="cancelled" if cancelled else (str(error) or type(error).__name__),
        )
        raise
    finally:
        try:
            _current_turn.reset(token)
        except ValueError:
            # Generator finalised from another context (e.g. garbage-collected):
            # that context never saw the set, so there is nothing to undo.
            pass
        root.update(output=turn.output, metadata=turn.metadata or None)
        root.end()


@asynccontextmanager
async def trace_tool(name: str, arguments: Any) -> AsyncIterator[Any]:
    """Trace one tool execution. Yields the observation (or None when off);
    call `.update(output=...)` on it with the result."""
    if not config.tracing_enabled:
        yield None
        return
    observation = _start_observation(name=name, as_type="tool", input=arguments)
    try:
        yield observation
    except BaseException as error:
        observation.update(level="ERROR", status_message=str(error) or type(error).__name__)
        raise
    finally:
        observation.end()


# ------------------------------------------------------------- LLM calls


class TracingMiddleware(BaseMiddleware):
    """Records each model call as a Langfuse generation."""

    async def on_start(self, ctx: MiddlewareContext) -> None:
        if not config.tracing_enabled:
            return
        ctx.state["observation"] = _start_observation(
            name=f"{ctx.provider}.{ctx.method}",
            as_type="generation",
            input=ctx.messages,
            model=ctx.model,
            metadata={"provider": ctx.provider, "method": ctx.method},
        )

    async def on_end(self, ctx: MiddlewareContext) -> None:
        observation = ctx.state.get("observation")
        if observation is None:
            return
        # Langfuse derives cost from usage + model, and time to first token
        # from completion_start_time. Any of these may be missing (e.g. on error).
        details: dict[str, Any] = {}
        if ctx.usage is not None:
            details["usage_details"] = ctx.usage
        if ctx.response_model is not None:
            details["model"] = ctx.response_model
        if ctx.completion_start_time is not None:
            details["completion_start_time"] = ctx.completion_start_time
        if ctx.model_parameters:
            details["model_parameters"] = ctx.model_parameters
        if ctx.tool_names:
            details["metadata"] = {
                "provider": ctx.provider,
                "method": ctx.method,
                "tools": ctx.tool_names,
            }
        if details:
            observation.update(**details)
        if ctx.error is not None:
            observation.update(
                level="ERROR",
                status_message=str(ctx.error) or type(ctx.error).__name__,
            )
        else:
            observation.update(output=ctx.result)
        observation.end()
