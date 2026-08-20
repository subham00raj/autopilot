import settings
from collections.abc import AsyncIterator
from typing import Any, TypeVar, overload

from pydantic import BaseModel

from autopilot.llm.error import normalize_error
from autopilot.middleware.base import BaseMiddleware
from autopilot.llm.base import BaseChatModel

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

    def _normalize_messages(self, messages: str | list[dict[str, Any]]) -> list[dict[str, str]]:
        if isinstance(messages, str):
            return [{"role": "user", "content": messages}]

        normalized: list[dict[str, str]] = []
        for message in messages:
            role = message.get("role", "user")
            content = message.get("content", "")
            normalized.append({"role": str(role), "content": str(content)})
        return normalized

    @overload
    async def ainvoke(
        self,
        messages: str | list[dict[str, Any]],
        output_format: None = None,
        **kwargs: Any,
    ) -> str: ...

    @overload
    async def ainvoke(
        self,
        messages: str | list[dict[str, Any]],
        output_format: type[T],
        **kwargs: Any,
    ) -> T: ...

    async def ainvoke(
        self,
        messages: str | list[dict[str, Any]],
        output_format: type[T] | None = None,
        **kwargs: Any,
    ) -> T | str:
        async with self._run_middlewares("ainvoke", messages, kwargs) as ctx:
            async with self._error_boundary():
                client = self.get_client()
                payload = self._normalize_messages(messages)
                params: dict[str, Any] = {
                    "model": self.model,
                    "messages": payload,
                    "max_tokens": self.max_output_tokens or 2048,
                    "temperature": self.temperature,
                    "top_p": self.top_p,
                }
                params.update(kwargs)

                response = await client.messages.create(**params)

                text = "".join(
                    block.text
                    for block in getattr(response, "content", [])
                    if getattr(block, "type", None) == "text"
                )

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
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        async with self._run_middlewares("astream", messages, kwargs) as ctx:
            async with self._error_boundary():
                client = self.get_client()
                payload = self._normalize_messages(messages)
                params: dict[str, Any] = {
                    "model": self.model,
                    "messages": payload,
                    "max_tokens": self.max_output_tokens or 2048,
                    "temperature": self.temperature,
                    "top_p": self.top_p,
                }
                params.update(kwargs)

                chunks: list[str] = []
                async with client.messages.stream(**params) as stream:
                    async for event in stream:
                        if getattr(event, "type", None) == "content_block_delta":
                            delta = getattr(event, "delta", None)
                            if delta is not None and getattr(delta, "text", None):
                                chunks.append(delta.text)
                                yield delta.text

                ctx.result = "".join(chunks)
