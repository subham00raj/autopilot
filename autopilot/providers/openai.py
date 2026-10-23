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


def serialize(messages: Sequence[Message], system: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = [{"role": "system", "content": system}] if system else []
    for message in messages:
        text = "".join(b.text for b in message.content if isinstance(b, TextBlock))
        calls = [b for b in message.content if isinstance(b, ToolCallBlock)]
        results = [b for b in message.content if isinstance(b, ToolResultBlock)]
        if any(b.type == "image" for b in message.content):
            raise ValueError("Image attachments are not supported until the upload milestone")
        if results:
            result.extend(
                {"role": "tool", "tool_call_id": b.call_id, "content": b.content} for b in results
            )
        else:
            item: dict[str, Any] = {"role": message.role, "content": text or None}
            if calls:
                item["tool_calls"] = [
                    {
                        "id": b.call_id,
                        "type": "function",
                        "function": {
                            "name": b.name,
                            "arguments": json.dumps(b.arguments),
                        },
                    }
                    for b in calls
                ]
            result.append(item)
    return result


class OpenAIProvider(HTTPProvider):
    def stream(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolDefinition],
        system: str,
        params: GenerationParams,
    ) -> AsyncIterator[ProviderEvent]:
        body: dict[str, Any] = {
            **params.model_dump(),
            "messages": serialize(messages, system),
            "stream": True,
            "stream_options": {"include_usage": True},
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
        return self._request("/chat/completions", body, headers, self._decode)

    async def _decode(self, response: httpx.Response) -> AsyncIterator[ProviderEvent]:
        calls: dict[int, dict[str, str]] = {}
        reason: str | None = None
        async for data in sse_data(response):
            if data == "[DONE]":
                break
            chunk = json.loads(data)
            if "error" in chunk:
                raise ValueError("Provider returned an error")
            if usage := chunk.get("usage"):
                yield Usage(
                    input_tokens=usage.get("prompt_tokens", 0),
                    output_tokens=usage.get("completion_tokens", 0),
                )
            for choice in chunk.get("choices", []):
                delta = choice.get("delta", {})
                if delta.get("content"):
                    yield TextDelta(text=delta["content"])
                if delta.get("reasoning_content"):
                    yield ThinkingDelta(text=delta["reasoning_content"])
                for call in delta.get("tool_calls", []):
                    index = call["index"]
                    function = call.get("function", {})
                    if index not in calls:
                        calls[index] = {
                            "id": call.get("id", f"call_{index}"),
                            "name": "",
                            "arguments": "",
                            "started": "",
                        }
                    item = calls[index]
                    item["name"] += function.get("name", "")
                    if item["name"] and not item["started"]:
                        item["started"] = "yes"
                        yield ToolCallStart(call_id=item["id"], name=item["name"])
                    fragment = function.get("arguments", "")
                    item["arguments"] += fragment
                    if fragment:
                        yield ToolCallDelta(call_id=item["id"], arguments=fragment)
                if choice.get("finish_reason"):
                    reason = choice["finish_reason"]
        if reason is None:
            raise ValueError("Stream ended without a finish reason")
        for item in calls.values():
            yield ToolCallEnd(
                call=ToolCallBlock(
                    call_id=item["id"],
                    name=item["name"],
                    arguments=parse_arguments(item["arguments"]),
                )
            )
        yield Stop(reason=reason)
