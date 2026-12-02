import asyncio

from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from collections.abc import AsyncGenerator, AsyncIterator, Generator, Iterator
from typing import Any, Literal, TypeVar, overload
from pydantic import BaseModel
from autopilot.middleware.base import BaseMiddleware, MiddlewareContext

T = TypeVar("T", bound=BaseModel)


from autopilot.llm.message import AssistantMessage, ChatInput, ChatMessage as Message
from autopilot.llm.tools import ToolLike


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
        tools: list[ToolLike] | None = None,
        **kwargs: Any,
    ) -> AssistantMessage:
        ...

    @overload
    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: type[T],
        tools: list[ToolLike] | None = None,
        **kwargs: Any,
    ) -> T:
        ...

    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        tools: list[ToolLike] | None = None,
        **kwargs: Any,
    ) -> T | AssistantMessage:
        raise NotImplementedError

    async def astream(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        tools: list[ToolLike] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        raise NotImplementedError

    @overload
    def invoke(
        self,
        messages: ChatInput,
        output_format: None = None,
        tools: list[ToolLike] | None = None,
        **kwargs: Any,
    ) -> AssistantMessage:
        ...

    @overload
    def invoke(
        self,
        messages: ChatInput,
        output_format: type[T],
        tools: list[ToolLike] | None = None,
        **kwargs: Any,
    ) -> T:
        ...

    def invoke(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        tools: list[ToolLike] | None = None,
        **kwargs: Any,
    ) -> T | AssistantMessage:
        """Sync counterpart of `ainvoke`."""
        raise NotImplementedError

    def stream(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        tools: list[ToolLike] | None = None,
        **kwargs: Any,
    ) -> Iterator[str]:
        """Sync counterpart of `astream`."""
        raise NotImplementedError

    def _error_boundary(self):
        """Async context manager mapping provider SDK errors to `ModelError`."""
        raise NotImplementedError

    def _error_boundary_sync(self):
        """Sync counterpart of `_error_boundary`, used by `invoke`/`stream`."""
        raise NotImplementedError

    @asynccontextmanager
    async def _run_amiddlewares(
        self,
        method: str,
        messages: "ChatInput",
        params: dict[str, Any],
    ) -> AsyncGenerator[MiddlewareContext, None]:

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

    @contextmanager
    def _run_middlewares_sync(
        self,
        method: str,
        messages: "ChatInput",
        params: dict[str, Any],
    ) -> Generator[MiddlewareContext, None, None]:
        """Sync counterpart of `_run_amiddlewares`.

        Middleware hooks are async-only (see `BaseMiddleware`), so each
        hook is driven through `asyncio.run` here rather than entering
        `middleware(ctx)` as a context manager (it only implements
        `__aenter__`/`__aexit__`, not the sync protocol).
        """
        if self.middlewares:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                pass
            else:
                raise RuntimeError(
                    "Sync invoke()/stream() with middlewares configured cannot "
                    "be called from inside a running event loop (middleware "
                    "hooks are async-only). Use ainvoke()/astream() instead."
                )

        ctx = MiddlewareContext(
            provider=self.provider,
            model=self.model,
            method=method,
            messages=messages,
            params=params,
        )
        for middleware in self.middlewares:
            asyncio.run(middleware.on_start(ctx))
        try:
            yield ctx
        except Exception as e:
            ctx.error = e
            raise
        finally:
            for middleware in reversed(self.middlewares):
                asyncio.run(middleware.on_end(ctx))