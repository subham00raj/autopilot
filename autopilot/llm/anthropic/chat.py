import settings
from collections.abc import AsyncIterator
from typing import Any, TypeVar, overload

from pydantic import BaseModel

from autopilot.llm.error import normalize_error
from autopilot.middleware.base import BaseMiddleware
from autopilot.llm.base import BaseChatModel, ChatResponse, Message, ToolCall

from anthropic import AsyncAnthropic

T = TypeVar("T", bound=BaseModel)


class ChatAnthropic(BaseChatModel):

    def __init__(
        self,
        model: str,
        temperature: float | None = 0.2,
        top_p: float | None = None,
        max_output_tokens: int | None = 2048,
        api_key: str = settings.anthropic_api_key,
        base_url: str | None = None,
        timeout: float | None = None,
        max_retries: int = 3,
        middlewares: list[BaseMiddleware] | None = None,
    ) -> None:
        super().__init__(
            model=model,
            temperature=temperature,
            top_p=top_p,
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            max_output_tokens=max_output_tokens,
            middlewares=middlewares,
        )

    @property
    def provider(self) -> str:
        return "anthropic"

    def get_client(self) -> AsyncAnthropic:
        return AsyncAnthropic(api_key=self.api_key, base_url=self.base_url)

    def _error_boundary(self):
        return normalize_error(
            model=self.name,
            rate_limit_exc=Exception,
            connection_exc=Exception,
            status_exc=Exception,
        )

    def _normalize_messages(
        self,
        messages: str | list[dict[str, Any]] | list[Message],
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Returns (messages, system_prompt) - Anthropic takes system as a top-level param."""
        if isinstance(messages, str):
            return [{"role": "user", "content": messages}], None

        system_parts: list[str] = []
        normalized: list[dict[str, Any]] = []
        for message in messages:
            if isinstance(message, Message):
                if message.role == "system":
                    if message.content:
                        system_parts.append(message.content)
                    continue
                if message.role == "tool":
                    normalized.append({
                        "role": "user",
                        "content": [{
                            "type": "tool_result",
                            "tool_use_id": message.tool_call_id,
                            "content": message.content or "",
                        }],
                    })
                    continue
                if message.tool_calls:
                    blocks: list[dict[str, Any]] = []
                    if message.content:
                        blocks.append({"type": "text", "text": message.content})
                    for call in message.tool_calls:
                        blocks.append({
                            "type": "tool_use",
                            "id": call.id,
                            "name": call.name,
                            "input": call.arguments,
                        })
                    normalized.append({"role": "assistant", "content": blocks})
                    continue
                normalized.append({"role": message.role, "content": message.content or ""})
            else:
                role = message.get("role", "user")
                if role == "system":
                    system_parts.append(str(message.get("content", "")))
                    continue
                normalized.append({"role": str(role), "content": message.get("content", "")})
        return normalized, ("\n".join(system_parts) if system_parts else None)

    @staticmethod
    def _to_anthropic_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {
                "name": meta["name"],
                "description": meta.get("description", ""),
                "input_schema": meta.get("parameters", {}),
            }
            for meta in tools
        ]

    @overload
    async def ainvoke(
        self,
        messages: str | list[dict[str, Any]],
        output_format: None = None,
        tools: None = None,
        **kwargs: Any,
    ) -> str: ...

    @overload
    async def ainvoke(
        self,
        messages: str | list[dict[str, Any]],
        output_format: type[T],
        tools: None = None,
        **kwargs: Any,
    ) -> T: ...

    @overload
    async def ainvoke(
        self,
        messages: str | list[dict[str, Any]],
        output_format: None = None,
        *,
        tools: list[dict[str, Any]],
        **kwargs: Any,
    ) -> ChatResponse: ...

    async def ainvoke(
        self,
        messages: str | list[dict[str, Any]],
        output_format: type[T] | None = None,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> T | str | ChatResponse:
        self._validate_tools_and_output_format(tools, output_format)

        async with self._run_middlewares("ainvoke", messages, kwargs) as ctx:
            async with self._error_boundary():
                client = self.get_client()
                payload, system_prompt = self._normalize_messages(ctx.messages)
                params: dict[str, Any] = {
                    "model": self.model,
                    "messages": payload,
                    "max_tokens": self.max_output_tokens or 2048,
                    "temperature": self.temperature,
                    "top_p": self.top_p,
                }
                if system_prompt is not None:
                    params["system"] = system_prompt
                if tools is not None:
                    params["tools"] = self._to_anthropic_tools(tools)
                params.update(kwargs)

                response = await client.messages.create(**params)

                content_blocks = getattr(response, "content", [])
                text = "".join(
                    block.text for block in content_blocks if getattr(block, "type", None) == "text"
                )

                if tools is not None:
                    tool_calls = [
                        ToolCall(id=block.id, name=block.name, arguments=block.input or {})
                        for block in content_blocks
                        if getattr(block, "type", None) == "tool_use"
                    ]
                    stop_reason = {
                        "tool_use": "tool_use",
                        "max_tokens": "max_tokens",
                    }.get(response.stop_reason, "end_turn")
                    ctx.result = ChatResponse(
                        content=text or None,
                        tool_calls=tool_calls,
                        stop_reason=stop_reason,
                    )
                    return ctx.result

                if output_format is None:
                    ctx.result = text
                    return text

                try:
                    ctx.result = output_format.model_validate_json(text)
                except Exception:
                    ctx.result = text
                return ctx.result

    async def astream(
        self,
        messages: str | list[dict[str, Any]],
        output_format: type[T] | None = None,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str | ChatResponse]:
        self._validate_tools_and_output_format(tools, output_format)

        async with self._run_middlewares("astream", messages, kwargs) as ctx:
            async with self._error_boundary():
                client = self.get_client()
                payload, system_prompt = self._normalize_messages(ctx.messages)
                params: dict[str, Any] = {
                    "model": self.model,
                    "messages": payload,
                    "max_tokens": self.max_output_tokens or 2048,
                    "temperature": self.temperature,
                    "top_p": self.top_p,
                }
                if system_prompt is not None:
                    params["system"] = system_prompt
                if tools is not None:
                    params["tools"] = self._to_anthropic_tools(tools)
                params.update(kwargs)

                chunks: list[str] = []
                async with client.messages.stream(**params) as stream:
                    async for event in stream:
                        if getattr(event, "type", None) == "content_block_delta":
                            delta = getattr(event, "delta", None)
                            if delta is not None and getattr(delta, "text", None):
                                chunks.append(delta.text)
                                yield delta.text

                    if tools is not None:
                        final_message = await stream.get_final_message()
                        tool_calls = [
                            ToolCall(id=block.id, name=block.name, arguments=block.input or {})
                            for block in final_message.content
                            if getattr(block, "type", None) == "tool_use"
                        ]
                        stop_reason = {
                            "tool_use": "tool_use",
                            "max_tokens": "max_tokens",
                        }.get(final_message.stop_reason, "end_turn")
                        ctx.result = ChatResponse(
                            content="".join(chunks) or None,
                            tool_calls=tool_calls,
                            stop_reason=stop_reason,
                        )
                        yield ctx.result
                        return

                ctx.result = "".join(chunks)
