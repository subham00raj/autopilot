from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator
from typing import Any


class MiddlewareContext:
    def __init__(
        self,
        provider: str,
        model: str,
        method: str,
        messages: Any,
        params: dict[str, Any],
    ) -> None:
        self.provider = provider
        self.model = model
        self.method = method
        self.messages = messages
        self.params = params
        self.result: Any = None
        self.error: Exception | None = None
        self.state: dict[str, Any] = {}


class BaseMiddleware:

    async def on_start(self, ctx: MiddlewareContext) -> None:
        pass

    async def on_end(self, ctx: MiddlewareContext) -> None:
        pass

    @asynccontextmanager
    async def __call__(self, ctx: MiddlewareContext) -> AsyncGenerator[None, None]:
        await self.on_start(ctx)
        try:
            yield
        except Exception as e:
            ctx.error = e
            raise
        finally:
            await self.on_end(ctx)
