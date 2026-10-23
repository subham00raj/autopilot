"""Conversions for callers of the original Autopilot SDK and Agent APIs."""

import json

from autopilot.core.messages import (
    ContentBlock,
    ImageBlock,
    Message,
    TextBlock,
    ToolCallBlock,
    ToolResultBlock,
)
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


def from_legacy(message: ChatMessage) -> Message:
    blocks: list[ContentBlock] = []
    if isinstance(message, ToolMessage):
        blocks.append(ToolResultBlock(call_id=message.tool_call_id, content=message.content))
    else:
        content = message.content
        if isinstance(content, str):
            blocks.append(TextBlock(text=content))
        elif content:
            for part in content:
                if isinstance(part, ContentPartText):
                    blocks.append(TextBlock(text=part.text))
                elif isinstance(part, ContentPartImage):
                    blocks.append(
                        ImageBlock(
                            attachment_id=part.image_url, mime_type="application/octet-stream"
                        )
                    )
        if isinstance(message, AssistantMessage):
            for call in message.tool_calls:
                blocks.append(
                    ToolCallBlock(
                        call_id=call.id, name=call.name, arguments=json.loads(call.arguments)
                    )
                )
    return Message(role=message.role, content=blocks)


def to_legacy(message: Message) -> ChatMessage:
    if message.role == "tool":
        results = [b for b in message.content if isinstance(b, ToolResultBlock)]
        if len(results) != 1:
            raise ValueError("Legacy tool messages require exactly one result")
        return ToolMessage(content=results[0].content, tool_call_id=results[0].call_id)
    if message.role == "assistant":
        return AssistantMessage(
            content=message.text,
            tool_calls=[
                ToolCall(id=b.call_id, name=b.name, arguments=json.dumps(b.arguments))
                for b in message.content
                if isinstance(b, ToolCallBlock)
            ],
        )
    if message.role == "system":
        return SystemMessage(content=message.text)
    parts: list[ContentPartText | ContentPartImage] = []
    for block in message.content:
        if isinstance(block, TextBlock):
            parts.append(ContentPartText(text=block.text))
        elif isinstance(block, ImageBlock):
            parts.append(ContentPartImage(image_url=block.attachment_id))
    return UserMessage(content=parts)
