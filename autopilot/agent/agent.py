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
from autopilot.agent.types import AgentResult, AgentStep
from autopilot.llm.base import BaseChatModel
from autopilot.llm.message import (
    AssistantMessage,
    ChatMessage,
    SystemMessage,
    ToolMessage,
    UserMessage,
)
from autopilot.llm.tools import ToolLike
from autopilot.llm.types import StreamEvent
from autopilot.logger import get_logger
from autopilot.middleware.base import BaseMiddleware, MiddlewareContext
from autopilot.tools.registry import ToolRegistry

logger = get_logger(__name__)

ToolApprovalCallback = Callable[[str, dict[str, Any]], bool | Awaitable[bool]]
ToolErrorPolicy = Literal["message", "raise"]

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
        self.tools = tools
        self.registry = registry if registry is not None else ToolRegistry()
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

    async def _approve(self, name: str, args: dict[str, Any]) -> bool:
        if self.approval_callback is None:
            return True
        decision = self.approval_callback(name, args)
        if inspect.isawaitable(decision):
            decision = await decision
        return bool(decision)

    async def _execute(self, name: str, args: dict[str, Any]) -> Any:
        """Run one tool call with timeout and retry on any exception."""
        for attempt in range(self.tool_retries + 1):
            try:
                return await asyncio.wait_for(
                    self.registry.aexecute_validated(name, args),
                    timeout=self.tool_timeout,
                )
            except Exception as error:
                if attempt == self.tool_retries:
                    raise
                delay = self.tool_retry_backoff * 2**attempt
                logger.warning(
                    "tool '%s' failed (attempt %d), retrying in %.1fs: %s",
                    name, attempt + 1, delay, error,
                )
                await asyncio.sleep(delay)

    async def _call_tool(self, call: Any) -> tuple[ToolMessage, Exception | None]:
        """Run one tool call. Always returns a ToolMessage (so the transcript
        stays valid) plus the exception if execution itself failed."""

        def reply(text: str) -> ToolMessage:
            return ToolMessage(content=text, tool_call_id=call.id)

        # Bad tool name / arguments are the model's mistake: always tell it, never abort.
        try:
            args = self.registry.validate_arguments(call.name, call.arguments)
        except Exception as error:
            return reply(f"Invalid call to '{call.name}': {error}"), None

        try:
            if not await self._approve(call.name, args):
                logger.warning("tool call '%s' rejected by reviewer", call.name)
                return reply(f"Tool call '{call.name}' was rejected by the reviewer."), None
            return reply(_to_text(await self._execute(call.name, args))), None
        except Exception as error:
            logger.exception("tool call '%s' failed", call.name)
            # str() is empty for e.g. TimeoutError, so fall back to the type name.
            reason = str(error) or type(error).__name__
            return reply(f"Error executing tool '{call.name}': {reason}"), error

    async def _run_tools(self, calls: list[Any]) -> list[tuple[ToolMessage, Exception | None]]:
        if self.concurrent_tool_calls and len(calls) > 1:
            return list(await asyncio.gather(*(self._call_tool(c) for c in calls)))
        return [await self._call_tool(c) for c in calls]

    # --------------------------------------------------------------- public API

    async def astream(
        self,
        user_input: str,
        history: list[ChatMessage] | None = None,
        state: Any = None,
        task_id: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Run the agent, yielding every model StreamEvent, a "tool_result"
        event per executed tool call, and finally "agent_completed" (data is
        the AgentResult) or "agent_error" (data is the exception, re-raised
        afterwards)."""
        task_id = task_id or uuid.uuid4().hex
        messages = self._build_messages(user_input, history)
        steps: list[AgentStep] = []
        started_at = time.monotonic()
        tool_calls_made = 0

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
                        async for event in self.model.astream(messages, tools=self.tools):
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
                        outcomes = await self._run_tools(reply.tool_calls)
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

                        for tool_message in tool_messages:
                            yield StreamEvent(type="tool_result", data=tool_message)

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
    from autopilot.tools import tool
    from autopilot.llm.openai.chat import ChatOpenAI
    from rich.console import Console, Group
    from rich.live import Live
    from rich.markdown import Markdown
    from rich.spinner import Spinner
    from rich.table import Table
    from rich.text import Text

    @tool
    def add(a: float, b: float) -> float:
        """Add two numbers."""
        return a + b

    async def stream_run(agent: Agent, prompt: str, history=None):
        """Live activity timeline: thinking lines, tool calls under them, then the answer."""
        console = Console()
        rows: list[dict] = []       # timeline entries, in order
        pending: list[dict] = []    # tool rows still waiting for a result
        answer = ""
        final = None
        started = time.monotonic()
        seconds = None              # set once the work is over
        working = Spinner("dots", style="cyan")

        def line(mark, body: Text, indent: int):
            grid = Table.grid(padding=(0, 1))
            grid.add_column(width=indent + 1, justify="right")
            grid.add_column(overflow="fold")
            grid.add_row(mark, body)
            return grid

        def short(value, limit=80) -> str:
            text = " ".join(str(value).split())
            return text if len(text) <= limit else text[: limit - 1] + "…"

        def render():
            parts = []
            if seconds is None:
                elapsed = int(time.monotonic() - started)
                parts.append(line(working, Text(f"Thinking… {elapsed}s", style="bold"), 0))
            else:
                parts.append(Text(f"▾ Thought for {seconds}s", style="bold dim"))
            for row in rows:
                if row["kind"] == "thought":
                    parts.append(line("•", Text(row["text"], style="dim"), 2))
                    continue
                body = Text(row["name"], style="bold")
                body.append(f"  {short(row['args'])}", style="dim")
                if row["result"] is not None:
                    body.append(f"\n→ {short(row['result'])}", style="dim" if row["ok"] else "red")
                    mark = Text("✓" if row["ok"] else "✗", style="green" if row["ok"] else "red")
                else:
                    mark = row["spinner"]
                parts.append(line(mark, body, 6))
            if answer:
                parts.append(Text(""))
                parts.append(Markdown(answer))
            return Group(*parts)

        def stop_clock() -> None:
            nonlocal seconds
            if seconds is None:
                seconds = max(1, round(time.monotonic() - started))

        try:
            with Live(console=console, get_renderable=render, refresh_per_second=12, transient=True):
                async for event in agent.astream(prompt, history=history):
                    if event.type == "reasoning_step":
                        seconds = None
                        rows.append({"kind": "thought", "text": event.content})
                    elif event.type == "text":
                        stop_clock()
                        answer += event.content
                    elif event.type == "tool_call_done":
                        seconds = None
                        if answer.strip():  # text before a tool call is narration, not the answer
                            rows.append({"kind": "thought", "text": answer.strip()})
                        answer = ""
                        row = {"kind": "tool", "name": event.tool_name, "args": event.arguments,
                               "result": None, "ok": True, "spinner": Spinner("dots", style="cyan")}
                        rows.append(row)
                        pending.append(row)
                    elif event.type == "tool_result" and pending:
                        row = pending.pop(0)  # results arrive in call order
                        result = event.data.content
                        row["result"] = result
                        row["ok"] = not (
                            result.startswith(("Error executing tool", "Invalid call to"))
                            or result.endswith("was rejected by the reviewer.")
                        )
                    elif event.type == "agent_completed":
                        stop_clock()
                        final = event.data
        finally:
            # Print the finished timeline once, in full (also after an error).
            stop_clock()
            for row in pending:
                row["result"], row["ok"] = "no result", False
            console.print(render())
        return final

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

        await stream_run(agent, "Use the add tool for every addition. Compute 17.5 + 24.25, 100 + 250.5, and 3.14 + 2.86. Then add those three results together and tell me the total.")
    asyncio.run(main())