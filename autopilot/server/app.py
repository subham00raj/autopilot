"""Same-origin local API. All renderers consume the core event contract."""

import asyncio
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response

from autopilot.core.chat import chat_turn
from autopilot.core.events import Error, EventEnvelope, RunFinished
from autopilot.core.messages import GenerationParams
from autopilot.memory.store import ConversationStore
from autopilot.providers import create_provider
from autopilot.providers.base import LLMProvider
from autopilot.settings import Config
from autopilot.tools.runtime import ApprovalRequest, ToolRuntime
from autopilot.tools.safety import PermissionPolicy


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewSession(Body):
    title: str = Field(default="New chat", min_length=1, max_length=160)


class RunRequest(Body):
    text: str = Field(default="", max_length=100000)
    provider: Literal["ollama", "openai", "anthropic"] | None = None
    model: str | None = Field(default=None, min_length=1, max_length=200)
    base_url: str | None = Field(default=None, max_length=2048)
    action: Literal["send", "regenerate", "edit"] = "send"
    message_id: str | None = None


class ApprovalResponse(Body):
    approved: bool


class HeadRequest(Body):
    head_id: str | None


@dataclass
class Run:
    id: str
    session_id: str
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    approvals: dict[str, tuple[ApprovalRequest, asyncio.Future[bool]]] = field(default_factory=dict)
    task: asyncio.Task[None] | None = None
    done: bool = False

    def notify(self) -> None:
        waiting = self.changed
        self.changed = asyncio.Event()
        waiting.set()


