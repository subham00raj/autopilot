from __future__ import annotations

import asyncio
import inspect
import json
import time
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, Literal

from autopilot.logger import get_logger

from autopilot.llm.message import (
    AssistantMessage,
    ChatMessage,
    SystemMessage,
    ToolMessage,
    UserMessage
)
from autopilot.agent.types import AgentResult, AgentStep
from autopilot.llm.base import BaseChatModel
from autopilot.llm.tools import ToolLike
from autopilot.llm.types import StreamEvent
from autopilot.tools.registry import ToolRegistry
from autopilot.agent.exception import (
    AgentBudgetError,
    AgentError,
    AgentMaxIterationsError,
    AgentToolError,
)
from autopilot.memory.memory import MemoryProvider, NullMemory
from autopilot.middleware.base import BaseMiddleware, MiddlewareContext


logger = get_logger(__name__)

ToolApprovalCallback = Callable[[str, dict[str, Any]], bool | Awaitable[bool]]
ToolErrorPolicy = Literal["message", "raise"]

# (ToolMessage for the call, the exception if it failed, the tool's name)
_ToolCallOutcome = tuple[ToolMessage, Exception | None, str]


def _serialize_tool_output(output: Any) -> str:
    """Convert arbitrary Python tool output into stable model-readable text."""
    if isinstance(output, str):
        return output

    try:
        return json.dumps(output, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(output)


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
        memory: MemoryProvider | None = None,
        middlewares: list[BaseMiddleware] | None = None,
        concurrent_tool_calls: bool = False,
        raise_on_max_iterations: bool = True,
        max_tool_calls: int | None = None,
        max_wall_clock_seconds: float | None = None,
        tool_timeout: float | None = None,
        tool_retries: int = 3,
        tool_retry_backoff: float = 1.0,
    ) -> None:

        if max_iterations < 1:
            raise ValueError("max_iterations must be at least 1")
        if on_tool_error not in ("message", "raise"):
            raise ValueError("on_tool_error must be 'message' or 'raise'")
        if max_tool_calls is not None and max_tool_calls < 1:
            raise ValueError("max_tool_calls must be at least 1")
        if max_wall_clock_seconds is not None and max_wall_clock_seconds <= 0:
            raise ValueError("max_wall_clock_seconds must be positive")
        if tool_retries < 0:
            raise ValueError("tool_retries must be non-negative")

        self.model = model
        self.tools = tools
        self.registry = registry if registry is not None else ToolRegistry()
        self.system_prompt = system_prompt
        self.max_iterations = max_iterations
        self.on_tool_error = on_tool_error
        self.approval_callback = approval_callback
        self.memory: MemoryProvider = memory if memory is not None else NullMemory()
        self.middlewares = middlewares or []
        self.concurrent_tool_calls = concurrent_tool_calls
        self.raise_on_max_iterations = raise_on_max_iterations
        self.max_tool_calls = max_tool_calls
        self.max_wall_clock_seconds = max_wall_clock_seconds
        self.tool_timeout = tool_timeout
        self.tool_retries = tool_retries
        self.tool_retry_backoff = tool_retry_backoff

    def _build_messages(
        self,
        user_input: str,
        history: list[ChatMessage] | None,
    ) -> list[ChatMessage]:
        if not isinstance(user_input, str):
            raise TypeError("user_input must be a string")

        messages = list(history) if history else []
        if self.system_prompt and not any(isinstance(message, SystemMessage) for message in messages):
            messages.insert(0, SystemMessage(content=self.system_prompt))
        messages.append(UserMessage(content=user_input))
        return messages

    @asynccontextmanager
    async def _run_middlewares(
        self,
        method: str,
        messages: Any,
        params: dict[str, Any],
    ) -> AsyncGenerator[MiddlewareContext, None]:
        """Open one middleware span. Mirrors `BaseChatModel._run_amiddlewares`
        so the same middleware classes work at both layers."""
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


    async def _approve(self, name: str, args: dict[str, Any]) -> bool:
        if self.approval_callback is None:
            return True

        decision = self.approval_callback(name, args)
        if inspect.isawaitable(decision):
            decision = await decision
        return bool(decision)


    def _tool_error_message(self, name: str, call_id: str, error: Exception) -> ToolMessage:
        logger.exception("tool call '%s' failed", name)
        return ToolMessage(
            content=f"Error executing tool '{name}': {error}",
            tool_call_id=call_id,
        )


    async def _aexecute_with_resilience(self, name: str, args: dict[str, Any]) -> Any:
        """Run one validated tool call with this agent's timeout/retry
        policy. Retries are meant for transient failures (a flaky selector,
        a page still loading) — not for tool calls that are wrong on their
        merits, so every attempt after the first is a plain best-effort
        re-run of the same call, not a smarter one."""
        attempts = self.tool_retries
        last_error: Exception | None = None

        for attempt in range(attempts):
            try:
                if self.tool_timeout is not None:
                    return await asyncio.wait_for(
                        self.registry.aexecute_validated(name, args),
                        timeout=self.tool_timeout,
                    )
                return await self.registry.aexecute_validated(name, args)
            except Exception as error:
                last_error = error
                if attempt + 1 >= attempts:
                    raise
                delay = self.tool_retry_backoff * (2 ** attempt)
                logger.warning(
                    "tool call '%s' failed (attempt %d/%d), retrying in %.1fs: %s",
                    name, attempt + 1, attempts, delay, error,
                )
                await asyncio.sleep(delay)

        raise last_error  # unreachable; satisfies type checkers

    async def _execute_single_tool_call(self, tool_call: Any) -> _ToolCallOutcome:
        name = tool_call.name

        try:
            args = self.registry.validate_arguments(name, tool_call.arguments)
        except Exception as error:
            return self._tool_error_message(name, tool_call.id, error), error, name

        try:
            approved = await self._approve(name, args)
        except Exception as error:
            return self._tool_error_message(name, tool_call.id, error), error, name

        if not approved:
            logger.warning("tool call '%s' rejected by reviewer", name)
            return (
                ToolMessage(
                    content=f"Tool call '{name}' was rejected by the reviewer.",
                    tool_call_id=tool_call.id,
                ),
                None,
                name,
            )

        try:
            output = await self._aexecute_with_resilience(name, args)
        except Exception as error:
            return self._tool_error_message(name, tool_call.id, error), error, name

        return (
            ToolMessage(content=_serialize_tool_output(output), tool_call_id=tool_call.id),
            None,
            name,
        )

    async def _execute_tool_calls(
        self,
        assistant_message: AssistantMessage,
    ) -> tuple[list[ToolMessage], Exception | None, str | None]:
        """Run every tool call in `assistant_message`, always returning one
        `ToolMessage` per call — even the ones that failed — so `messages`
        stays a valid, resumable transcript regardless of `on_tool_error`.
        """
        tool_calls = assistant_message.tool_calls

        if self.concurrent_tool_calls and len(tool_calls) > 1:
            outcomes = await asyncio.gather(
                *(self._execute_single_tool_call(call) for call in tool_calls)
            )
        else:
            outcomes = [await self._execute_single_tool_call(call) for call in tool_calls]

        tool_messages = [message for message, _, _ in outcomes]
        for _, error, name in outcomes:
            if error is not None:
                return tool_messages, error, name

        return tool_messages, None, None

    async def _process_tool_turn(
        self,
        *,
        task_id: str,
        iteration: int,
        assistant_message: AssistantMessage,
        messages: list[ChatMessage],
        steps: list[AgentStep],
        state: Any,
    ) -> tuple[list[ToolMessage], AgentToolError | None]:
        """Execute one turn's tool calls, update `messages`/`steps`, notify
        memory, and return `(tool_messages, error)`. `error` is `None`
        unless a tool failed *and* `on_tool_error == "raise"` — callers
        decide whether/how to surface it (raise immediately for `arun`,
        yield a terminal event first for `astream`)."""
        tool_messages, tool_error, error_tool_name = await self._execute_tool_calls(
            assistant_message
        )
        messages.extend(tool_messages)
        step = AgentStep(
            iteration=iteration,
            assistant_message=assistant_message,
            tool_messages=tool_messages,
            task_id=task_id,
        )
        steps.append(step)
        await self._notify_step(task_id, step, state)

        if tool_error is not None and self.on_tool_error == "raise":
            return tool_messages, AgentToolError(
                f"tool '{error_tool_name}' failed: {tool_error}",
                tool_name=error_tool_name or "unknown",
                cause=tool_error,
                messages=messages,
                steps=steps,
                state=state,
            )

        return tool_messages, None

    async def _notify_run_start(
        self,
        task_id: str,
        user_input: str,
        messages: list[ChatMessage],
        state: Any,
    ) -> list[ChatMessage] | None:
        try:
            return await self.memory.on_run_start(
                task_id=task_id, user_input=user_input, messages=messages, state=state
            )
        except Exception:
            logger.exception("memory.on_run_start failed; continuing without it")
            return None

    async def _notify_before_call(
        self,
        task_id: str,
        iteration: int,
        messages: list[ChatMessage],
        steps: list[AgentStep],
        state: Any,
    ) -> list[ChatMessage] | None:
        try:
            return await self.memory.on_before_call(
                task_id=task_id, iteration=iteration, messages=messages, steps=steps, state=state
            )
        except Exception:
            logger.exception("memory.on_before_call failed; continuing without it")
            return None

    async def _notify_step(self, task_id: str, step: AgentStep, state: Any) -> None:
        try:
            await self.memory.on_step(task_id=task_id, step=step, state=state)
        except Exception:
            logger.exception("memory.on_step failed; continuing")

    async def _notify_run_end(self, task_id: str, result: AgentResult) -> None:
        try:
            await self.memory.on_run_end(task_id=task_id, result=result)
        except Exception:
            logger.exception("memory.on_run_end failed; continuing")

    async def _notify_run_error(self, task_id: str, error: AgentError) -> None:
        try:
            await self.memory.on_run_error(task_id=task_id, error=error)
        except Exception:
            logger.exception("memory.on_run_error failed; continuing")

    def _check_budget(
        self,
        *,
        started_at: float,
        tool_call_count: int,
        messages: list[ChatMessage],
        steps: list[AgentStep],
        state: Any,
    ) -> AgentBudgetError | None:
        """Checked once per iteration (wall clock) and once per executed
        tool call (call count). Returns the error to raise instead of
        raising directly, so callers can notify memory / yield a terminal
        event first, same pattern as tool errors."""
        if (
            self.max_wall_clock_seconds is not None
            and time.monotonic() - started_at > self.max_wall_clock_seconds
        ):
            return AgentBudgetError(
                f"run exceeded max_wall_clock_seconds={self.max_wall_clock_seconds}",
                budget="max_wall_clock_seconds",
                messages=messages,
                steps=steps,
                state=state,
            )

        if self.max_tool_calls is not None and tool_call_count > self.max_tool_calls:
            return AgentBudgetError(
                f"run exceeded max_tool_calls={self.max_tool_calls}",
                budget="max_tool_calls",
                messages=messages,
                steps=steps,
                state=state,
            )

        return None

    async def arun(
        self,
        user_input: str,
        history: list[ChatMessage] | None = None,
        state: Any = None,
        task_id: str | None = None,
    ) -> AgentResult:
        messages = self._build_messages(user_input, history)
        return await self._arun(user_input, messages, state, task_id)

    async def _arun(
        self,
        user_input: str,
        messages: list[ChatMessage],
        state: Any,
        task_id: str | None,
    ) -> AgentResult:
        task_id = task_id or uuid.uuid4().hex

        replacement = await self._notify_run_start(task_id, user_input, messages, state)
        if replacement is not None:
            messages = replacement

        steps: list[AgentStep] = []
        started_at = time.monotonic()
        tool_call_count = 0

        async with self._run_middlewares(
            method = "arun", 
            messages = messages, 
            params = {"task_id": task_id, "state": state}
        ) as run_ctx:
            for iteration in range(1, self.max_iterations + 1):
                budget_error = self._check_budget(
                    started_at=started_at,
                    tool_call_count=tool_call_count,
                    messages=messages,
                    steps=steps,
                    state=state,
                )
                if budget_error is not None:
                    await self._notify_run_error(task_id, budget_error)
                    raise budget_error

                replacement = await self._notify_before_call(
                    task_id, iteration, messages, steps, state
                )
                if replacement is not None:
                    messages = replacement

                async with self._run_middlewares(
                    "step", messages, {"task_id": task_id, "iteration": iteration}
                ) as step_ctx:
                    assistant_message = await self.model.ainvoke(messages, tools=self.tools)

                    if not isinstance(assistant_message, AssistantMessage):
                        raise TypeError(
                            "BaseChatModel.ainvoke() must return AssistantMessage "
                            "when output_format is not requested"
                        )

                    # Persist the exact assistant tool-call turn before its outputs.
                    messages.append(assistant_message)
                    step_ctx.result = assistant_message

                    if not assistant_message.tool_calls:
                        logger.info("agent finished after %d iteration(s)", iteration)
                        result = AgentResult(
                            output=assistant_message.content,
                            messages=messages,
                            steps=steps,
                            iterations=iteration,
                            state=state,
                            task_id=task_id,
                            status="completed",
                        )
                        run_ctx.result = result
                        await self._notify_run_end(task_id, result)
                        return result

                    tool_call_count += len(assistant_message.tool_calls)
                    tool_messages, tool_error = await self._process_tool_turn(
                        task_id=task_id,
                        iteration=iteration,
                        assistant_message=assistant_message,
                        messages=messages,
                        steps=steps,
                        state=state,
                    )
                    step_ctx.result = tool_messages

                    if tool_error is not None:
                        await self._notify_run_error(task_id, tool_error)
                        raise tool_error

            if self.raise_on_max_iterations:
                error = AgentMaxIterationsError(
                    (
                        "agent did not produce a final answer within "
                        f"max_iterations={self.max_iterations}"
                    ),
                    messages=messages,
                    steps=steps,
                    state=state,
                )
                await self._notify_run_error(task_id, error)
                raise error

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
            await self._notify_run_end(task_id, result)
            return result

    async def astream(
        self,
        user_input: str,
        history: list[ChatMessage] | None = None,
        state: Any = None,
        task_id: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Streaming counterpart of `arun`.

        Forwards every `StreamEvent` the model yields while streaming a
        turn (`"reasoning"`, `"text"`, `"tool_call_delta"`, ...), plus a
        `"tool_result"` event per executed tool call so a caller can render
        live progress across iterations. Control flow — max iterations,
        `on_tool_error` policy, memory hooks, middleware spans — is
        identical to `arun`; only the transport differs.

        The agent's own terminal event is `"agent_completed"` (`data` is the
        final `AgentResult`) or `"agent_error"` (`data` is the raised
        `AgentError`, still raised afterward) — a caller needs this to tell
        the *run* finished, since the model's own `"completed"` event only
        marks the end of one turn.
        """
        messages = self._build_messages(user_input, history)
        async for event in self._astream(user_input, messages, state, task_id):
            yield event

    async def _astream(
        self,
        user_input: str,
        messages: list[ChatMessage],
        state: Any,
        task_id: str | None,
    ) -> AsyncIterator[StreamEvent]:
        task_id = task_id or uuid.uuid4().hex

        replacement = await self._notify_run_start(task_id, user_input, messages, state)
        if replacement is not None:
            messages = replacement

        steps: list[AgentStep] = []
        started_at = time.monotonic()
        tool_call_count = 0

        async with self._run_middlewares(
            "astream", messages, {"task_id": task_id, "state": state}
        ) as run_ctx:
            for iteration in range(1, self.max_iterations + 1):
                budget_error = self._check_budget(
                    started_at=started_at,
                    tool_call_count=tool_call_count,
                    messages=messages,
                    steps=steps,
                    state=state,
                )
                if budget_error is not None:
                    await self._notify_run_error(task_id, budget_error)
                    yield StreamEvent(type="agent_error", data=budget_error)
                    raise budget_error

                replacement = await self._notify_before_call(
                    task_id, iteration, messages, steps, state
                )
                if replacement is not None:
                    messages = replacement

                async with self._run_middlewares(
                    "step", messages, {"task_id": task_id, "iteration": iteration}
                ) as step_ctx:
                    assistant_message: AssistantMessage | None = None

                    async for event in self.model.astream(messages, tools=self.tools):
                        yield event
                        if event.type == "completed":
                            assistant_message = event.data

                    if not isinstance(assistant_message, AssistantMessage):
                        raise TypeError(
                            "BaseChatModel.astream() must yield a 'completed' "
                            "event whose data is an AssistantMessage"
                        )

                    messages.append(assistant_message)
                    step_ctx.result = assistant_message

                    if not assistant_message.tool_calls:
                        logger.info("agent finished after %d iteration(s)", iteration)
                        result = AgentResult(
                            output=assistant_message.content,
                            messages=messages,
                            steps=steps,
                            iterations=iteration,
                            state=state,
                            task_id=task_id,
                            status="completed",
                        )
                        run_ctx.result = result
                        await self._notify_run_end(task_id, result)
                        yield StreamEvent(type="agent_completed", data=result)
                        return

                    tool_call_count += len(assistant_message.tool_calls)
                    tool_messages, tool_error = await self._process_tool_turn(
                        task_id=task_id,
                        iteration=iteration,
                        assistant_message=assistant_message,
                        messages=messages,
                        steps=steps,
                        state=state,
                    )
                    step_ctx.result = tool_messages

                    for tool_message in tool_messages:
                        yield StreamEvent(type="tool_result", data=tool_message)

                    if tool_error is not None:
                        await self._notify_run_error(task_id, tool_error)
                        yield StreamEvent(type="agent_error", data=tool_error)
                        raise tool_error

            if self.raise_on_max_iterations:
                error = AgentMaxIterationsError(
                    (
                        "agent did not produce a final answer within "
                        f"max_iterations={self.max_iterations}"
                    ),
                    messages=messages,
                    steps=steps,
                    state=state,
                )
                await self._notify_run_error(task_id, error)
                yield StreamEvent(type="agent_error", data=error)
                raise error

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
            await self._notify_run_end(task_id, result)
            yield StreamEvent(type="agent_completed", data=result)

    def run(
        self,
        user_input: str,
        history: list[ChatMessage] | None = None,
        state: Any = None,
        task_id: str | None = None,
    ) -> AgentResult:
        """Synchronous counterpart of :meth:`arun`."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.arun(user_input, history, state, task_id))

        raise RuntimeError(
            "Agent.run() cannot be called from inside a running event loop; "
            "use 'await agent.arun(...)' instead."
        )
