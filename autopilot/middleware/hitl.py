import inspect
from typing import Any, Awaitable, Callable

from logger import get_logger
from autopilot.middleware.base import (
    BaseMiddleware,
    MiddlewareContext,
)

logger = get_logger(__name__)

ApprovalCallback = Callable[[str, dict[str, Any], MiddlewareContext], "bool | Awaitable[bool]"]
ToolFilter = Callable[[str, dict[str, Any]], bool]


def _default_approval_callback(
    name: str,
    args: dict[str, Any],
    ctx: MiddlewareContext
) -> bool:
    """Blocks on stdin, asking the operator to approve/reject a single tool call."""
    reply = input(
        f"\n[HITL] [{ctx.provider}:{ctx.model}] wants to call '{name}' "
        f"with args={args} - approve? [y/N]: "
    )
    return reply.strip().lower() in ("y", "yes")


class HumanInTheLoopMiddleware(BaseMiddleware):
    """
    Gates individual tool calls behind human approval, without blocking the
    call that produced them.

    Unlike a middleware that stops the whole request up front, this one
    registers an approval hook (`ctx.state["hitl_approve"]`) that the chat
    model calls *after* the model has decided to invoke a tool - so the
    model's reasoning/"thinking" and the proposed tool call are still
    surfaced before a human is asked to weigh in. If the reviewer rejects
    the call, the tool is not executed; instead the model is told the call
    was denied and gets to produce a normal response around that fact
    (it is never hard-failed).

    `tool_filter(name, args)` narrows which tool calls actually need a
    human in the loop (defaults to requiring approval for every tool call).
    `approval_callback(name, args, ctx)` collects the actual decision and
    may be sync or async, so it can be wired up to a UI/Slack prompt
    instead of stdin.
    """

    def __init__(
        self,
        approval_callback: ApprovalCallback | None = None,
        tool_filter: ToolFilter | None = None,
    ) -> None:

        self.approval_callback = approval_callback or _default_approval_callback
        self.tool_filter = tool_filter


    async def approve(
        self,
        name: str,
        args: dict[str, Any],
        ctx: MiddlewareContext
    ) -> bool:

        if self.tool_filter is not None and not self.tool_filter(name, args):
            return True

        logger.info(
            "[%s:%s] tool call '%s' awaiting human approval", ctx.provider, ctx.model, name
        )
        decision = self.approval_callback(name, args, ctx)
        if inspect.isawaitable(decision):
            decision = await decision
        decision = bool(decision)

        if decision:
            logger.info("[%s:%s] tool call '%s' approved", ctx.provider, ctx.model, name)
        else:
            logger.warning(
                "[%s:%s] tool call '%s' rejected by reviewer", ctx.provider, ctx.model, name
            )
        return decision


    async def on_start(self, ctx: MiddlewareContext) -> None:
        ctx.state["hitl_approve"] = lambda name, args: self.approve(name, args, ctx)


    async def on_end(self, ctx: MiddlewareContext) -> None:
        if ctx.error is not None:
            logger.error(
                "[%s:%s] %s failed: %s", ctx.provider, ctx.model, ctx.method, ctx.error
            )
        else:
            logger.info("[%s:%s] %s finished", ctx.provider, ctx.model, ctx.method)
