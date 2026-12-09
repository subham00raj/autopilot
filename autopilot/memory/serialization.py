"""Convert chat messages to and from JSON-safe dicts for storage."""

from __future__ import annotations

import base64
from typing import Any

from autopilot.llm.message import (
    AssistantMessage,
    ChatMessage,
    ContentPartImage,
    ContentPartText,
    SystemMessage,
    ToolCall,
    ToolMessage,
    UserMessage,
)


def _content_to_json(content: Any) -> Any:
    if content is None or isinstance(content, str):
        return content
    parts: list[dict[str, str]] = []
    for part in content:
        if isinstance(part, ContentPartText):
            parts.append({"type": "text", "text": part.text})
        elif isinstance(part, ContentPartImage):
            parts.append({"type": "image", "image_url": part.image_url})
        else:
            raise TypeError(f"unsupported content part: {type(part).__name__}")
    return parts


def _content_from_json(content: Any) -> Any:
    if content is None or isinstance(content, str):
        return content
    parts: list[ContentPartText | ContentPartImage] = []
    for part in content:
        if part["type"] == "text":
            parts.append(ContentPartText(text=part["text"]))
        elif part["type"] == "image":
            parts.append(ContentPartImage(image_url=part["image_url"]))
        else:
            raise ValueError(f"unsupported content part type: {part['type']!r}")
    return parts


def message_to_dict(message: ChatMessage) -> dict[str, Any]:
    data: dict[str, Any] = {"role": message.role}
    if isinstance(message, ToolMessage):
        data["content"] = message.content
        data["tool_call_id"] = message.tool_call_id
        return data

    data["content"] = _content_to_json(message.content)
    if message.name is not None:
        data["name"] = message.name
    if isinstance(message, AssistantMessage) and message.tool_calls:
        data["tool_calls"] = [
            {
                "id": call.id,
                "name": call.name,
                "arguments": call.arguments,
                **(
                    {"signature": base64.b64encode(call.signature).decode()}
                    if call.signature is not None
                    else {}
                ),
            }
            for call in message.tool_calls
        ]
    return data


def message_from_dict(data: dict[str, Any]) -> ChatMessage:
    role = data["role"]
    if role == "user":
        return UserMessage(content=_content_from_json(data["content"]), name=data.get("name"))
    if role == "system":
        return SystemMessage(content=_content_from_json(data["content"]), name=data.get("name"))
    if role == "tool":
        return ToolMessage(content=data["content"], tool_call_id=data["tool_call_id"])
    if role == "assistant":
        calls = [
            ToolCall(
                id=call["id"],
                name=call["name"],
                arguments=call["arguments"],
                signature=base64.b64decode(call["signature"]) if "signature" in call else None,
            )
            for call in data.get("tool_calls", [])
        ]
        return AssistantMessage(
            content=_content_from_json(data.get("content")),
            name=data.get("name"),
            tool_calls=calls,
        )
    raise ValueError(f"unknown message role: {role!r}")


def message_text(message: ChatMessage) -> str:
    """Plain text of a message, for titles and display."""
    content = message.content
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    return " ".join(part.text for part in content if isinstance(part, ContentPartText))
