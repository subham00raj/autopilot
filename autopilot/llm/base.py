from contextlib import AsyncExitStack, asynccontextmanager
from collections.abc import AsyncGenerator, AsyncIterator
from typing import Any, Literal, TypeVar, overload
from pydantic import BaseModel
from autopilot.middleware.base import BaseMiddleware, MiddlewareContext

T = TypeVar("T", bound=BaseModel)


class Message(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str


ChatInput = str | list[Message]


class BaseChatModel:
    def __init__(
        self,
        model: str,
        temperature: float | None = 0.2,
        reasoning: Any | None = None,
        top_p: float | None = None, 
        api_key: str | None = None,
        organization: str | None = None,
        project: str | None = None,
        base_url: str | None = None,
        timeout: float | None = None,
        max_retries: int = 3,
        max_output_tokens: int | None = None,
        middlewares: list[BaseMiddleware] | None = None,
    ) -> None:
        self.model = model
        self.temperature = temperature
        self.reasoning = reasoning
        self.top_p = top_p
        self.max_output_tokens = max_output_tokens

        self.api_key = api_key
        self.organization = organization
        self.project = project
        self.base_url = base_url
        self.timeout = timeout
        self.max_retries = max_retries
        self.middlewares = middlewares or []

        if self.api_key is None:
            raise ValueError("API key must be provided.")

    def _error_boundary(self):
        raise NotImplementedError

    @asynccontextmanager
    async def _run_middlewares(
        self,
        method: str,
        messages: "ChatInput",
        params: dict[str, Any],
    ) -> AsyncGenerator[MiddlewareContext, None]:
        """Runs `ainvoke`/`astream` through the configured middleware stack."""
        ctx = MiddlewareContext(
            provider=self.provider,
            model=self.model,
            method=method,
            messages=messages,
            params=params,
        )
        async with AsyncExitStack() as stack:
            for middleware in self.middlewares:
                await stack.enter_async_context(middleware(ctx))
            yield ctx

    @property
    def provider(self) -> str:
        """Return the model provider name."""
        return "base"

    @property
    def name(self) -> str:
        return self.model

    @property
    def model_name(self) -> str:
        return self.model

    @overload
    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: None = None,
        **kwargs: Any,
    ) -> str:
        ...

    @overload
    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: type[T],
        **kwargs: Any,
    ) -> T:
        ...

    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        **kwargs: Any,
    ) -> T | str:
        raise NotImplementedError

    async def astream(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        raise NotImplementedError
