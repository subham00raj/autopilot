from autopilot.logger import get_logger
from autopilot.middleware.base import (
    BaseMiddleware,
    MiddlewareContext,
)

logger = get_logger(__name__)

class LoggingMiddleware(BaseMiddleware):

    async def on_start(self, ctx: MiddlewareContext) -> None:
        logger.info("[%s:%s] %s started", ctx.provider, ctx.model, ctx.method)

    async def on_end(self, ctx: MiddlewareContext) -> None:
        if ctx.error is not None:
            logger.error(
                "[%s:%s] %s failed: %s", ctx.provider, ctx.model, ctx.method, ctx.error
            )
        else:
            logger.info("[%s:%s] %s finished", ctx.provider, ctx.model, ctx.method)
