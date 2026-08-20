import settings
from collections.abc import AsyncIterator
from typing import Any, TypeVar, overload

from pydantic import BaseModel
from google import genai
from google.genai import types

from autopilot.llm.base import BaseChatModel, ChatInput, Message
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

    def _get_config(self, output_format: type[T] | None = None, **overrides: Any) -> types.GenerateContentConfig:
        config_kwargs: dict[str, Any] = {}

        if self.temperature is not None:
            config_kwargs["temperature"] = self.temperature
        if self.top_p is not None:
            config_kwargs["top_p"] = self.top_p
        if self.max_output_tokens is not None:
            config_kwargs["max_output_tokens"] = self.max_output_tokens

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
        **kwargs: Any,
    ) -> str: ...

    @overload
    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: type[T],
        **kwargs: Any,
    ) -> T: ...

    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        **kwargs: Any,
    ) -> T | str:
        async with self._run_middlewares("ainvoke", messages, kwargs) as ctx:
            async with self._error_boundary():
                client = self.get_client()
                config = self._get_config(output_format=output_format, **kwargs)

                response = await client.aio.models.generate_content(
                    model=self.model,
                    contents=messages,
                    config=config,
                )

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
        **kwargs: Any,
    ) -> AsyncIterator[str | T]:

        async with self._run_middlewares("astream", messages, kwargs) as ctx:
            async with self._error_boundary():
                client = self.get_client()
                config = self._get_config(output_format=output_format, **kwargs)

                chunks: list[str] = []
                thinking = False

                async for chunk in await client.aio.models.generate_content_stream(
                    model=self.model,
                    contents=messages,
                    config=config,
                ):
                    if chunk.candidates and chunk.candidates[0].content and chunk.candidates[0].content.parts:
                        for part in chunk.candidates[0].content.parts:
                            # Wrap thinking stream in <thinking>...</thinking>
                            if getattr(part, "thought", False) and part.text:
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