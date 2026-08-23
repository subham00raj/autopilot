import json
import settings
from typing import Any, TypeVar, overload
from collections.abc import AsyncIterator

from openai import APIConnectionError, APIStatusError, AsyncOpenAI, RateLimitError
from pydantic import BaseModel

from autopilot.llm.base import BaseChatModel, ChatResponse, Message, ToolCall
from autopilot.llm.error import normalize_error
from autopilot.middleware.base import BaseMiddleware


T = TypeVar("T", bound=BaseModel)


class ChatNVIDIA(BaseChatModel):
    def __init__(
        self,
        model: str,
        temperature: float | None = None,
        top_p: float | None = None,
        max_output_tokens: int | None = 163840,
        api_key: str = settings.nvidia_api_key,
        base_url: str = "https://integrate.api.nvidia.com/v1",
        timeout: float | None = None,
        max_retries: int = 3,
        enable_thinking: bool = True,
        reasoning_budget: int | None = 16384,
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

        self.enable_thinking = enable_thinking
        self.reasoning_budget = reasoning_budget

    @property
    def provider(self) -> str:
        return "ChatNvidia"

    def get_client(self) -> AsyncOpenAI:
        return AsyncOpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=self.timeout,
            max_retries=self.max_retries,
        )

    def _error_boundary(self):
        return normalize_error(
            model=self.name,
            rate_limit_exc=RateLimitError,
            connection_exc=APIConnectionError,
            status_exc=APIStatusError,
        )

    def _get_extra_body(self) -> dict[str, Any]:
        extra_body: dict[str, Any] = {
            "chat_template_kwargs": {"enable_thinking": self.enable_thinking},
        }
        if self.reasoning_budget is not None:
            extra_body["reasoning_budget"] = self.reasoning_budget
        return extra_body

    def _get_chat_params(self, **overrides: Any) -> dict[str, Any]:
        params: dict[str, Any] = {
            "temperature": self.temperature,
            "top_p": self.top_p,
            "max_tokens": self.max_output_tokens,
        }
        params = {key: value for key, value in params.items() if value is not None}
        params["extra_body"] = self._get_extra_body()
        params.update(overrides)
        return params

    def _normalize_messages(self, messages: list[dict[str, Any]] | list[Message] | str) -> list[dict[str, Any]]:
        if isinstance(messages, str):
            return [{"role": "user", "content": messages}]

        normalized: list[dict[str, Any]] = []
        for message in messages:
            if isinstance(message, Message):
                if message.role == "tool":
                    normalized.append({
                        "role": "tool",
                        "tool_call_id": message.tool_call_id,
                        "content": message.content or "",
                    })
                    continue
                if message.tool_calls:
                    normalized.append({
                        "role": "assistant",
                        "content": message.content,
                        "tool_calls": [
                            {
                                "id": call.id,
                                "type": "function",
                                "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
                            }
                            for call in message.tool_calls
                        ],
                    })
                    continue
                normalized.append({"role": message.role, "content": message.content or ""})
            else:
                normalized.append(dict(message))
        return normalized

    @staticmethod
    def _to_nvidia_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": meta["name"],
                    "description": meta.get("description", ""),
                    "parameters": meta.get("parameters", {}),
                },
            }
            for meta in tools
        ]

    @overload
    async def ainvoke(
        self,
        messages: list[dict[str, Any]] | str,
        output_format: None = None,
        tools: None = None,
        **kwargs: Any,
    ) -> str: ...

    @overload
    async def ainvoke(
        self,
        messages: list[dict[str, Any]] | str,
        output_format: type[T],
        tools: None = None,
        **kwargs: Any,
    ) -> T: ...

    @overload
    async def ainvoke(
        self,
        messages: list[dict[str, Any]] | str,
        output_format: None = None,
        *,
        tools: list[dict[str, Any]],
        **kwargs: Any,
    ) -> ChatResponse: ...

    async def ainvoke(
        self,
        messages: list[dict[str, Any]] | str,
        output_format: type[T] | None = None,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> T | str | ChatResponse:
        self._validate_tools_and_output_format(tools, output_format)

        async with self._run_middlewares("ainvoke", messages, kwargs) as ctx:
            async with self._error_boundary():
                client = self.get_client()
                params = self._get_chat_params(**kwargs)
                payload_messages = self._normalize_messages(ctx.messages)

                if tools is not None:
                    response = await client.chat.completions.create(
                        model=self.model,
                        messages=payload_messages,
                        tools=self._to_nvidia_tools(tools),
                        **params,
                    )
                    message = response.choices[0].message
                    raw_tool_calls = getattr(message, "tool_calls", None) or []
                    tool_calls = [
                        ToolCall(
                            id=call.id,
                            name=call.function.name,
                            arguments=json.loads(call.function.arguments or "{}"),
                        )
                        for call in raw_tool_calls
                    ]
                    finish_reason = response.choices[0].finish_reason
                    if tool_calls:
                        stop_reason = "tool_use"
                    elif finish_reason == "length":
                        stop_reason = "max_tokens"
                    else:
                        stop_reason = "end_turn"

                    ctx.result = ChatResponse(
                        content=message.content,
                        tool_calls=tool_calls,
                        stop_reason=stop_reason,
                    )
                    return ctx.result

                if output_format is None:
                    response = await client.chat.completions.create(
                        model=self.model,
                        messages=payload_messages,
                        **params,
                    )
                    ctx.result = response.choices[0].message.content
                    return ctx.result

                response = await client.chat.completions.parse(
                    model=self.model,
                    messages=payload_messages,
                    response_format=output_format,
                    **params,
                )
                parsed = getattr(response.choices[0].message, "parsed", None)
                ctx.result = parsed if parsed is not None else response.choices[0].message.content
                return ctx.result

    async def astream(
        self,
        messages: list[dict[str, Any]] | str,
        output_format: type[T] | None = None,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str | ChatResponse]:
        self._validate_tools_and_output_format(tools, output_format)

        async with self._run_middlewares("astream", messages, kwargs) as ctx:
            async with self._error_boundary():
                client = self.get_client()
                params = self._get_chat_params(**kwargs)
                payload_messages = self._normalize_messages(ctx.messages)

                if tools is not None:
                    stream = await client.chat.completions.create(
                        model=self.model,
                        messages=payload_messages,
                        tools=self._to_nvidia_tools(tools),
                        stream=True,
                        **params,
                    )
                elif output_format is None:
                    stream = await client.chat.completions.create(
                        model=self.model,
                        messages=payload_messages,
                        stream=True,
                        **params,
                    )
                else:
                    stream = await client.chat.completions.parse(
                        model=self.model,
                        messages=payload_messages,
                        response_format=output_format,
                        stream=True,
                        **params,
                    )

                chunks: list[str] = []
                pending_tool_calls: dict[int, dict[str, Any]] = {}
                finish_reason = None
                thinking = False
                async for chunk in stream:
                    if not chunk.choices:
                        continue

                    if chunk.choices[0].finish_reason:
                        finish_reason = chunk.choices[0].finish_reason

                    delta = chunk.choices[0].delta
                    for tc_delta in getattr(delta, "tool_calls", None) or []:
                        entry = pending_tool_calls.setdefault(
                            tc_delta.index, {"id": None, "name": None, "arguments": ""}
                        )
                        if tc_delta.id:
                            entry["id"] = tc_delta.id
                        if tc_delta.function and tc_delta.function.name:
                            entry["name"] = tc_delta.function.name
                        if tc_delta.function and tc_delta.function.arguments:
                            entry["arguments"] += tc_delta.function.arguments

                    reasoning = getattr(delta, "reasoning_content", None)
                    if reasoning:
                        if not thinking:
                            thinking = True
                            yield "<thinking>\n"
                        yield reasoning

                    content = getattr(delta, "content", None)
                    if content:
                        if thinking:
                            thinking = False
                            yield "\n</thinking>\n\n"
                        chunks.append(content)
                        yield content

                if thinking:
                    yield "\n</thinking>\n\n"

                if tools is not None:
                    tool_calls = [
                        ToolCall(
                            id=entry["id"] or f"call_{index}",
                            name=entry["name"] or "",
                            arguments=json.loads(entry["arguments"] or "{}"),
                        )
                        for index, entry in sorted(pending_tool_calls.items())
                    ]
                    if tool_calls:
                        stop_reason = "tool_use"
                    elif finish_reason == "length":
                        stop_reason = "max_tokens"
                    else:
                        stop_reason = "end_turn"
                    ctx.result = ChatResponse(
                        content="".join(chunks) or None,
                        tool_calls=tool_calls,
                        stop_reason=stop_reason,
                    )
                    yield ctx.result
                    return

                ctx.result = "".join(chunks)


if __name__ == "__main__":
    import asyncio
    from autopilot.middleware import LoggingMiddleware
    from autopilot.middleware import MetricsMiddleware
    from autopilot.middleware import TracingMiddleware

    class Response(BaseModel):
        response: str
        confidence: float

    async def main():
        chat_model = ChatNVIDIA(model="nvidia/nemotron-3.5-lightning-30b-a3b", middlewares=[LoggingMiddleware(), MetricsMiddleware(), TracingMiddleware()])
        messages = [{"role": "user", "content": "Explain markov chain in around 50 words?"}]
        async for chunk in chat_model.astream(messages):
            print(chunk, end="", flush=True)
        print()

    asyncio.run(main())

