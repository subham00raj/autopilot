from typing import List

from logger import get_logger
from autopilot.llm.base import BaseChatModel, Message
from autopilot.middleware.base import BaseMiddleware, MiddlewareContext

logger = get_logger(__name__)

DEFAULT_SUMMARY_PROMPT = (
    "Summarize the conversation below into a compact, neutral, third-person "
    "account. Preserve concrete facts, decisions, tool results, and any "
    "unresolved tasks a later turn might still need - drop pleasantries and "
    "reasoning that didn't lead anywhere."
)


class SummarizeMiddleware(BaseMiddleware):
    """
    Keeps a single request's message list within budget by collapsing older
    turns into one summary message once the history grows past `max_messages`.

    Runs in `on_start`, before the provider builds its request, and rewrites
    `ctx.messages` in place: every `system`-role message is kept verbatim (there
    are usually few, and they carry the agent's operating instructions), the
    oldest non-system messages beyond `keep_last` are summarized by `model`
    into one new system-role message, and the most recent `keep_last` messages
    are kept as-is so short-term context (an in-flight tool round-trip, the
    latest user turn) isn't disturbed.

    This only compacts the *outgoing payload* for the call it wraps - it does
    not mutate whatever list the caller is accumulating (e.g. an agent's own
    `AgentState.messages`), since `ctx.messages` is rebound to a new list
    rather than edited in place, and `ctx` itself isn't exposed back to the
    caller once the call returns. A caller that keeps appending to its own
    growing history will therefore re-summarize overlapping content on each
    subsequent call - bounded per-request cost, not a persisted compaction.
    A caller that wants the latter should manage summarization at the state
    layer instead (e.g. periodically collapsing `AgentState.messages` itself).
    """

    def __init__(
        self,
        model: BaseChatModel,
        max_messages: int = 20,
        keep_last: int = 6,
        summary_prompt: str = DEFAULT_SUMMARY_PROMPT,
    ) -> None:
        if keep_last < 1:
            raise ValueError("keep_last must be at least 1")
        self.model = model
        self.max_messages = max_messages
        self.keep_last = keep_last
        self.summary_prompt = summary_prompt

    @staticmethod
    def _render(messages: List[Message]) -> str:
        lines = []
        for message in messages:
            if message.tool_calls:
                calls = ", ".join(f"{call.name}({call.arguments})" for call in message.tool_calls)
                lines.append(f"{message.role}: called {calls}")
            elif message.role == "tool":
                lines.append(f"tool result ({message.name}): {message.content}")
            else:
                lines.append(f"{message.role}: {message.content}")
        return "\n".join(lines)

    async def on_start(self, ctx: MiddlewareContext) -> None:
        messages = ctx.messages
        if not isinstance(messages, list) or not messages or not isinstance(messages[0], Message):
            return  # plain str / raw-dict input - nothing structured enough to summarize

        system_messages = [m for m in messages if m.role == "system"]
        rest = [m for m in messages if m.role != "system"]

        if len(rest) <= self.max_messages:
            return

        to_summarize, recent = rest[: -self.keep_last], rest[-self.keep_last :]
        if not to_summarize:
            return

        transcript = self._render(to_summarize)
        summary_text = await self.model.ainvoke(
            [
                Message(role="system", content=self.summary_prompt),
                Message(role="user", content=transcript),
            ]
        )

        logger.info(
            "[%s:%s] summarized %d message(s) down to 1 summary message",
            ctx.provider, ctx.model, len(to_summarize),
        )
        summary_message = Message(
            role="system", content=f"Summary of earlier conversation:\n{summary_text}"
        )
        ctx.messages = [*system_messages, summary_message, *recent]
        ctx.state["summarized"] = True
