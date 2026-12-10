"""A multi-user chatbot on top of Agent: MCP tools, built-in tools, and
per-session conversation memory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from autopilot.agent.agent import Agent, LoadedTools, ToolApprovalCallback
from autopilot.chatbot.settings import ChatbotSettings
from autopilot.llm.base import BaseChatModel
from autopilot.llm.message import ChatMessage, UserMessage
from autopilot.llm.tools import ToolLike
from autopilot.llm.types import StreamEvent
from autopilot.mcp import MCPManager, MCPServerConfig, load_config
from autopilot.memory.backend import DEFAULT_SESSION_TITLE, MemoryBackend
from autopilot.memory.serialization import message_to_dict
from autopilot.middleware.summarize import SummarizationMiddleware, summary_note
from autopilot.middleware.tracing import trace_turn
from autopilot.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

DEFAULT_SYSTEM_PROMPT = """\
You are Autopilot, a helpful, accurate assistant.

- Use tools when they help: `calculator` for any arithmetic, `web_search` for \
current or uncertain facts (cite the URLs you use), and the connected MCP tools \
for the user's data in those services.
- If a tool call is refused, tell the user what you wanted to do instead of retrying.
- If a tool fails or times out, tell the user which tool and why, and what they can \
do next (try again later, narrow the request). Do not pretend it succeeded.
- Be concise. Use Markdown when it helps readability.
- Write in plain text: no bold or italics, not even for names, dates, numbers or \
labels. Use headings, lists or tables when structure helps.
"""

# How to draw OpenUI components in a reply. Generated from the client's component
# library (client/src/openui/library.ts) by `npm run openui:prompt`; don't edit by hand.
OPENUI_PROMPT = (Path(__file__).with_name("openui_prompt.md")).read_text(encoding="utf-8")

DEFAULT_SYSTEM_PROMPT = f"{DEFAULT_SYSTEM_PROMPT}\n\n{OPENUI_PROMPT}"

TITLE_CHARS = 60


def trim_history(messages: list[ChatMessage], max_chars: int) -> list[ChatMessage]:
    """Short-term memory window.

    Starts at a user message (so no tool result is separated from its call) and
    drops the oldest whole turns until the text fits in ``max_chars``.
    """
    turns: list[list[ChatMessage]] = []
    for message in messages:
        if isinstance(message, UserMessage):
            turns.append([message])
        elif turns:  # anything before the first user message is a cut-off turn
            turns[-1].append(message)

    def size(turn: list[ChatMessage]) -> int:
        return sum(len(str(message_to_dict(m))) for m in turn)

    total = sum(size(turn) for turn in turns)
    while len(turns) > 1 and total > max_chars:
        total -= size(turns.pop(0))
    return [message for turn in turns for message in turn]


class Chatbot:
    """Use as an async context manager: MCP servers connect on enter, and stay
    connected until exit. Enter and exit in the same task (FastAPI lifespan
    and ``asyncio.run`` both do).

        async with Chatbot(model, backend) as bot:
            session = await bot.backend.create_session("alice")
            async for event in bot.astream("alice", session.id, "hi"):
                ...
    """

    def __init__(
        self,
        model: BaseChatModel,
        backend: MemoryBackend,
        *,
        mcp_servers: list[MCPServerConfig] | None = None,
        system_prompt: str | None = None,
        history_messages: int = 40,
        history_chars: int = 60_000,
        approval_callback: ToolApprovalCallback | None = None,
        agent_options: dict[str, Any] | None = None,
        summarizer: SummarizationMiddleware | None = None,
    ) -> None:
        self.model = model
        self.backend = backend
        self.mcp_servers = mcp_servers or []
        self.system_prompt = system_prompt or DEFAULT_SYSTEM_PROMPT
        # Per chat: deferred tools found by search_tools (kept in memory).
        self._loaded_tools: dict[str, LoadedTools] = {}
        self.history_messages = history_messages
        self.history_chars = history_chars
        # Folds older turns of long chats into a running summary (None: older
        # turns beyond the history limits are simply not sent).
        self.summarizer = summarizer
        self.approval_callback = approval_callback
        # Tool calls from one model response run in parallel unless overridden.
        self.agent_options = {"concurrent_tool_calls": True, **(agent_options or {})}
        self.registry = ToolRegistry(isolated=True)
        self.mcp: MCPManager | None = None
        self._stack: AsyncExitStack | None = None

    @classmethod
    def from_settings(
        cls,
        settings: ChatbotSettings,
        *,
        approval_callback: ToolApprovalCallback | None = None,
    ) -> Chatbot:
        from autopilot.llm.openai.chat import ChatOpenAI
        from autopilot.memory.inmemory import InMemoryBackend

        reasoning: Any = (
            {"effort": settings.reasoning_effort, "summary": "auto"}
            if settings.reasoning_effort
            else None
        )

        from autopilot.middleware import TracingMiddleware

        model = ChatOpenAI(
            model=settings.model,  # type: ignore[arg-type]
            reasoning=reasoning,
            middlewares=[TracingMiddleware()],
        )

        backend: MemoryBackend
        if settings.database_url:
            from autopilot.memory.postgres import PostgresBackend

            backend = PostgresBackend(
                settings.database_url,
                min_pool_size=settings.db_pool_min,
                max_pool_size=settings.db_pool_max,
            )
        else:
            logger.warning("AUTOPILOT_DATABASE_URL is not set: memory is in-process only")
            backend = InMemoryBackend()

        summarizer = None
        if settings.summary:
            summary_model = model
            if settings.summary_model:
                summary_model = ChatOpenAI(
                    model=settings.summary_model,  # type: ignore[arg-type]
                    middlewares=[TracingMiddleware()],
                )
            summarizer = SummarizationMiddleware(
                summary_model,
                trigger_chars=settings.summary_trigger_chars,
                trigger_messages=settings.history_messages,
                keep_chars=settings.summary_keep_chars,
            )

        return cls(
            model,
            backend,
            mcp_servers=load_mcp_servers(settings.mcp_config_path),
            system_prompt=settings.system_prompt,
            history_messages=settings.history_messages,
            history_chars=settings.history_chars,
            approval_callback=approval_callback,
            agent_options={
                "max_iterations": settings.max_iterations,
                "tool_timeout": settings.tool_timeout,
                "tool_retries": settings.tool_retries,
                "raise_on_max_iterations": False,
            },
            summarizer=summarizer,
        )

    # ------------------------------------------------------------ lifecycle
    async def __aenter__(self) -> Chatbot:
        stack = AsyncExitStack()
        try:
            await self.backend.setup()
            stack.push_async_callback(self.backend.close)
            if self.summarizer is not None:
                stack.push_async_callback(self.summarizer.aclose)
            self.mcp = await stack.enter_async_context(MCPManager(self.mcp_servers, self.registry))
        except BaseException:
            await stack.aclose()
            raise
        self._stack = stack
        return self

    async def __aexit__(self, *exc: Any) -> None:
        if self._stack is not None:
            stack, self._stack = self._stack, None
            await stack.aclose()
        self.mcp = None

    # ------------------------------------------------------------ chat
    def _cache_kwargs(self, session_id: str) -> dict[str, Any]:
        """OpenAI routes requests with the same ``prompt_cache_key`` to the same
        cache, so every call of a chat can reuse its cached prefix. Other
        providers don't take the parameter."""
        if getattr(self.model, "provider", None) != "openai":
            return {}
        return {"prompt_cache_key": f"autopilot-{session_id}"}

    def forget_session(self, session_id: str) -> None:
        """Drop per-chat state for a deleted session."""
        self._loaded_tools.pop(session_id, None)

    def _instructions(self, summary: str | None = None) -> str:
        parts = [
            self.system_prompt,
            f"Today is {datetime.now(UTC):%A, %d %B %Y} (UTC).",
        ]
        mcp_notes = self.mcp.instructions() if self.mcp else ""
        if mcp_notes:
            parts.append(f"# Connected services (MCP)\n{mcp_notes}")
        # Last, so the rest of the prefix stays cached when the summary changes.
        if summary:
            parts.append(summary_note(summary))
        return "\n\n".join(parts)

    async def astream(
        self,
        user_id: str,
        session_id: str,
        text: str,
        *,
        approval_callback: ToolApprovalCallback | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Run one chat turn, yielding the agent's events. Messages are saved
        when the turn completes. Raises KeyError if the session is not this user's.

        ``approval_callback`` decides tool calls that need permission for this
        turn only (e.g. by asking the user); it defaults to the bot's own."""
        if self._stack is None:
            raise RuntimeError("use 'async with Chatbot(...)' before chatting")
        session = await self.backend.get_session(user_id, session_id)
        if session is None:
            raise KeyError("unknown session")

        # With a summary: the summary plus the messages after it. Without one:
        # the last messages. Either way trim_history is the hard size limit.
        summary: str | None = None
        if self.summarizer is not None:
            summary, stored = await self.summarizer.context(self.backend, user_id, session_id)
        else:
            stored = await self.backend.recent_messages(user_id, session_id, self.history_messages)
        history = trim_history([s.message for s in stored], self.history_chars)

        registry = ToolRegistry(list(self.registry), isolated=True)
        tools: list[ToolLike] = list(registry.as_list())
        agent = Agent(
            self.model,
            tools=tools,
            registry=registry,
            system_prompt=self._instructions(summary),
            approval_callback=approval_callback or self.approval_callback,
            **self.agent_options,
        )

        async with trace_turn(
            user_id=user_id,
            session_id=session_id,
            input=text,
            metadata={"model": self.model.name},
            tags=["chatbot"],
        ) as trace:
            # Tools found with search_tools stay loaded for the whole chat, so
            # the next turn sends the same tool list and hits the prompt cache.
            loaded = self._loaded_tools.setdefault(session_id, {})
            async for event in agent.astream(
                text,
                history=history,
                task_id=session_id,
                loaded_tools=loaded,
                model_kwargs=self._cache_kwargs(session_id),
            ):
                if event.type == "agent_completed":
                    result = event.data
                    trace.set_output(
                        result.output,
                        status=result.status,
                        iterations=result.iterations,
                        tool_calls=sum(len(s.tool_messages) for s in result.steps),
                        history_messages=len(history),
                    )
                    # result.messages = [system] + history + this turn's messages.
                    new_messages = result.messages[len(history) + 1 :]
                    await self.backend.append_messages(user_id, session_id, new_messages)
                    if session.title == DEFAULT_SESSION_TITLE and not stored and summary is None:
                        await self.backend.rename_session(user_id, session_id, make_title(text))
                    if self.summarizer is not None:
                        self.summarizer.schedule(self.backend, user_id, session_id)
                yield event

    async def ask(self, user_id: str, session_id: str, text: str) -> str | None:
        """Run one turn and return the final answer."""
        output = None
        async for event in self.astream(user_id, session_id, text):
            if event.type == "agent_completed":
                output = event.data.output
        return output


def make_title(text: str) -> str:
    title = " ".join(text.split())
    if len(title) > TITLE_CHARS:
        title = title[: TITLE_CHARS - 1].rstrip() + "…"
    return title or DEFAULT_SESSION_TITLE


def load_mcp_servers(path: Path | None) -> list[MCPServerConfig]:
    if path is None:
        return []
    if not path.exists():
        logger.warning("MCP config %s not found: starting without MCP servers", path)
        return []
    return load_config(path)


__all__ = ["Chatbot", "DEFAULT_SYSTEM_PROMPT", "load_mcp_servers", "make_title", "trim_history"]
