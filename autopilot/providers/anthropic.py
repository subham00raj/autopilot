import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx

from autopilot.core.events import (
    ProviderEvent,
    Stop,
    TextDelta,
    ThinkingDelta,
    ToolCallDelta,
    ToolCallEnd,
    ToolCallStart,
    Usage,
)
from autopilot.core.messages import (
    GenerationParams,
    Message,
    TextBlock,
    ToolCallBlock,
    ToolDefinition,
    ToolResultBlock,
)
from autopilot.providers.http import HTTPProvider, parse_arguments, sse_data


def serialize(messages: Sequence[Message]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for message in messages:
        if message.role == "system":
            continue
        blocks: list[dict[str, Any]] = []
        for block in message.content:
            if isinstance(block, TextBlock):
                blocks.append({"type": "text", "text": block.text})
            elif isinstance(block, ToolCallBlock):
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": block.call_id,
                        "name": block.name,
                        "input": block.arguments,
                    }
                )
            elif isinstance(block, ToolResultBlock):
                blocks.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.call_id,
                        "content": block.content,
                        "is_error": block.is_error,
                    }
                )
            else:
                raise ValueError("Image attachments are not supported until the upload milestone")
        result.append(
            {"role": "user" if message.role == "tool" else message.role, "content": blocks}
        )
    return result


class AnthropicProvider(HTTPProvider):
    def stream(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolDefinition],
        system: str,
        params: GenerationParams,
    ) -> AsyncIterator[ProviderEvent]:
        body: dict[str, Any] = {
            **params.model_dump(),
            "messages": serialize(messages),
            "stream": True,
            "system": "\n\n".join(
                filter(None, [system, *[m.text for m in messages if m.role == "system"]])
            ),
        }
        if tools:
            body["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.parameters}
                for t in tools
            ]
        headers = {"anthropic-version": "2023-06-01", "x-api-key": self.api_key or ""}
        return self._request("/messages", body, headers, self._decode)

    async def _decode(self, response: httpx.Response) -> AsyncIterator[ProviderEvent]:
        calls: dict[int, dict[str, Any]] = {}
        input_tokens = output_tokens = 0
        reason = "stop"
        async for data in sse_data(response):
            chunk = json.loads(data)
            kind = chunk["type"]
            if kind == "error":
                raise ValueError("Anthropic stream error")
            if kind == "message_start":
                input_tokens = chunk["message"].get("usage", {}).get("input_tokens", 0)
            elif kind == "content_block_start":
                block = chunk["content_block"]
                if block["type"] == "tool_use":
                    calls[chunk["index"]] = {**block, "raw": ""}
                    yield ToolCallStart(call_id=block["id"], name=block["name"])
            elif kind == "content_block_delta":
                delta = chunk["delta"]
                if delta["type"] == "text_delta":
                    yield TextDelta(text=delta["text"])
                elif delta["type"] == "thinking_delta":
                    yield ThinkingDelta(text=delta["thinking"])
                elif delta["type"] == "input_json_delta":
                    call = calls[chunk["index"]]
                    call["raw"] += delta["partial_json"]
                    yield ToolCallDelta(call_id=call["id"], arguments=delta["partial_json"])
            elif kind == "content_block_stop" and chunk["index"] in calls:
                call = calls.pop(chunk["index"])
                yield ToolCallEnd(
                    call=ToolCallBlock(
                        call_id=call["id"],
                        name=call["name"],
                        arguments=parse_arguments(call["raw"])
                        if call["raw"]
                        else call.get("input", {}),
                    )
                )
            elif kind == "message_delta":
                reason = chunk["delta"].get("stop_reason") or "stop"
                output_tokens = chunk.get("usage", {}).get("output_tokens", 0)
            elif kind == "message_stop":
                if calls:
                    raise ValueError("Incomplete tool calls")
                yield Usage(input_tokens=input_tokens, output_tokens=output_tokens)
                yield Stop(reason=reason)
                return
        raise ValueError("Anthropic stream ended without message_stop")
