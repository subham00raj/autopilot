from langfuse import Langfuse

from autopilot import config
from autopilot.middleware.base import (
    BaseMiddleware,
    MiddlewareContext,
)


_langfuse: Langfuse | None = None


def _get_client() -> Langfuse:
    global _langfuse
    if _langfuse is None:
        _langfuse = Langfuse(
            public_key=config.langfuse_public_key,
            secret_key=config.langfuse_secret_key,
            host=config.langfuse_host,
        )
    return _langfuse


class TracingMiddleware(BaseMiddleware):
    async def on_start(self, ctx: MiddlewareContext) -> None:
        if not config.tracing_enabled:
            return
        observation = _get_client().start_observation(
            name=ctx.provider,
            as_type='generation',
            input=ctx.messages,
            model=ctx.model,
            metadata={
                "provider": ctx.provider,
                "method": ctx.method,
            },
        )
        ctx.state["observation"] = observation

    async def on_end(self, ctx: MiddlewareContext) -> None:
        observation = ctx.state.get("observation")
        if observation is None:
            return
        if ctx.error is not None:
            observation.update(
                level="ERROR",
                status_message=str(ctx.error),
            )
        else:
            observation.update(output=ctx.result)
        observation.end()