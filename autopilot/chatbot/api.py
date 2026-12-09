"""HTTP API for the chatbot: sessions and streaming chat (SSE).

    POST   /v1/sessions                     create a session
    GET    /v1/sessions                     list your sessions
    GET    /v1/sessions/{id}/messages       the session's recent messages
    DELETE /v1/sessions/{id}                delete a session
    PATCH  /v1/sessions/{id}                rename a session
    POST   /v1/sessions/{id}/chat           send a message; streams Server-Sent Events
    GET    /v1/sessions/{id}/stream         reconnect to the reply in progress
    POST   /v1/sessions/{id}/stop           stop the reply in progress
    POST   /v1/sessions/{id}/approvals/{aid} approve or deny a tool call
    GET    /healthz                         liveness

Chat events: ``start`` (the user's message), ``thinking`` (reasoning step titles),
``text`` (answer deltas), ``tool_call``, ``tool_retry`` (a failed or timed-out
attempt is being retried), ``tool_result`` (``is_error`` when it failed), then
``done``, ``error`` or ``stopped``. A tool that changes data first sends ``approval_request`` (id,
tool_call_id, name, arguments) and waits for ``POST .../approvals/{id}``;
``approval_result`` (id, approved, decision) follows: decision is approve, deny,
always (approve this tool for the rest of the session), timeout or cancelled. Every event has an ``id``; after a dropped connection, call
``/stream?after=<last id>`` to receive the rest. A reply keeps running when its
client disconnects, and is saved when it finishes.

``chat`` takes an optional ``replace_from_turn``: the 0-based index of a user
message to delete, along with everything after it, before sending. Use it to
edit a message (send the new text) or regenerate a reply (send the same text).
"""

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from autopilot.chatbot.auth import Authenticator, make_authenticator
from autopilot.chatbot.bot import Chatbot
from autopilot.chatbot.runs import Run, RunRegistry
from autopilot.chatbot.settings import ChatbotSettings
from autopilot.llm.message import AssistantMessage, ToolMessage
from autopilot.llm.types import StreamEvent
from autopilot.memory.backend import DEFAULT_SESSION_TITLE, Session, StoredMessage
from autopilot.memory.serialization import message_text
from autopilot.middleware import tracing

logger = logging.getLogger(__name__)

TOOL_RESULT_PREVIEW = 2_000


# ---------------------------------------------------------------- schemas


class SessionCreate(BaseModel):
    title: str = Field(DEFAULT_SESSION_TITLE, min_length=1, max_length=200)


