import inspect
import time
from collections.abc import AsyncIterator
from typing import Any, Optional

from logger import get_logger
from autopilot.agent.schema import AgentEvent, AgentEventType, AgentResult, AgentStep, Status, ToolExecution
from autopilot.agent.state import AgentState
from autopilot.llm.base import BaseChatModel, ChatResponse, Message, ToolCall
from autopilot.memory import AgentMemory, Episode
from autopilot.middleware.base import MiddlewareContext
from autopilot.middleware.hitl import HumanInTheLoopMiddleware
from autopilot.tools import memory_tools
from autopilot.tools.registry import ToolRegistry, registry

logger = get_logger(__name__)

DEFAULT_SYSTEM_PROMPT = (
    "You are Autopilot, an autonomous agent that solves tasks by reasoning step "
    "by step and calling tools when you need information or need to take an "
    "action. Call a tool whenever it would help; once you have enough "
    "information, respond with a final answer and stop calling tools."
)


class ReActAgent:
    """
    A ReAct agent driven by native provider tool-calling: each turn, the model
    either requests one or more tool calls or produces a final answer. Tool
    results are fed back as tool-role messages and the loop continues until the
    model stops requesting tools or `max_iterations` is hit.
    """

    def __init__(
        self,
        model: BaseChatModel,
        tools: ToolRegistry = registry,
        memory: Optional[AgentMemory] = None,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
        max_iterations: int = 15,
    ) -> None:
        self.model = model
        self.tools = tools
        self.memory = memory
        self.system_prompt = system_prompt
        self.max_iterations = max_iterations
        self._hitl = next(
            (m for m in self.model.middlewares if isinstance(m, HumanInTheLoopMiddleware)), None
        )
        if self.memory is not None:
            memory_tools.bind_memory(self.memory)

    async def _recall(self, query: str, session_id: str) -> str:
        """Pull relevant context from memory to ground this run, if memory is configured."""
        if self.memory is None:
            return ""

        facts = await self.memory.semantic.search(query, limit=3)
        episodes = await self.memory.episodic.search(query, limit=2, session_id=session_id)
        procedures = await self.memory.procedural.search(query, limit=2)

        parts: list[str] = []
        if facts:
            parts.append("Relevant known facts:\n" + "\n".join(f"- {fact.text}" for fact in facts))
        if episodes:
            parts.append(
                "Relevant past interactions:\n"
                + "\n".join(f"- Q: {ep.query}\n  A: {ep.answer}" for ep in episodes)
            )
        if procedures:
            parts.append(
                "Known procedures:\n"
                + "\n".join(f"- when '{p.trigger}': {p.procedure}" for p in procedures)
            )
        return "\n\n".join(parts)

    async def _approve_tool_call(self, call: ToolCall) -> bool:
        if self._hitl is None:
            return True
        ctx = MiddlewareContext(
            provider=self.model.provider,
            model=self.model.name,
            method="tool_call",
            messages=[],
            params={},
        )
        return await self._hitl.approve(call.name, call.arguments, ctx)

    async def _execute_tool(self, call: ToolCall) -> ToolExecution:
        start = time.monotonic()

        if not self.tools.has(call.name):
            return ToolExecution(
                call=call,
                error=f"unknown tool '{call.name}'",
                duration_ms=(time.monotonic() - start) * 1000,
            )

        approved = await self._approve_tool_call(call)
        if not approved:
            return ToolExecution(
                call=call,
                error=f"tool call '{call.name}' was rejected by the reviewer",
                duration_ms=(time.monotonic() - start) * 1000,
                approved=False,
            )

        try:
            args_model = self.tools.args_model(call.name)
            validated = args_model.model_validate(call.arguments)
            func = self.tools.get(call.name)
            output = func(**validated.model_dump())
            if inspect.isawaitable(output):
                output = await output
            return ToolExecution(
                call=call,
                output=str(output),
                duration_ms=(time.monotonic() - start) * 1000,
            )
        except Exception as e:
            logger.error("tool '%s' raised: %s", call.name, e)
            return ToolExecution(
                call=call,
                error=str(e),
                duration_ms=(time.monotonic() - start) * 1000,
            )

    async def _setup_state(self, query: str, session_id: str) -> AgentState:
        state = AgentState(query=query, session_id=session_id)
        state.status = Status.RUNNING

        system_prompt = self.system_prompt
        recalled = await self._recall(query, session_id)
        if recalled:
            system_prompt = f"{system_prompt}\n\n{recalled}"

        state.append(Message(role="system", content=system_prompt))
        state.append(Message(role="user", content=query))
        return state

    async def _finalize(self, state: AgentState, answer: str) -> AgentResult:
        result = AgentResult(
            answer=answer,
            status=state.status,
            iterations=state.iteration,
            trace=state.trace,
        )
        if self.memory is not None:
            await self.memory.episodic.add(
                Episode(
                    session_id=state.session_id,
                    query=state.query,
                    answer=result.answer,
                    status=result.status.value,
                )
            )
        return result

    def _timeout_answer(self, state: AgentState) -> str:
        last_content = next((s.content for s in reversed(state.trace) if s.content), None)
        return last_content or "Agent stopped: maximum iterations reached without a final answer."

    async def run(self, query: str, *, session_id: str = "default") -> AgentResult:
        state = await self._setup_state(query, session_id)
        tool_schemas = self.tools.as_list()
        answer = ""

        while state.iteration < self.max_iterations:
            state.iteration += 1
            response = await self.model.ainvoke(state.messages, tools=tool_schemas)

            if not response.tool_calls:
                answer = response.content or ""
                state.append(Message(role="assistant", content=answer))
                state.record_step(AgentStep(iteration=state.iteration, content=answer))
                state.status = Status.COMPLETED
                break

            state.append(
                Message(role="assistant", content=response.content, tool_calls=response.tool_calls)
            )
            executions: list[ToolExecution] = []
            for call in response.tool_calls:
                execution = await self._execute_tool(call)
                executions.append(execution)
                result_text = execution.error if execution.error is not None else (execution.output or "")
                state.append(
                    Message(role="tool", tool_call_id=call.id, name=call.name, content=result_text)
                )
            state.record_step(
                AgentStep(iteration=state.iteration, content=response.content, tool_executions=executions)
            )
        else:
            state.status = Status.FAILED
            answer = self._timeout_answer(state)

        return await self._finalize(state, answer)

    async def astream(self, query: str, *, session_id: str = "default") -> AsyncIterator[AgentEvent]:
        """
        Same ReAct loop as `run()`, but yields incremental events as they happen:
        `TOKEN` for each text delta, `TOOL_CALL`/`TOOL_RESULT` around each tool
        execution, and a terminal `FINAL` event carrying the same `AgentResult`
        `run()` would have returned.
        """
        state = await self._setup_state(query, session_id)
        tool_schemas = self.tools.as_list()
        answer = ""

        while state.iteration < self.max_iterations:
            state.iteration += 1
            response: Optional[ChatResponse] = None
            async for chunk in self.model.astream(state.messages, tools=tool_schemas):
                if isinstance(chunk, ChatResponse):
                    response = chunk
                else:
                    yield AgentEvent(type=AgentEventType.TOKEN, content=chunk)

            assert response is not None, "provider astream() did not yield a final ChatResponse"

            if not response.tool_calls:
                answer = response.content or ""
                state.append(Message(role="assistant", content=answer))
                state.record_step(AgentStep(iteration=state.iteration, content=answer))
                state.status = Status.COMPLETED
                break

            state.append(
                Message(role="assistant", content=response.content, tool_calls=response.tool_calls)
            )
            executions: list[ToolExecution] = []
            for call in response.tool_calls:
                yield AgentEvent(type=AgentEventType.TOOL_CALL, tool_call=call)
                execution = await self._execute_tool(call)
                executions.append(execution)
                yield AgentEvent(type=AgentEventType.TOOL_RESULT, tool_call=call, tool_execution=execution)
                result_text = execution.error if execution.error is not None else (execution.output or "")
                state.append(
                    Message(role="tool", tool_call_id=call.id, name=call.name, content=result_text)
                )
            state.record_step(
                AgentStep(iteration=state.iteration, content=response.content, tool_executions=executions)
            )
        else:
            state.status = Status.FAILED
            answer = self._timeout_answer(state)

        result = await self._finalize(state, answer)
        yield AgentEvent(type=AgentEventType.FINAL, content=result.answer, result=result)
