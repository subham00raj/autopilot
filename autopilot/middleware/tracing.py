import settings
from langfuse import Langfuse
from typing import Literal, Union

from langfuse._client.constants import (
    ObservationTypeGenerationLike,
    ObservationTypeSpanLike,
)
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

# For adding context to langfuse span read:
# https://langfuse.com/docs/observability/features/observation-types

ObservationTypeGenerationLike = Literal[
    "generation",
    "embedding",
]

ObservationTypeSpanLike = Literal[
    "span",
    "agent",
    "tool",
    "chain",
    "retriever",
    "evaluator",
    "guardrail",
]

ObservationType = Union[
    ObservationTypeGenerationLike,
    ObservationTypeSpanLike,
]

class TracingMiddleware(BaseMiddleware):

    def __init__(self, as_type: ObservationType = "generation"):
        self.as_type = as_type

    async def on_start(self, ctx: MiddlewareContext) -> None:
        observation = langfuse.start_observation(
            name=ctx.provider,
            as_type=self.as_type,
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