class Sessions:
    def __init__(self, config: Config, factory: Callable[[Config], LLMProvider]) -> None:
        self.config = config
        self.factory = factory
        self.store = ConversationStore(config.database)
        self.runs: dict[str, Run] = {}
        self.runtimes: dict[str, ToolRuntime] = {}

    def active(self, session_id: str) -> Run | None:
        return next(
            (r for r in self.runs.values() if r.session_id == session_id and not r.done), None
        )

    def exists(self, session_id: str) -> None:
        try:
            self.store.head(session_id)
        except KeyError:
            raise HTTPException(404, "Conversation not found") from None

    def runtime(self, session_id: str) -> ToolRuntime:
        if session_id not in self.runtimes:
            c = self.config
            self.runtimes[session_id] = ToolRuntime(
                c.workspace,
                policy=PermissionPolicy(mode=c.permission_mode, allow=c.allow, deny=c.deny),
                audit_path=c.audit_path,
                timeout=c.tool_timeout,
                output_limit=c.tool_output_limit,
                memory_mb=c.tool_memory_mb,
                env_allowlist=c.env_allowlist,
            )
        return self.runtimes[session_id]

    async def execute(self, run: Run, text: str, config: Config) -> None:

        async def approve(request: ApprovalRequest) -> bool:
            future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
            run.approvals[request.call_id] = (request, future)
            run.notify()
            try:
                return await future
            finally:
                run.approvals.pop(request.call_id, None)

        try:
            runtime = self.runtime(run.session_id)
            async for _ in chat_turn(
                self.store,
                run.session_id,
                self.factory(config),
                config.provider,
                GenerationParams(
                    model=config.model, max_tokens=config.max_tokens, temperature=config.temperature
                ),
                text,
                runtime=runtime,
                approve=approve,
                max_iterations=config.max_iterations,
                token_budget=config.token_budget,
                cost_budget_usd=config.cost_budget_usd,
                cost_rates=(config.input_cost_per_million, config.output_cost_per_million)
                if config.input_cost_per_million is not None
                and config.output_cost_per_million is not None
                else None,
                run_id=run.id,
            ):
                run.notify()
        except asyncio.CancelledError:
            raise
        except Exception:
            events = self.store.run_events(run.session_id, run.id)
            if not events or events[-1].payload.type != "run_finished":
                self.store.record(
                    EventEnvelope(
                        session_id=run.session_id,
                        run_id=run.id,
                        sequence=len(events) + 1,
                        payload=Error(
                            code="run_failed",
                            message="Unable to start response. Check the local provider and workspace configuration.",
                        ),
                    )
                )
                self.store.record(
                    EventEnvelope(
                        session_id=run.session_id,
                        run_id=run.id,
                        sequence=len(events) + 2,
                        payload=RunFinished(status="failed"),
                    )
                )
        finally:
            run.done = True
            run.notify()

    def start(self, session_id: str, body: RunRequest) -> Run:
        self.exists(session_id)
        if self.active(session_id):
            raise HTTPException(409, "A response is already running")
        config = self.config.model_copy(
            update={
                k: v
                for k, v in body.model_dump().items()
                if k in {"provider", "model", "base_url"} and v is not None
            }
        )
        if (
            body.provider is not None
            and body.provider != self.config.provider
            and body.base_url is None
        ):
            config = config.model_copy(update={"base_url": None, "api_key_env": None})
        if body.base_url and not body.base_url.startswith(("http://", "https://")):
            raise HTTPException(422, "Provider URL must use HTTP or HTTPS")
        text = body.text.strip()
        if body.action in {"edit", "regenerate"}:
            history = self.store.history(session_id)
            selected = next((m for m in history if m.id == body.message_id), None)
            if selected is None:
                raise HTTPException(404, "Message not found on this branch")
            if body.action == "regenerate":
                if selected.role != "assistant":
                    raise HTTPException(422, "Select an assistant response to regenerate")
                index = history.index(selected)
                user = next((m for m in reversed(history[:index]) if m.role == "user"), None)
                if user is None:
                    raise HTTPException(422, "No user message to regenerate")
                text = user.text
                head = user.parent_id
            else:
                if selected.role != "user":
                    raise HTTPException(422, "Only user messages can be edited")
                head = selected.parent_id
            if not text:
                raise HTTPException(422, "Message must not be empty")
            self.store.select_head(session_id, head)
        elif not text:
            raise HTTPException(422, "Message must not be empty")
        if not self.store.head(session_id):
            self.store.rename(session_id, text[:80])
        run = Run(id=uuid4().hex, session_id=session_id)
        self.runs[run.id] = run
        run.task = asyncio.create_task(self.execute(run, text, config))
        return run

    async def close(self) -> None:
        for run in self.runs.values():
            if run.task and not run.done:
                run.task.cancel()
        for run in self.runs.values():
            if run.task:
                with suppress(asyncio.CancelledError):
                    await run.task
        for runtime in self.runtimes.values():
            await runtime.close()
        self.store.close()


