import settings
from typing import Any, TypeVar, overload
from collections.abc import AsyncIterator

from pydantic import BaseModel
from openai import (
    APIConnectionError,
    APIStatusError,
    AsyncOpenAI,
    RateLimitError,
)

from openai.types.shared.chat_model import ChatModel
from openai.types.shared_params.reasoning import Reasoning

from autopilot.llm.base import BaseChatModel, ChatInput
from autopilot.llm.error import normalize_error
from autopilot.middleware.base import BaseMiddleware


T = TypeVar("T", bound=BaseModel)


class ChatOpenAI(BaseChatModel):

    def __init__(
        self,
        model: ChatModel,
        temperature: float | None = 0.2,
        reasoning: Reasoning | None = None,
        top_p: float | None = None,
        api_key: str = settings.openai_api_key,
        organization: str | None = None,
        project: str | None = None,
        base_url: str | None = None,
        timeout: float | None = None,
        max_retries: int = 3,
        max_output_tokens: int | None = None,
        middlewares: list[BaseMiddleware] | None = None,
    ) -> None:
        super().__init__(
            model=model,
            temperature=temperature,
            reasoning=reasoning,
            top_p=top_p,
            api_key=api_key,
            organization=organization,
            project=project,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            max_output_tokens=max_output_tokens,
            middlewares=middlewares,
        )

    @property
    def provider(self) -> str:
        return "openai"

    @property
    def name(self) -> str:
        return self.model

    def _get_client_params(self) -> dict[str, Any]:
        params = {
            "api_key": self.api_key,
            "organization": self.organization,
            "project": self.project,
            "base_url": self.base_url,
            "timeout": self.timeout,
            "max_retries": self.max_retries,
        }
        return {key: value for key, value in params.items() if value is not None}

    def _get_model_params(self, **overrides: Any) -> dict[str, Any]:
        params: dict[str, Any] = {
            "model": self.model,
            "top_p": self.top_p,
            "max_output_tokens": self.max_output_tokens,
        }
        params = {key: value for key, value in params.items() if value is not None}
        params.update(overrides)
        return params

    def get_client(self) -> AsyncOpenAI:
        return AsyncOpenAI(**self._get_client_params())

    def _error_boundary(self):
        return normalize_error(
            model=self.name,
            rate_limit_exc=RateLimitError,
            connection_exc=APIConnectionError,
            status_exc=APIStatusError,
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
                params = self._get_model_params(**kwargs)

                if output_format is None:
                    response = await client.responses.create(input=messages, **params)
                    ctx.result = response.output_text
                    return ctx.result

                response = await client.responses.parse(
                    input=messages,
                    text_format=output_format,
                    **params,
                )

                ctx.result = response.output_parsed
                return ctx.result

    async def astream(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str | T]:

        async with self._run_middlewares("astream", messages, kwargs) as ctx:
            async with self._error_boundary():
                client = self.get_client()
                params = self._get_model_params(**kwargs)

                if output_format is not None:
                    params["text_format"] = output_format

                chunks: list[str] = []
                async with client.responses.stream(input=messages, **params) as stream:
                    thinking = False
                    async for event in stream:
                        if event.type == "response.reasoning_summary_text.delta":
                            if not thinking:
                                thinking = True
                                yield "<thinking>\n"
                            yield event.delta

                        elif event.type == "response.output_text.delta":
                            if thinking:
                                thinking = False
                                yield "\n</thinking>\n\n"
                            chunks.append(event.delta)
                            yield event.delta

                        elif event.type == "response.refusal.delta":
                            if thinking:
                                thinking = False
                                yield "\n</thinking>\n\n"
                            yield event.delta

                    if thinking:
                        yield "\n</thinking>\n\n"

                    if output_format is not None:
                        final_response = await stream.get_final_response()
                        parsed = getattr(final_response, "output_parsed", None)
                        if parsed is not None:
                            ctx.result = parsed
                            yield parsed
                            return

                ctx.result = "".join(chunks)


if __name__ == "__main__":
    import asyncio
    from autopilot.middleware.logging import LoggingMiddleware
    from autopilot.middleware.metrics import MetricsMiddleware
    from autopilot.middleware.tracing import TracingMiddleware


    class TestResponse(BaseModel):
        message: str
        confidence: float

    async def main():
        chat_model = ChatOpenAI(
            model="gpt-5.1",
            reasoning={
                "effort": "medium",
                "summary": "concise",
            },
            middlewares=[
                LoggingMiddleware(),
                MetricsMiddleware(),
                TracingMiddleware()
            ]
        )
        messages = "explain markov chain in 50 words"
        async for chunk in chat_model.astream(
            messages,
            output_format=TestResponse,
        ):
            if isinstance(chunk, str):
                print(chunk, end="", flush=True)

    asyncio.run(main())