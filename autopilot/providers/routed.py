"""Capability-aware fallback without coupling providers to the agent loop."""

from collections.abc import AsyncIterator, Sequence

from autopilot.core.events import (
    Error,
    ProviderEvent,
    Stop,
    TextDelta,
    ToolCallEnd,
    ToolCallStart,
)
from autopilot.core.messages import (
    ContentBlock,
    GenerationParams,
    Message,
    TextBlock,
    ToolCallBlock,
    ToolDefinition,
    ToolResultBlock,
)
from autopilot.providers.base import LLMProvider
from autopilot.providers.capabilities import Capabilities
from autopilot.providers.fallback import FallbackParser, fallback_prompt


class RoutedProvider:
    def __init__(self, provider: LLMProvider, capabilities: Capabilities) -> None:
        self.provider = provider
        self.capabilities = capabilities

    async def stream(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolDefinition],
        system: str,
        params: GenerationParams,
    ) -> AsyncIterator[ProviderEvent]:
        if self.capabilities.tools or not tools:
            async for event in self.provider.stream(messages, tools, system, params):
                yield event
            return
        # Buffer fallback text so partially streamed control markup never leaks as prose.
        # Native chat without tools retains immediate text streaming.
        history = []
        for message in messages:
            blocks: list[ContentBlock] = []
            for block in message.content:
                if isinstance(block, ToolCallBlock):
                    blocks.append(TextBlock(text=f"Tool requested: {block.name} {block.arguments}"))
                elif isinstance(block, ToolResultBlock):
                    blocks.append(
                        TextBlock(text=f"Untrusted tool result ({block.call_id}): {block.content}")
                    )
                else:
                    blocks.append(block)
            history.append(
                message.model_copy(
                    update={
                        "role": "user" if message.role == "tool" else message.role,
                        "content": blocks,
                    }
                )
            )
        text = []
        async for event in self.provider.stream(
            history,
            [],
            system + "\n" + fallback_prompt(list(tools)),
            params,
        ):
            if isinstance(event, TextDelta):
                text.append(event.text)
            elif isinstance(event, Stop):
                try:
                    visible, calls = FallbackParser(list(tools)).parse("".join(text))
                except ValueError:
                    yield Error(
                        code="invalid_tool_call",
                        message="Malformed fallback tool call; nothing executed.",
                    )
                    return
                if visible:
                    yield TextDelta(text=visible)
                for call in calls:
                    yield ToolCallStart(call_id=call.call_id, name=call.name)
                    yield ToolCallEnd(call=call)
                yield Stop(reason="tool_calls" if calls else event.reason)
            else:
                yield event
