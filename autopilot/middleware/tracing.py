import settings
from langfuse import Langfuse
from autopilot.middleware.base import (
    BaseMiddleware,
    MiddlewareContext,
)


TRACE_CONFIG = {
    "public_key": settings.langfuse_public_key,
    "secret_key": settings.langfuse_secret_key,
    "host": settings.langfuse_host,
}

langfuse = Langfuse(**TRACE_CONFIG)

class TracingMiddleware(BaseMiddleware):

    async def on_start(self, ctx: MiddlewareContext) -> None:
        observation = langfuse.start_observation(
            name=f"{ctx.provider}.{ctx.method}",
            as_type="generation",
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
            observation.update(
                output=ctx.result,
            )
        observation.end()