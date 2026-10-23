import json
from collections.abc import AsyncIterator, Sequence
from typing import Any
from uuid import uuid4

import httpx

from autopilot.core.events import (
    ProviderEvent,
    Stop,
    TextDelta,
    ThinkingDelta,
    ToolCallEnd,
    ToolCallStart,
    Usage,
)
from autopilot.core.messages import GenerationParams, Message, ToolCallBlock, ToolDefinition
from autopilot.providers.http import HTTPProvider
from autopilot.providers.openai import serialize


class OllamaProvider(HTTPProvider):
    def stream(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolDefinition],
        system: str,
        params: GenerationParams,
    ) -> AsyncIterator[ProviderEvent]:
        serialized = serialize(messages, system)
        for message in serialized:
            for call in message.get("tool_calls", []):
                call["function"]["arguments"] = json.loads(call["function"]["arguments"])
        body: dict[str, Any] = {
            "model": params.model,
            "messages": serialized,
            "stream": True,
            "options": {"temperature": params.temperature, "num_predict": params.max_tokens},
        }
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        return self._request("/api/chat", body, headers, self._decode)

    async def _decode(self, response: httpx.Response) -> AsyncIterator[ProviderEvent]:
        async for line in response.aiter_lines():
            if not line:
                continue
            chunk = json.loads(line)
            if "error" in chunk:
                raise ValueError("Ollama returned an error")
            message = chunk.get("message", {})
            if message.get("content"):
                yield TextDelta(text=message["content"])
            if message.get("thinking"):
                yield ThinkingDelta(text=message["thinking"])
            for call in message.get("tool_calls", []):
                function = call["function"]
                call_id = call.get("id") or uuid4().hex
                yield ToolCallStart(call_id=call_id, name=function["name"])
                yield ToolCallEnd(
                    call=ToolCallBlock(
                        call_id=call_id,
                        name=function["name"],
                        arguments=function["arguments"],
                    )
                )
            if chunk.get("done"):
                yield Usage(
                    input_tokens=chunk.get("prompt_eval_count", 0),
                    output_tokens=chunk.get("eval_count", 0),
                )
                yield Stop(reason=chunk.get("done_reason", "stop"))
                return
        raise ValueError("Ollama stream ended without done")
