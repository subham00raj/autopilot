from __future__ import annotations

import json
from typing import Any, overload

from openai.types.responses import (
    ResponseInputContent,
    ResponseInputItemParam,
    ResponseInputTextParam,
)

from autopilot.llm.message import (
    AssistantMessage,
    BaseMessage,
    ContentPartImage,
    ContentPartText,
    SystemMessage,
    ToolCall,
    ToolMessage,
    UserMessage,
)


class OpenAIMessageSerializer:
    """Translate provider-neutral messages into Responses API input items."""

    @staticmethod
    def _serialize_text(part: ContentPartText) -> ResponseInputTextParam:
        return {"type": "input_text", "text": part.text}

    @staticmethod
    def _serialize_image(part: ContentPartImage) -> dict[str, Any]:
        return {"type": "input_image", "image_url": part.image_url}

    @staticmethod
    def _serialize_user_content(
        content: str | list[ContentPartText | ContentPartImage],
    ) -> str | list[ResponseInputContent]:
        if isinstance(content, str):
            return content

        result: list[ResponseInputContent] = []
        for part in content:
            if isinstance(part, ContentPartText):
                result.append(OpenAIMessageSerializer._serialize_text(part))
            elif isinstance(part, ContentPartImage):
                result.append(OpenAIMessageSerializer._serialize_image(part))
            else:
                raise ValueError(f"unsupported user content part: {type(part)!r}")
        return result

    @staticmethod
    def _serialize_system_content(
        content: str | list[ContentPartText],
    ) -> str | list[ResponseInputContent]:
        if isinstance(content, str):
            return content

        result: list[ResponseInputContent] = []
        for part in content:
            if not isinstance(part, ContentPartText):
                raise ValueError(f"unsupported system content part: {type(part)!r}")
            result.append(OpenAIMessageSerializer._serialize_text(part))
        return result

    @staticmethod
    def _serialize_assistant_content(
        content: str | list[ContentPartText] | None,
    ) -> str | list[ResponseInputContent] | None:
        if content is None:
            return None
        if isinstance(content, str):
            return content

        result: list[ResponseInputContent] = []
        for part in content:
            if not isinstance(part, ContentPartText):
                raise ValueError(f"unsupported assistant content part: {type(part)!r}")
            result.append(OpenAIMessageSerializer._serialize_text(part))
        return result

    @staticmethod
    def _serialize_tool_call(tool_call: ToolCall) -> ResponseInputItemParam:
        if not tool_call.id:
            raise ValueError("tool call id cannot be empty")
        if not tool_call.name:
            raise ValueError("tool call name cannot be empty")

        arguments = tool_call.arguments or "{}"
        if not isinstance(arguments, str):
            arguments = json.dumps(arguments, ensure_ascii=False, default=str)

        return {
            "type": "function_call",
            "call_id": tool_call.id,
            "name": tool_call.name,
            "arguments": arguments,
        }

    @staticmethod
    def _serialize_tool_result(message: ToolMessage) -> ResponseInputItemParam:
        if not message.tool_call_id:
            raise ValueError("tool_call_id cannot be empty")

        return {
            "type": "function_call_output",
            "call_id": message.tool_call_id,
            "output": message.content,
        }

    @overload
    @staticmethod
    def serialize(message: UserMessage) -> ResponseInputItemParam: ...

    @overload
    @staticmethod
    def serialize(message: SystemMessage) -> ResponseInputItemParam: ...

    @overload
    @staticmethod
    def serialize(message: AssistantMessage) -> ResponseInputItemParam: ...

    @overload
    @staticmethod
    def serialize(message: ToolMessage) -> ResponseInputItemParam: ...

    @staticmethod
    def serialize(message: BaseMessage) -> ResponseInputItemParam:
        if isinstance(message, UserMessage):
            return {
                "role": "user",
                "content": OpenAIMessageSerializer._serialize_user_content(message.content),
            }

        if isinstance(message, SystemMessage):
            return {
                "role": "system",
                "content": OpenAIMessageSerializer._serialize_system_content(message.content),
            }

        if isinstance(message, AssistantMessage):
            result: dict[str, Any] = {"role": "assistant"}
            content = OpenAIMessageSerializer._serialize_assistant_content(message.content)
            if content is not None:
                result["content"] = content
            return result

        if isinstance(message, ToolMessage):
            return OpenAIMessageSerializer._serialize_tool_result(message)

        raise ValueError(f"unsupported message type: {type(message)!r}")

    @staticmethod
    def serialize_tools(tool_specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Convert canonical tool metadata to Responses API function tools."""
        result: list[dict[str, Any]] = []
        for spec in tool_specs:
            item: dict[str, Any] = {
                "type": "function",
                "name": spec["name"],
                "parameters": spec["parameters"],
            }
            description = spec.get("description")
            if description:
                item["description"] = description
            if "strict" in spec:
                item["strict"] = bool(spec["strict"])
            result.append(item)
        return result

    @staticmethod
    def serialize_messages(
        messages: list[BaseMessage],
    ) -> list[ResponseInputItemParam]:
        """Serialize history while preserving Responses function-call items."""
        result: list[ResponseInputItemParam] = []

        for message in messages:
            if isinstance(message, AssistantMessage) and message.tool_calls:
                if message.content is not None:
                    result.append(OpenAIMessageSerializer.serialize(message))

                result.extend(
                    OpenAIMessageSerializer._serialize_tool_call(call)
                    for call in message.tool_calls
                )
                continue

            result.append(OpenAIMessageSerializer.serialize(message))

        return result
