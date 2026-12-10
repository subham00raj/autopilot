"""Running summaries of long conversations.

Every message stays in the memory backend (the UI shows the full chat, and
edit/regenerate cut it by turn). What changes is what the model sees: a
summary of the older messages plus the newer messages word for word.

After a turn, when the messages not yet summarized grow past ``trigger_chars``
or ``trigger_messages``, the older whole turns are folded into the summary in
the background, keeping roughly the last ``keep_chars`` verbatim. The next
turn then starts from the new summary. Nothing waits on it: if a turn starts
before the summary is ready, it uses the previous one.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from autopilot.llm.base import BaseChatModel
from autopilot.llm.message import (
    AssistantMessage,
    ChatMessage,
    SystemMessage,
    ToolMessage,
    UserMessage,
)
from autopilot.logger import get_logger
from autopilot.memory.backend import MemoryBackend, StoredMessage
from autopilot.memory.serialization import message_to_dict

logger = get_logger(__name__)

SUMMARY_PROMPT = """\
You maintain the memory of a conversation between a user and Autopilot, an \
assistant that works with the user's data through tools. You get the current \
summary (if any) and the next part of the conversation. Write the new summary: \
the old one updated with the new part, as one self-contained text.

Keep everything needed to continue the conversation correctly:
- What the user is trying to do, their decisions and preferences.
- Every item the conversation works with (surveys, dashboards, collectors, \
files...): its name and its exact id when one appeared.
- Key facts and numbers from tool results, with what they refer to.
- What was done (created, changed, deleted, sent) and what is still pending or \
was promised.
- Open questions and anything the user asked to remember.

