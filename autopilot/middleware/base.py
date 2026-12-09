from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator
from datetime import datetime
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
        # Filled in by the model wrapper once the provider has answered.
        # `usage` holds disjoint token counts: input, output, total, and when
        # non-zero input_cached_tokens, input_cache_write_tokens and
        # output_reasoning_tokens (input/output exclude those).
        self.usage: dict[str, Any] | None = None
        # The exact model version that served the call, e.g. a dated snapshot.
        self.response_model: str | None = None
        # When the first output (text, reasoning or tool-call delta) arrived.
        # Only set for streaming calls.
        self.completion_start_time: datetime | None = None
        # Sampling/reasoning settings actually sent (temperature, reasoning, ...).
        self.model_parameters: dict[str, Any] | None = None
        # Names of the tools offered to the model on this call.
        self.tool_names: list[str] | None = None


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
