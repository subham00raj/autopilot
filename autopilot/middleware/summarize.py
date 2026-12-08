import time
from autopilot.logger import get_logger
from autopilot.middleware.base import (
    BaseMiddleware,
    MiddlewareContext,
)

logger = get_logger(__name__)

class SummarizationMiddleware(BaseMiddleware):
    """Records call latency and success/failure counts per model."""

    def __init__(self) -> None:
        self.call_count: dict[str, int] = {}
        self.error_count: dict[str, int] = {}
        self.total_latency: dict[str, float] = {}

    async def on_start(self, ctx: MiddlewareContext) -> None:
        ctx.state["start_time"] = time.monotonic()

    async def on_end(self, ctx: MiddlewareContext) -> None:
        key = f"{ctx.provider}:{ctx.model}"
        elapsed = time.monotonic() - ctx.state.get("start_time", time.monotonic())
        self.call_count[key] = self.call_count.get(key, 0) + 1
        self.total_latency[key] = self.total_latency.get(key, 0.0) + elapsed
        if ctx.error is not None:
            self.error_count[key] = self.error_count.get(key, 0) + 1
        logger.info("[%s] %s took %.3fs", key, ctx.method, elapsed)
