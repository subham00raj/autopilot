from __future__ import annotations

import asyncio
import inspect
import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, Literal

from autopilot.agent.exception import (
    AgentBudgetError,
    AgentMaxIterationsError,
    AgentToolError,
)
from autopilot.agent.tool_search import (
    SEARCH_TOOL_NAME,
    describe_found,
    find_tools,
    search_tools_spec,
)
from autopilot.agent.types import AgentResult, AgentStep
from autopilot.llm.base import BaseChatModel
from autopilot.llm.message import (
    AssistantMessage,
    ChatMessage,
    SystemMessage,
    ToolMessage,
    UserMessage,
)
from autopilot.llm.tools import ToolLike, get_tool_spec
from autopilot.llm.types import StreamEvent
from autopilot.logger import get_logger
from autopilot.middleware.base import BaseMiddleware, MiddlewareContext
from autopilot.middleware.tracing import trace_tool
from autopilot.tools.builtin import register_builtins
from autopilot.tools.registry import ToolRegistry

logger = get_logger(__name__)

# Called before a tool that needs permission runs: (tool name, validated
# arguments, tool call id) -> approve? May be async (e.g. waits for a person).
LoadedTools = dict[str, None]
"""Deferred tool names found by search_tools, as an insertion-ordered set."""

ToolApprovalCallback = Callable[[str, dict[str, Any], str], bool | Awaitable[bool]]
ToolErrorPolicy = Literal["message", "raise"]


class ToolTimeoutError(TimeoutError):
    """A tool call got no response within ``tool_timeout``."""

MAX_TOOL_OUTPUT_CHARS = 20_000


