import settings
from collections.abc import AsyncIterator
from typing import Any, TypeVar, overload

from pydantic import BaseModel
from google import genai
from google.genai import types

from autopilot.llm.base import BaseChatModel, ChatInput, ChatResponse, Message, ToolCall
from autopilot.llm.error import normalize_error
from autopilot.middleware.base import BaseMiddleware

T = TypeVar("T", bound=BaseModel)


class ChatGemini(BaseChatModel):
    def __init__(
        self,
        model: str,
        temperature: float | None = 0.2,
        reasoning: Any | None = None,
        top_p: float | None = None,
        max_output_tokens: int | None = 2048,
        api_key: str | None = settings.gemini_api_key,
        project: str | None = None,
        enterprise: bool | None = None,
        vertexai: bool | None = None,
        credentials: Any | None = None,
        location: str | None = None,
        middlewares: list[BaseMiddleware] | None = None,
    ) -> None:

        # Client Params
        self.api_key = api_key
        self.vertexai = vertexai
        self.project = project
        self.location = location
        self.enterprise = enterprise
        self.credentials = credentials

        # Model Params
        self.model = model
        self.temperature = temperature
        self.reasoning = reasoning
        self.top_p = top_p
        self.max_output_tokens = max_output_tokens
        self.middlewares = middlewares or []

    @property
    def provider(self) -> str:
        return "ChatGemini"

    @property
    def name(self) -> str:
        return self.model

    def _get_client_params(self) -> dict[str, Any]:
        params = {
            "api_key": self.api_key,
            "vertexai": self.vertexai,
            "project": self.project,
            "location": self.location,
            "enterprise": self.enterprise,
            "credentials": self.credentials,
        }
        return {key: value for key, value in params.items() if value is not None}

    @staticmethod
    def _normalize_contents(messages: ChatInput) -> tuple[list[dict[str, Any]], str | None]:
        """Returns (contents, system_instruction) - Gemini takes system text out of band."""
        if isinstance(messages, str):
            return [{"role": "user", "parts": [{"text": messages}]}], None

        system_parts: list[str] = []
        contents: list[dict[str, Any]] = []
        for message in messages:
            if isinstance(message, Message):
                if message.role == "system":
                    if message.content:
                        system_parts.append(message.content)
                    continue
                if message.role == "tool":
                    contents.append({
                        "role": "user",
                        "parts": [{
                            "function_response": {
                                "name": message.name or "",
                                "response": {"output": message.content or ""},
                            }
                        }],
                    })
                    continue
                if message.tool_calls:
                    parts: list[dict[str, Any]] = []
                    if message.content:
                        parts.append({"text": message.content})
                    for call in message.tool_calls:
                        parts.append({"function_call": {"name": call.name, "args": call.arguments}})
                    contents.append({"role": "model", "parts": parts})
                    continue
                role = "model" if message.role == "assistant" else "user"
                contents.append({"role": role, "parts": [{"text": message.content or ""}]})
            else:
                role = message.get("role", "user")
                if role == "system":
                    system_parts.append(str(message.get("content", "")))
                    continue
                role = "model" if role == "assistant" else "user"
                contents.append({"role": role, "parts": [{"text": message.get("content", "")}]})
        return contents, ("\n".join(system_parts) if system_parts else None)

    @staticmethod
    def _to_gemini_tools(tools: list[dict[str, Any]]) -> list[types.Tool]:
        declarations = [
            types.FunctionDeclaration(
                name=meta["name"],
                description=meta.get("description", ""),
                parameters=meta.get("parameters", {}),
            )
            for meta in tools
        ]
        return [types.Tool(function_declarations=declarations)]

    def _get_config(
        self,
        output_format: type[T] | None = None,
        system_instruction: str | None = None,
        tools: list[types.Tool] | None = None,
        **overrides: Any,
    ) -> types.GenerateContentConfig:
        config_kwargs: dict[str, Any] = {}

        if self.temperature is not None:
            config_kwargs["temperature"] = self.temperature
        if self.top_p is not None:
            config_kwargs["top_p"] = self.top_p
        if self.max_output_tokens is not None:
            config_kwargs["max_output_tokens"] = self.max_output_tokens
        if system_instruction is not None:
            config_kwargs["system_instruction"] = system_instruction
        if tools is not None:
            config_kwargs["tools"] = tools

        # Configure reasoning / thinking tokens
        if self.reasoning is not None:
            if isinstance(self.reasoning, dict):
                budget = self.reasoning.get("budget")
                thinking_kwargs = {}
                if budget is not None:
                    thinking_kwargs["thinking_budget"] = budget
                config_kwargs["thinking_config"] = types.ThinkingConfig(**thinking_kwargs)
            elif isinstance(self.reasoning, types.ThinkingConfig):
                config_kwargs["thinking_config"] = self.reasoning

        if output_format is not None:
            config_kwargs["response_mime_type"] = "application/json"
            config_kwargs["response_schema"] = output_format

        config_kwargs.update(overrides)
        return types.GenerateContentConfig(**config_kwargs)

    def get_client(self) -> genai.Client:
        return genai.Client(**self._get_client_params())

    def _error_boundary(self):
        return normalize_error(
            model=self.name,
            rate_limit_exc=Exception,
            connection_exc=Exception,
            status_exc=Exception,
        )

    @overload
    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: None = None,
        tools: None = None,
        **kwargs: Any,
    ) -> str: ...

    @overload
    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: type[T],
        tools: None = None,
        **kwargs: Any,
    ) -> T: ...

    @overload
    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: None = None,
        *,
        tools: list[dict[str, Any]],
        **kwargs: Any,
    ) -> ChatResponse: ...

    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> T | str | ChatResponse:
        self._validate_tools_and_output_format(tools, output_format)

        async with self._run_middlewares("ainvoke", messages, kwargs) as ctx:
            async with self._error_boundary():
                client = self.get_client()
                contents, system_instruction = self._normalize_contents(ctx.messages)
                gemini_tools = self._to_gemini_tools(tools) if tools is not None else None
                config = self._get_config(
                    output_format=output_format,
                    system_instruction=system_instruction,
                    tools=gemini_tools,
                    **kwargs,
                )

                response = await client.aio.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=config,
                )

                if tools is not None:
                    parts = []
                    candidates = getattr(response, "candidates", None) or []
                    if candidates and candidates[0].content and candidates[0].content.parts:
                        parts = candidates[0].content.parts

                    tool_calls = []
                    text_chunks = []
                    for i, part in enumerate(parts):
                        function_call = getattr(part, "function_call", None)
                        if function_call is not None:
                            tool_calls.append(ToolCall(
                                id=f"call_{i}",
                                name=function_call.name,
                                arguments=dict(function_call.args or {}),
                            ))
                        elif getattr(part, "text", None):
                            text_chunks.append(part.text)

                    finish_reason = getattr(candidates[0], "finish_reason", None) if candidates else None
                    if tool_calls:
                        stop_reason = "tool_use"
                    elif str(finish_reason) == "MAX_TOKENS":
                        stop_reason = "max_tokens"
                    else:
                        stop_reason = "end_turn"

                    ctx.result = ChatResponse(
                        content="".join(text_chunks) or None,
                        tool_calls=tool_calls,
                        stop_reason=stop_reason,
                    )
                    return ctx.result

                if output_format is not None:
                    result = output_format.model_validate_json(response.text)
                    ctx.result = result
                    return result

                ctx.result = response.text
                return response.text

    async def astream(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str | T | ChatResponse]:
        self._validate_tools_and_output_format(tools, output_format)

        async with self._run_middlewares("astream", messages, kwargs) as ctx:
            async with self._error_boundary():
                client = self.get_client()
                contents, system_instruction = self._normalize_contents(ctx.messages)
                gemini_tools = self._to_gemini_tools(tools) if tools is not None else None
                config = self._get_config(
                    output_format=output_format,
                    system_instruction=system_instruction,
                    tools=gemini_tools,
                    **kwargs,
                )

                chunks: list[str] = []
                tool_calls: list[ToolCall] = []
                finish_reason = None
                thinking = False

                async for chunk in await client.aio.models.generate_content_stream(
                    model=self.model,
                    contents=contents,
                    config=config,
                ):
                    candidates = getattr(chunk, "candidates", None) or []
                    if candidates:
                        finish_reason = getattr(candidates[0], "finish_reason", finish_reason)

                    if candidates and candidates[0].content and candidates[0].content.parts:
                        for part in candidates[0].content.parts:
                            function_call = getattr(part, "function_call", None)
                            if function_call is not None:
                                tool_calls.append(ToolCall(
                                    id=f"call_{len(tool_calls)}",
                                    name=function_call.name,
                                    arguments=dict(function_call.args or {}),
                                ))
                            elif getattr(part, "thought", False) and part.text:
                                if not thinking:
                                    thinking = True
                                    yield "<thinking>\n"
                                yield part.text

                            elif part.text and not getattr(part, "thought", False):
                                if thinking:
                                    thinking = False
                                    yield "\n</thinking>\n\n"
                                chunks.append(part.text)
                                yield part.text

                    elif chunk.text:
                        if thinking:
                            thinking = False
                            yield "\n</thinking>\n\n"
                        chunks.append(chunk.text)
                        yield chunk.text

                if thinking:
                    yield "\n</thinking>\n\n"

                if tools is not None:
                    if tool_calls:
                        stop_reason = "tool_use"
                    elif str(finish_reason) == "MAX_TOKENS":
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

                full_response = "".join(chunks)
                if output_format is not None:
                    parsed = output_format.model_validate_json(full_response)
                    ctx.result = parsed
                    yield parsed
                    return

                ctx.result = full_response


if __name__ == "__main__":
    import asyncio

    class TestResponse(BaseModel):
        message: str
        confidence: float

    async def main():
        chat_model = ChatGemini(
            model="gemini-3.5-flash",
            reasoning={"budget": 2048},
        )
        messages = "How many 'r's are in the word 'strawberry'? Think step by step before answering."
        async for chunk in chat_model.astream(messages):
            print(chunk, end="", flush=True)

    asyncio.run(main())