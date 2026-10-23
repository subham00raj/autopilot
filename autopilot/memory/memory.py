"""Optional lifecycle hooks consumed by the existing Agent API."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from autopilot.agent.types import AgentResult, AgentStep
from autopilot.llm.message import ChatMessage


class MemoryProvider:
    async def on_run_start(
        self,
        *,
        task_id: str,
        user_input: str,
        messages: list[ChatMessage],
        state: Any,
    ) -> list[ChatMessage] | None:
        return None

    async def on_before_call(
        self,
        *,
        task_id: str,
        iteration: int,
        messages: list[ChatMessage],
        steps: list[AgentStep],
        state: Any,
    ) -> list[ChatMessage] | None:
        return None

    async def on_step(self, *, task_id: str, step: AgentStep, state: Any) -> None:
        pass

    async def on_run_end(self, *, task_id: str, result: AgentResult) -> None:
        pass

    async def on_run_error(self, *, task_id: str, error: Exception) -> None:
        pass


class NullMemory(MemoryProvider):
    """Default memory implementation: no persistence or network side effects."""