def create_app(
    config: Config | None = None,
    *,
    token: str | None = None,
    provider_factory: Callable[[Config], LLMProvider] = create_provider,
) -> FastAPI:
    config = config or Config()
    secret = token or secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.sessions = Sessions(config, provider_factory)
        yield
        await app.state.sessions.close()

    app = FastAPI(
        title="Autopilot", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    app.state.token = secret
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"])

    @app.middleware("http")
    async def security(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        return response

    async def auth(request: Request) -> None:
        if not secrets.compare_digest(request.headers.get("authorization", ""), f"Bearer {secret}"):
            raise HTTPException(401, "Local access token required")

    def manager(request: Request) -> Sessions:
        return request.app.state.sessions  # type: ignore[no-any-return]

    Manager = Annotated[Sessions, Depends(manager)]
    secure = [Depends(auth)]

    @app.get("/api/config", dependencies=secure)
    async def get_config(m: Manager) -> dict[str, object]:
        c = m.config
        return {
            "provider": c.provider,
            "model": c.model,
            "base_url": c.endpoint,
            "workspace": str(c.workspace.resolve()),
            "permissions": c.permission_mode,
            "native_tools": c.native_tools,
        }

    @app.get("/api/sessions", dependencies=secure)
    async def sessions(m: Manager) -> list[dict[str, object]]:
        return [
            {
                "id": sid,
                "title": title,
                "active_run": active.id if (active := m.active(sid)) else None,
            }
            for sid, title in m.store.sessions()
        ]

    @app.post("/api/sessions", dependencies=secure)
    async def new_session(body: NewSession, m: Manager) -> dict[str, str]:
        return {"id": m.store.create(body.title)}

    @app.get("/api/sessions/{sid}", dependencies=secure)
    async def get_session(sid: str, m: Manager) -> dict[str, object]:
        m.exists(sid)
        active = m.active(sid)
        events = m.store.events(sid)
        return {
            "id": sid,
            "head_id": m.store.head(sid),
            "messages": m.store.history(sid),
            "branches": m.store.branches(sid),
            "events": events,
            "active_run": active.id if active else None,
            "approvals": [r.model_dump() for r, _ in active.approvals.values()] if active else [],
        }

    @app.post("/api/sessions/{sid}/head", dependencies=secure)
    async def select_head(sid: str, body: HeadRequest, m: Manager) -> dict[str, bool]:
        m.exists(sid)
        if m.active(sid):
            raise HTTPException(409, "Stop the active response before switching branches")
        try:
            m.store.select_head(sid, body.head_id)
        except ValueError:
            raise HTTPException(404, "Branch not found") from None
        return {"ok": True}

    @app.post("/api/sessions/{sid}/runs", dependencies=secure)
    async def start_run(sid: str, body: RunRequest, m: Manager) -> dict[str, str]:
        run = m.start(sid, body)
        return {"run_id": run.id}

    def find_run(m: Sessions, rid: str) -> Run:
        run = m.runs.get(rid)
        if run is None:
            raise HTTPException(404, "Run not found")
        return run

    @app.post("/api/runs/{rid}/stop", dependencies=secure)
    async def stop_run(rid: str, m: Manager) -> dict[str, bool]:
        run = find_run(m, rid)
        if run.task and not run.done:
            run.task.cancel()
            with suppress(asyncio.CancelledError):
                await run.task
            if not run.done:
                m.store.record(
                    EventEnvelope(
                        session_id=run.session_id,
                        run_id=rid,
                        sequence=1,
                        payload=RunFinished(status="cancelled"),
                    )
                )
                run.done = True
                run.notify()
        return {"ok": True}

    @app.post("/api/runs/{rid}/approvals/{call_id}", dependencies=secure)
    async def approve_run(
        rid: str, call_id: str, body: ApprovalResponse, m: Manager
    ) -> dict[str, bool]:
        run = find_run(m, rid)
        approval = run.approvals.get(call_id)
        if approval is None or approval[1].done():
            raise HTTPException(409, "Approval is no longer pending")
        approval[1].set_result(body.approved)
        return {"ok": True}

    @app.get("/api/runs/{rid}/events", dependencies=secure)
    async def events(rid: str, request: Request, m: Manager, after: int = 0) -> StreamingResponse:
        run = find_run(m, rid)
        try:
            cursor = max(after, int(request.headers.get("last-event-id", "0")))
        except ValueError:
            raise HTTPException(422, "Invalid event cursor") from None

        async def stream() -> AsyncIterator[str]:
            nonlocal cursor
            while True:
                changed = run.changed
                for event in m.store.run_events(run.session_id, rid, cursor):
                    cursor = event.sequence
                    yield f"id: {cursor}\nevent: harness\ndata: {event.model_dump_json()}\n\n"
                if run.done:
                    return
                try:
                    await asyncio.wait_for(changed.wait(), 10)
                except TimeoutError:
                    yield ": keepalive\n\n"

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
        )

    frontend = Path(__file__).parents[1] / "ui" / "dist"
    if frontend.is_dir():
        app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

        @app.get("/")
        async def index() -> FileResponse:
            return FileResponse(frontend / "index.html")
    else:

        @app.get("/")
        async def missing_ui() -> JSONResponse:
            return JSONResponse(
                {"detail": "Build the frontend with npm run build in autopilot/ui."},
                status_code=503,
            )

    return app