class SessionRename(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ApprovalDecision(BaseModel):
    # always: approve, and stop asking about this tool for the rest of the session.
    decision: Literal["approve", "deny", "always"]


class SessionOut(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str

    @classmethod
    def of(cls, s: Session) -> SessionOut:
        return cls(
            id=s.id, title=s.title,
            created_at=s.created_at.isoformat(), updated_at=s.updated_at.isoformat(),
        )


class MessageOut(BaseModel):
    id: int
    role: str
    content: str
    tool_calls: list[dict[str, str]] = Field(default_factory=list)
    tool_call_id: str | None = None
    created_at: str

    @classmethod
    def of(cls, stored: StoredMessage) -> MessageOut:
        m = stored.message
        return cls(
            id=stored.id,
            role=m.role,
            content=message_text(m),
            tool_calls=(
                [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in m.tool_calls]
                if isinstance(m, AssistantMessage)
                else []
            ),
            tool_call_id=m.tool_call_id if isinstance(m, ToolMessage) else None,
            created_at=stored.created_at.isoformat(),
        )


# ---------------------------------------------------------------- SSE


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def event_to_sse(event: StreamEvent) -> str | None:
    """Map an agent event to one SSE frame, or None to skip it."""
    if event.type == "text":
        return _sse("text", {"delta": event.content})
    if event.type == "reasoning_step":
        return _sse("thinking", {"title": event.content})
    if event.type == "tool_call_done":
        return _sse(
            "tool_call",
            {"id": event.tool_call_id, "name": event.tool_name, "arguments": event.arguments},
        )
    if event.type == "tool_retry":
        return _sse(
            "tool_retry",
            {"tool_call_id": event.tool_call_id, "name": event.tool_name, "reason": event.content,
             **(event.data or {})},
        )
    if event.type == "tool_result":
        message: ToolMessage = event.data
        content = message.content
        if len(content) > TOOL_RESULT_PREVIEW:
            content = content[:TOOL_RESULT_PREVIEW] + "…"
        return _sse(
            "tool_result",
            {"tool_call_id": message.tool_call_id, "content": content,
             "is_error": event.content == "error"},
        )
    if event.type == "agent_completed":
        result = event.data
        return _sse(
            "done",
            {"output": result.output, "status": result.status, "iterations": result.iterations},
        )
    return None


# ---------------------------------------------------------------- app


def create_app(
    settings: ChatbotSettings | None = None,
    *,
    chatbot: Chatbot | None = None,
    authenticator: Authenticator | None = None,
) -> FastAPI:
    cfg = settings or ChatbotSettings.from_env()
    authenticate = authenticator or make_authenticator(cfg)
    allow_writes = cfg.allow_write_tools
    # Used only by turns started without a per-turn callback (none over HTTP).
    bot = chatbot or Chatbot.from_settings(cfg, approval_callback=lambda *_: allow_writes)

    runs = RunRegistry()
    # Tools the user chose to "always allow" in a session (until restart).
    always_allowed: dict[str, set[str]] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with bot:
            try:
                yield
            finally:
                await runs.close()
                # Runs are closed, so no new events: send what Langfuse buffered.
                await asyncio.to_thread(tracing.flush)

    app = FastAPI(title="Autopilot Chatbot", version="1.0", lifespan=lifespan)
    app.state.chatbot = bot
    if cfg.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cfg.cors_origins,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
        )

    async def current_user(request: Request) -> str:
        return await authenticate(request)

    User = Annotated[str, Depends(current_user)]

    class ChatIn(BaseModel):
        message: str = Field(min_length=1, max_length=cfg.max_message_chars)
        replace_from_turn: int | None = Field(None, ge=0)

    def not_found() -> HTTPException:
        return HTTPException(status.HTTP_404_NOT_FOUND, "not found")

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        mcp = bot.mcp
        return {
            "status": "ok",
            "mcp": {
                name: {"connected": s.connected, "tools": len(s.tools), "deferred": s.deferred}
                for name, s in (mcp.status.items() if mcp else [])
            },
        }

    @app.post("/v1/sessions", status_code=status.HTTP_201_CREATED)
    async def create_session(user: User, body: SessionCreate | None = None) -> SessionOut:
        title = body.title if body else DEFAULT_SESSION_TITLE
        return SessionOut.of(await bot.backend.create_session(user, title))

    @app.get("/v1/sessions")
    async def list_sessions(user: User, limit: int = 50) -> list[SessionOut]:
        sessions = await bot.backend.list_sessions(user, max(1, min(limit, 200)))
        return [SessionOut.of(s) for s in sessions]

    @app.get("/v1/sessions/{session_id}/messages")
    async def session_messages(user: User, session_id: str, limit: int = 100) -> list[MessageOut]:
        try:
            stored = await bot.backend.recent_messages(user, session_id, max(1, min(limit, 500)))
        except KeyError:
            raise not_found() from None
        return [MessageOut.of(m) for m in stored]

    @app.patch("/v1/sessions/{session_id}")
    async def rename_session(user: User, session_id: str, body: SessionRename) -> SessionOut:
        title = " ".join(body.title.split())
        if not title or not await bot.backend.rename_session(user, session_id, title):
            raise not_found()
        session = await bot.backend.get_session(user, session_id)
        if session is None:
            raise not_found()
        return SessionOut.of(session)

    @app.delete("/v1/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_session(user: User, session_id: str) -> None:
        runs.stop(user, session_id)
        if not await bot.backend.delete_session(user, session_id):
            raise not_found()
        always_allowed.pop(session_id, None)
        bot.forget_session(session_id)

    def sse_response(run: Run, after: int) -> StreamingResponse:
        # Leaving this response (client gone) stops only the reading, not the run.
        return StreamingResponse(
            run.follow(after),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/v1/sessions/{session_id}/chat")
    async def chat(user: User, session_id: str, body: ChatIn) -> StreamingResponse:
        # Check ownership before streaming, so a bad id is a plain 404.
        if await bot.backend.get_session(user, session_id) is None:
            raise not_found()
        if runs.busy(session_id):
            raise HTTPException(status.HTTP_409_CONFLICT, "a reply is already in progress")
        if body.replace_from_turn is not None:
            await bot.backend.truncate_from_turn(user, session_id, body.replace_from_turn)

        async def produce(run: Run) -> None:
            async def approve(name: str, args: dict[str, Any], call_id: str) -> bool:
                """Ask the user, through the event stream, whether a tool may run."""
                if allow_writes or name in always_allowed.get(session_id, ()):
                    return True
                approval_id = uuid.uuid4().hex
                pending: asyncio.Future[str] = asyncio.get_running_loop().create_future()
                run.approvals[approval_id] = pending
                run.push(_sse("approval_request", {
                    "id": approval_id,
                    "tool_call_id": call_id,
                    "name": name,
                    "arguments": json.dumps(args, ensure_ascii=False, default=str),
                }))
                decision = "timeout"
                try:
                    decision = await asyncio.wait_for(pending, cfg.approval_timeout)
                except TimeoutError:
                    pass
                except asyncio.CancelledError:
                    decision = "cancelled"  # the user stopped the reply
                    raise
                finally:
                    run.approvals.pop(approval_id, None)
                    if decision == "always":
                        always_allowed.setdefault(session_id, set()).add(name)
                    approved = decision in ("approve", "always")
                    run.push(_sse("approval_result", {
                        "id": approval_id, "approved": approved, "decision": decision,
                    }))
                return approved

            run.push(_sse("start", {"message": body.message}))
            try:
                async for event in bot.astream(
                    user, session_id, body.message, approval_callback=approve
                ):
                    frame = event_to_sse(event)
                    if frame:
                        run.push(frame)
            except asyncio.CancelledError:
                run.push(_sse("stopped", {}))
                raise
            except Exception:
                # Details go to the log, not to the client.
                logger.exception("chat turn failed (session %s)", session_id)
                run.push(_sse("error", {"message": "The assistant hit an error. Please try again."}))

        return sse_response(runs.start(user, session_id, produce), 0)

    @app.get("/v1/sessions/{session_id}/stream", response_model=None)
    async def resume(user: User, session_id: str, after: int = 0) -> StreamingResponse | Response:
        """Events of the reply in progress after event ``after``. 204 when there is
        none to resume: no reply running, or (with after=0) one already finished."""
        run = runs.get(user, session_id)
        if run is None or (run.done and after == 0):
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        return sse_response(run, after)

    @app.post("/v1/sessions/{session_id}/stop", status_code=status.HTTP_204_NO_CONTENT)
    async def stop(user: User, session_id: str) -> None:
        if not runs.stop(user, session_id):
            raise not_found()

    @app.post(
        "/v1/sessions/{session_id}/approvals/{approval_id}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    async def decide(user: User, session_id: str, approval_id: str, body: ApprovalDecision) -> None:
        """Answer an ``approval_request``. 404 if no such request is waiting: an
        unknown id, or one already answered, timed out or cancelled."""
        run = runs.get(user, session_id)
        pending = run.approvals.get(approval_id) if run is not None else None
        if pending is None:
            raise not_found()
        if pending.done():
            raise HTTPException(status.HTTP_409_CONFLICT, "already decided")
        pending.set_result(body.decision)

    return app


__all__ = ["create_app", "event_to_sse"]
