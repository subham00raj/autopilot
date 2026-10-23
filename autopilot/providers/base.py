from collections.abc import AsyncIterator, Sequence
from typing import Protocol

from autopilot.core.events import ProviderEvent
from autopilot.core.messages import GenerationParams, Message, ToolDefinition


class LLMProvider(Protocol):
    def stream(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolDefinition],
        system: str,
        params: GenerationParams,
    ) -> AsyncIterator[ProviderEvent]: ...