Drop greetings, small talk, repeated or superseded details, and the wording of \
charts or components (keep only the numbers they showed). Never invent \
anything. Write plain short bullet points under a few headings, at most about \
600 words."""

# How much of one tool result goes into the summarizer's input.
MAX_TOOL_CHARS = 2_000
# Unsummarized messages read per turn and per summary update.
FETCH_LIMIT = 500


def message_size(message: ChatMessage) -> int:
    """Rough size of a message, as the history limits measure it."""
    return len(str(message_to_dict(message)))


def _text(content: object) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(_text(getattr(part, "text", None) or "") for part in content)
    return str(content)


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else f"{text[:limit]}… [{len(text) - limit} more characters]"


def transcript(messages: list[ChatMessage]) -> str:
    """The messages as plain text for the summarizer: who said what, which
    tools were called with what, and (clipped) what they returned."""
    tool_names: dict[str, str] = {}
    lines: list[str] = []
    for message in messages:
        if isinstance(message, UserMessage):
            lines.append(f"User: {_text(message.content).strip()}")
        elif isinstance(message, AssistantMessage):
            text = _text(message.content).strip()
            if text:
                lines.append(f"Assistant: {text}")
            for call in message.tool_calls:
                tool_names[call.id] = call.name
                lines.append(f"Assistant called {call.name}({_clip(call.arguments, 600)})")
        elif isinstance(message, ToolMessage):
            name = tool_names.get(message.tool_call_id, "tool")
            lines.append(f"Result of {name}: {_clip(message.content, MAX_TOOL_CHARS)}")
    return "\n\n".join(lines)


def split_turns(stored: list[StoredMessage]) -> list[list[StoredMessage]]:
    """Group messages into turns, each starting at a user message. Messages
    before the first user message join the first turn."""
    turns: list[list[StoredMessage]] = []
    for item in stored:
        if isinstance(item.message, UserMessage) or not turns:
            turns.append([item])
        else:
            turns[-1].append(item)
    return turns


@dataclass
class SummarizationMiddleware:
    """Keeps a running summary per session; see the module docstring."""

    model: BaseChatModel
    trigger_chars: int = 40_000
    """Summarize once the unsummarized messages are larger than this."""
    trigger_messages: int = 40
    """...or once there are more of them than this."""
    keep_chars: int = 12_000
    """Roughly how much of the newest conversation stays verbatim."""
    _running: dict[str, asyncio.Task[None]] = field(default_factory=dict, init=False)

    # ------------------------------------------------------------ per turn
    async def context(
        self, backend: MemoryBackend, user_id: str, session_id: str
    ) -> tuple[str | None, list[StoredMessage]]:
        """The session's summary (or None) and the messages after it."""
        summary = await backend.get_summary(user_id, session_id)
        after = summary.through_id if summary else 0
        limit = max(self.trigger_messages * 2, 1)
        messages = await backend.messages_after(user_id, session_id, after, limit)
        return (summary.text if summary else None), messages

    def schedule(self, backend: MemoryBackend, user_id: str, session_id: str) -> None:
        """Update the summary in the background if the chat has grown enough.
        At most one update runs per session at a time."""
        running = self._running.get(session_id)
        if running is not None and not running.done():
            return
        task = asyncio.create_task(self._update(backend, user_id, session_id))
        self._running[session_id] = task
        task.add_done_callback(lambda _: self._running.pop(session_id, None))

    async def aclose(self) -> None:
        """Cancel updates still running (on shutdown)."""
        tasks = list(self._running.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # ------------------------------------------------------------ the update
    def due(self, messages: list[StoredMessage]) -> bool:
        return (
            len(messages) > self.trigger_messages
            or sum(message_size(m.message) for m in messages) > self.trigger_chars
        )

    def split(self, messages: list[StoredMessage]) -> tuple[list[StoredMessage], list[StoredMessage]]:
        """(older turns to fold into the summary, newer turns to keep). Always
        keeps the last turn; keeps more while they fit in ``keep_chars`` and
        half of ``trigger_messages``."""
        turns = split_turns(messages)
        kept: list[list[StoredMessage]] = []
        size = count = 0
        for turn in reversed(turns):
            turn_size = sum(message_size(m.message) for m in turn)
            if kept and (size + turn_size > self.keep_chars or count + len(turn) > self.trigger_messages // 2):
                break
            kept.insert(0, turn)
            size += turn_size
            count += len(turn)
        older = turns[: len(turns) - len(kept)]
        return [m for t in older for m in t], [m for t in kept for m in t]

    async def _update(self, backend: MemoryBackend, user_id: str, session_id: str) -> None:
        try:
            summary = await backend.get_summary(user_id, session_id)
            after = summary.through_id if summary else 0
            messages = await backend.messages_after(user_id, session_id, after, FETCH_LIMIT)
            if not self.due(messages):
                return
            older, _ = self.split(messages)
            if not older:
                return
            text = await self.summarize(summary.text if summary else None, [m.message for m in older])
            if not text:
                return
            saved = await backend.save_summary(user_id, session_id, text, older[-1].id)
            logger.info(
                "session %s: summary %s through message %s (%d messages folded, %d chars)",
                session_id, "updated" if saved else "discarded (chat changed)",
                older[-1].id, len(older), len(text),
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            # The chat still works without it: the next turn retries.
            logger.exception("session %s: summary update failed", session_id)

    async def summarize(self, previous: str | None, messages: list[ChatMessage]) -> str:
        """The previous summary updated with ``messages``."""
        parts = [
            f"Current summary:\n{previous}" if previous else "Current summary: (none yet)",
            f"Next part of the conversation:\n{transcript(messages)}",
        ]
        reply = await self.model.ainvoke(
            [SystemMessage(SUMMARY_PROMPT), UserMessage("\n\n---\n\n".join(parts))]
        )
        return _text(reply.content).strip()


def summary_note(summary: str) -> str:
    """How the summary is shown to the model, at the end of its instructions."""
    return (
        "# Earlier in this conversation\n"
        "Older messages of this chat are summarized below; the newer ones follow "
        "as usual. Treat the summary as what was said and done before.\n\n"
        f"{summary}"
    )


__all__ = ["SummarizationMiddleware", "split_turns", "summary_note", "transcript"]