def _to_text(output: Any) -> str:
    """Turn any tool output into model-readable text, capped in size."""
    if isinstance(output, str):
        text = output
    else:
        try:
            text = json.dumps(output, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            text = str(output)

    if len(text) > MAX_TOOL_OUTPUT_CHARS:
        extra = len(text) - MAX_TOOL_OUTPUT_CHARS
        text = f"{text[:MAX_TOOL_OUTPUT_CHARS]}\n[truncated {extra} characters]"
    return text


class Agent:
    def __init__(
        self,
        model: BaseChatModel,
        tools: list[ToolLike] | None = None,
        registry: ToolRegistry | None = None,
        system_prompt: str | None = None,
        max_iterations: int = 10,
        on_tool_error: ToolErrorPolicy = "message",
        approval_callback: ToolApprovalCallback | None = None,
        middlewares: list[BaseMiddleware] | None = None,
        concurrent_tool_calls: bool = False,
        raise_on_max_iterations: bool = True,
        max_tool_calls: int | None = None,
        max_wall_clock_seconds: float | None = None,
        tool_timeout: float | None = None,
        tool_retries: int = 2,  # retries after the first attempt (3 attempts total)
        tool_retry_backoff: float = 1.0,
        builtin_tools: bool = True,
    ) -> None:
        if max_iterations < 1 or (max_tool_calls is not None and max_tool_calls < 1):
            raise ValueError("max_iterations and max_tool_calls must be at least 1")
        if on_tool_error not in ("message", "raise"):
            raise ValueError("on_tool_error must be 'message' or 'raise'")
        if max_wall_clock_seconds is not None and max_wall_clock_seconds <= 0:
            raise ValueError("max_wall_clock_seconds must be positive")
        if tool_retries < 0:
            raise ValueError("tool_retries must be non-negative")

        self.model = model
        self.registry = registry if registry is not None else ToolRegistry()
        if builtin_tools:
            # calculator and (with TAVILY_API_KEY) web_search, unless the caller
            # already offers a tool with the same name.
            offered = {get_tool_spec(t)["name"] for t in tools or []}
            extra = [
                get_tool_spec(self.registry.get(name))
                for name in register_builtins(self.registry)
                if name not in offered
            ]
            tools = [*(tools or []), *extra]
        self.tools = tools

        # Deferred loading: tools flagged defer_loading are sent only after
        # search_tools finds them (see autopilot/agent/tool_search.py).
        specs = [get_tool_spec(t) for t in tools or []]
        names = {spec["name"] for spec in specs}
        self._deferred: dict[str, dict[str, Any]] = (
            {spec["name"]: spec for spec in specs if spec.get("defer_loading")}
            if SEARCH_TOOL_NAME not in names  # a user tool of that name wins
            else {}
        )
        self._search_spec = search_tools_spec(self._deferred) if self._deferred else None
        self.system_prompt = system_prompt
        self.max_iterations = max_iterations
        self.on_tool_error = on_tool_error
        self.approval_callback = approval_callback
        self.middlewares = middlewares or []
        self.concurrent_tool_calls = concurrent_tool_calls
        self.raise_on_max_iterations = raise_on_max_iterations
        self.max_tool_calls = max_tool_calls
        self.max_wall_clock_seconds = max_wall_clock_seconds
        self.tool_timeout = tool_timeout
        self.tool_retries = tool_retries
        self.tool_retry_backoff = tool_retry_backoff

    # ------------------------------------------------------------------ helpers

    def _build_messages(
        self, user_input: str, history: list[ChatMessage] | None
    ) -> list[ChatMessage]:
        messages = list(history) if history else []
        if self.system_prompt and not any(isinstance(m, SystemMessage) for m in messages):
            messages.insert(0, SystemMessage(content=self.system_prompt))
        messages.append(UserMessage(content=user_input))
        return messages

    @asynccontextmanager
    async def _span(self, method: str, messages: Any, params: dict[str, Any]):
        """Open one middleware span (run-level or step-level)."""
        ctx = MiddlewareContext(
            provider=self.model.provider,
            model=self.model.name,
            method=method,
            messages=messages,
            params=params,
        )
        async with AsyncExitStack() as stack:
            for middleware in self.middlewares:
                await stack.enter_async_context(middleware(ctx))
            yield ctx

    def _budget_error(
        self,
        started_at: float,
        tool_calls_made: int,
        messages: list[ChatMessage],
        steps: list[AgentStep],
        state: Any,
    ) -> AgentBudgetError | None:
        if (
            self.max_wall_clock_seconds is not None
            and time.monotonic() - started_at > self.max_wall_clock_seconds
        ):
            budget, limit = "max_wall_clock_seconds", self.max_wall_clock_seconds
        elif self.max_tool_calls is not None and tool_calls_made > self.max_tool_calls:
            budget, limit = "max_tool_calls", self.max_tool_calls
        else:
            return None
        return AgentBudgetError(
            f"run exceeded {budget}={limit}",
            budget=budget,
            messages=messages,
            steps=steps,
            state=state,
        )

    # -------------------------------------------------------------------- tools

    async def _approve(self, name: str, args: dict[str, Any], call_id: str) -> bool:
        if self.approval_callback is None:
            return True
        meta = getattr(self.registry.get(name), "_tool_meta", {})
        if meta.get("requires_permission") is False:
            return True
        decision = self.approval_callback(name, args, call_id)
        if inspect.isawaitable(decision):
            decision = await decision
        return bool(decision)

    def _retry_safe(self, name: str) -> bool:
        """Only read-only tools are retried: a tool that changes data may have
        done so before it failed or timed out, and a retry could do it twice."""
        meta = getattr(self.registry.get(name), "_tool_meta", {})
        return bool(meta.get("is_read_only"))

    async def _execute(
        self, call: Any, args: dict[str, Any], notify: Callable[[StreamEvent], None] | None = None
    ) -> Any:
        """Run one tool call. Each attempt gets ``tool_timeout`` seconds; a
        failed read-only tool is retried up to ``tool_retries`` times, and each
        retry is reported through ``notify`` as a "tool_retry" event."""
        name = call.name
        attempts = 1 + (self.tool_retries if self._retry_safe(name) else 0)
        for attempt in range(1, attempts + 1):
            try:
                return await asyncio.wait_for(
                    self.registry.aexecute_validated(name, args),
                    timeout=self.tool_timeout,
                )
            except Exception as error:
                if isinstance(error, TimeoutError):
                    error = ToolTimeoutError(
                        f"no response within {self.tool_timeout:g}s"
                        + (f" (tried {attempts} times)" if attempts > 1 and attempt == attempts else "")
                    )
                if attempt == attempts:
                    raise error from None
                delay = self.tool_retry_backoff * 2 ** (attempt - 1)
                reason = str(error) or type(error).__name__
                logger.warning(
                    "tool '%s' failed (attempt %d/%d), retrying in %.1fs: %s",
                    name, attempt, attempts, delay, reason,
                )
                if notify is not None:
                    notify(StreamEvent(
                        type="tool_retry",
                        tool_name=name,
                        tool_call_id=call.id,
                        content=reason,
                        data={"attempt": attempt, "attempts": attempts, "delay": delay},
                    ))
                await asyncio.sleep(delay)

    def _request_tools(self, loaded: LoadedTools) -> list[ToolLike] | None:
        """Tools to send this step: everything not deferred, search_tools while
        any remain hidden, then the deferred tools found so far.

        The order keeps OpenAI's prompt cache warm: the tool list is the start
        of the cached prefix (before the instructions), so newly found tools
        are appended in the order they were found rather than slotted in, and
        the list only ever grows at its end."""
        if not self._deferred:
            return self.tools
        by_name = {get_tool_spec(t)["name"]: t for t in self.tools or []}
        visible: list[ToolLike] = [t for name, t in by_name.items() if name not in self._deferred]
        if self._search_spec is not None and not self._deferred.keys() <= loaded.keys():
            visible.append(self._search_spec)
        visible.extend(by_name[name] for name in loaded if name in self._deferred and name in by_name)
        return visible

    def _search(self, call: Any, loaded: LoadedTools) -> str:
        try:
            raw = json.loads(call.arguments or "{}")
            query = str(raw["query"])
            max_results = int(raw.get("max_results") or 8)
        except (ValueError, KeyError, TypeError) as error:
            return f"Invalid call to '{SEARCH_TOOL_NAME}': {error}"
        found = find_tools(self._deferred, query, max_results)
        loaded.update(dict.fromkeys(found))
        logger.info("search_tools(%r) loaded %d tool(s)", query, len(found))
        return describe_found(self._deferred, found)

    async def _call_tool(
        self,
        call: Any,
        loaded: LoadedTools | None = None,
        notify: Callable[[StreamEvent], None] | None = None,
    ) -> tuple[ToolMessage, Exception | None]:
        """Run one tool call. Always returns a ToolMessage (so the transcript
        stays valid) plus the exception if execution itself failed."""
        loaded = loaded if loaded is not None else {}

        def reply(text: str) -> ToolMessage:
            return ToolMessage(content=text, tool_call_id=call.id)

        if self._deferred and call.name == SEARCH_TOOL_NAME:
            return reply(self._search(call, loaded)), None

        # Bad tool name / arguments are the model's mistake: always tell it, never abort.
        try:
            args = self.registry.validate_arguments(call.name, call.arguments)
        except Exception as error:
            return reply(f"Invalid call to '{call.name}': {error}"), None
        if call.name in self._deferred:
            loaded.setdefault(call.name, None)  # called by name (e.g. seen earlier): keep it available

        try:
            if not await self._approve(call.name, args, call.id):
                logger.warning("tool call '%s' rejected by reviewer", call.name)
                return reply(f"Tool call '{call.name}' was rejected by the reviewer."), None
            async with trace_tool(call.name, args) as observation:
                text = _to_text(await self._execute(call, args, notify))
                if observation is not None:
                    observation.update(output=text)
            return reply(text), None
        except Exception as error:
            logger.exception("tool call '%s' failed", call.name)
            # str() is empty for e.g. TimeoutError, so fall back to the type name.
            reason = str(error) or type(error).__name__
            return reply(f"Error executing tool '{call.name}': {reason}"), error

    async def _run_tools(
        self,
        calls: list[Any],
        loaded: LoadedTools | None = None,
        notify: Callable[[StreamEvent], None] | None = None,
    ) -> list[tuple[ToolMessage, Exception | None]]:
        loaded = loaded if loaded is not None else {}
        if self.concurrent_tool_calls and len(calls) > 1:
            return list(await asyncio.gather(*(self._call_tool(c, loaded, notify) for c in calls)))
        return [await self._call_tool(c, loaded, notify) for c in calls]

    async def _run_tools_streaming(
        self, calls: list[Any], loaded: LoadedTools
    ) -> AsyncIterator[StreamEvent | list[tuple[ToolMessage, Exception | None]]]:
        """Run the tool calls, yielding progress events (retries) while they run,
        then the outcomes list as the last item."""
        events: asyncio.Queue[StreamEvent] = asyncio.Queue()
        task = asyncio.ensure_future(self._run_tools(calls, loaded, events.put_nowait))
        try:
            while not task.done():
                getter = asyncio.ensure_future(events.get())
                await asyncio.wait({task, getter}, return_when=asyncio.FIRST_COMPLETED)
                if getter.done():
                    yield getter.result()
                else:
                    getter.cancel()
            while not events.empty():
                yield events.get_nowait()
            yield task.result()
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    # --------------------------------------------------------------- public API

    async def astream(
        self,
        user_input: str,
        history: list[ChatMessage] | None = None,
        state: Any = None,
        task_id: str | None = None,
        loaded_tools: LoadedTools | None = None,
        model_kwargs: dict[str, Any] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Run the agent, yielding every model StreamEvent, a "tool_result"
        event per executed tool call, and finally "agent_completed" (data is
        the AgentResult) or "agent_error" (data is the exception, re-raised
        afterwards).

        ``loaded_tools`` holds the deferred tools found by search_tools; pass the
        same dict on every turn of a conversation to keep them (and the prompt
        cache) across turns. It is updated in place. ``model_kwargs`` are extra
        request parameters for every model call of this run (e.g. OpenAI's
        ``prompt_cache_key``)."""
        task_id = task_id or uuid.uuid4().hex
        messages = self._build_messages(user_input, history)
        steps: list[AgentStep] = []
        started_at = time.monotonic()
        tool_calls_made = 0
        # Deferred tools found by search_tools, in the order found.
        loaded: LoadedTools = loaded_tools if loaded_tools is not None else {}

        try:
            async with self._span("astream", messages, {"task_id": task_id, "state": state}) as run_ctx:
                result: AgentResult | None = None

                for iteration in range(1, self.max_iterations + 1):
                    if error := self._budget_error(started_at, tool_calls_made, messages, steps, state):
                        raise error

                    async with self._span(
                        "step", messages, {"task_id": task_id, "iteration": iteration}
                    ) as step_ctx:
                        reply: AssistantMessage | None = None
                        request_tools = self._request_tools(loaded)
                        async for event in self.model.astream(
                            messages, tools=request_tools, **(model_kwargs or {})
                        ):
                            yield event
                            if event.type == "completed":
                                reply = event.data

                        if not isinstance(reply, AssistantMessage):
                            raise TypeError(
                                "BaseChatModel.astream() must yield a 'completed' "
                                "event whose data is an AssistantMessage"
                            )
                        step_ctx.result = reply

                        if not reply.tool_calls:
                            messages.append(reply)
                            result = AgentResult(
                                output=reply.content,
                                messages=messages,
                                steps=steps,
                                iterations=iteration,
                                state=state,
                                task_id=task_id,
                                status="completed",
                            )
                            break

                        # Check the budget BEFORE running the batch, and before the
                        # assistant message enters `messages`, so an abort never
                        # leaves a tool-call turn without its tool results.
                        tool_calls_made += len(reply.tool_calls)
                        if error := self._budget_error(started_at, tool_calls_made, messages, steps, state):
                            raise error

                        messages.append(reply)
                        outcomes: list[tuple[ToolMessage, Exception | None]] = []
                        async for item in self._run_tools_streaming(reply.tool_calls, loaded):
                            if isinstance(item, StreamEvent):
                                yield item
                            else:
                                outcomes = item
                        tool_messages = [message for message, _ in outcomes]
                        messages.extend(tool_messages)
                        step_ctx.result = tool_messages

                        steps.append(
                            AgentStep(
                                iteration=iteration,
                                assistant_message=reply,
                                tool_messages=tool_messages,
                                task_id=task_id,
                            )
                        )

                        for tool_message, tool_error in outcomes:
                            yield StreamEvent(
                                type="tool_result",
                                data=tool_message,
                                content="error" if tool_error is not None else None,
                            )

                        if self.on_tool_error == "raise":
                            for call, (_, tool_error) in zip(reply.tool_calls, outcomes):
                                if tool_error is not None:
                                    raise AgentToolError(
                                        f"tool '{call.name}' failed: {tool_error}",
                                        tool_name=call.name,
                                        cause=tool_error,
                                        messages=messages,
                                        steps=steps,
                                        state=state,
                                    )
                else:
                    # for-loop finished without `break`: no final answer in time.
                    if self.raise_on_max_iterations:
                        raise AgentMaxIterationsError(
                            "agent did not produce a final answer within "
                            f"max_iterations={self.max_iterations}",
                            messages=messages,
                            steps=steps,
                            state=state,
                        )
                    result = AgentResult(
                        output=None,
                        messages=messages,
                        steps=steps,
                        iterations=self.max_iterations,
                        state=state,
                        task_id=task_id,
                        status="max_iterations",
                    )

                run_ctx.result = result
                yield StreamEvent(type="agent_completed", data=result)

        except Exception as error:
            yield StreamEvent(type="agent_error", data=error)
            raise

    async def arun(
        self,
        user_input: str,
        history: list[ChatMessage] | None = None,
        state: Any = None,
        task_id: str | None = None,
    ) -> AgentResult:
        async for event in self.astream(user_input, history, state, task_id):
            if event.type == "agent_completed":
                return event.data
        raise RuntimeError("agent stream ended without producing a result")

    def run(
        self,
        user_input: str,
        history: list[ChatMessage] | None = None,
        state: Any = None,
        task_id: str | None = None,
    ) -> AgentResult:
        """Synchronous wrapper around `arun`."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.arun(user_input, history, state, task_id))
        raise RuntimeError(
            "Agent.run() cannot be called from inside a running event loop; "
            "use 'await agent.arun(...)' instead."
        )

if __name__ == "__main__":
    from autopilot.llm.openai.chat import ChatOpenAI
    from autopilot.tools import tool

    @tool
    def add(a: float, b: float) -> float:
        """Add two numbers."""
        return a + b

    async def stream_run(agent: Agent, prompt: str, history=None):
        """Print tool calls and the streamed answer as plain text."""
        async for event in agent.astream(prompt, history=history):
            if event.type == "tool_call_done":
                print(f"\n[tool] {event.tool_name}({event.arguments})", flush=True)
            elif event.type == "text":
                print(event.content, end="", flush=True)
        print()

    async def main() -> None:
        registry = ToolRegistry()
        registry.register(add)

        agent = Agent(
            model=ChatOpenAI(
                model="gpt-5",
                reasoning={"effort": "medium", "summary": "auto"},
            ),
            tools=registry.as_list(),
            registry=registry,
            system_prompt="You are a helpful assistant. Use tools when useful.",
            max_iterations=5,
            tool_timeout=10,
        )

        await stream_run(agent, "Use the add tool for every addition. Compute 17.5 + 24.25, 100 + 250.5, and 3.14 + 2.86. " \
                                "Then add those three results together and tell me the total.")
    asyncio.run(main())