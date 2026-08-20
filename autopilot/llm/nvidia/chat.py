import settings
from typing import Any, TypeVar, overload
from collections.abc import AsyncIterator

from openai import APIConnectionError, APIStatusError, AsyncOpenAI, RateLimitError
from pydantic import BaseModel

from autopilot.llm.base import BaseChatModel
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

    def _normalize_messages(self, messages: list[dict[str, Any]] | str) -> list[dict[str, Any]]:
        if isinstance(messages, str):
            return [{"role": "user", "content": messages}]
        return messages

    @overload
    async def ainvoke(
        self,
        messages: list[dict[str, Any]] | str,
        output_format: None = None,
        **kwargs: Any,
    ) -> str: ...

    @overload
    async def ainvoke(
        self,
        messages: list[dict[str, Any]] | str,
        output_format: type[T],
        **kwargs: Any,
    ) -> T: ...

    async def ainvoke(
        self,
        messages: list[dict[str, Any]] | str,
        output_format: type[T] | None = None,
        **kwargs: Any,
    ) -> T | str:

        async with self._run_middlewares("ainvoke", messages, kwargs) as ctx:
            async with self._error_boundary():
                client = self.get_client()
                params = self._get_chat_params(**kwargs)
                payload_messages = self._normalize_messages(messages)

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
        **kwargs: Any,
    ) -> AsyncIterator[str]:

        async with self._run_middlewares("astream", messages, kwargs) as ctx:
            async with self._error_boundary():
                client = self.get_client()
                params = self._get_chat_params(**kwargs)
                payload_messages = self._normalize_messages(messages)

                if output_format is None:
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
                thinking = False
                async for chunk in stream:
                    if not chunk.choices:
                        continue

                    delta = chunk.choices[0].delta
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

