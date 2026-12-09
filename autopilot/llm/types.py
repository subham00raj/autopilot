import re
import time
from dataclasses import dataclass
from typing import Any, Literal


StreamEventType = Literal[
    "status",
    "reasoning",
    "reasoning_step",
    "reasoning_done",
    "text",
    "refusal",
    "tool_call_start",
    "tool_call_delta",
    "tool_call_done",
    "completed",
    # Emitted by Agent / Chatbot around the model's own events.
    "tool_retry",  # tool_name, tool_call_id, content = reason, data = {"attempt", "attempts", "delay"}
    "tool_result",  # data = ToolMessage; content = "error" when the tool failed
    "agent_completed",
    "agent_error",
]


class ThinkingTracker:
    _TITLE = re.compile(r"^\s*\*\*(.+?)\*\*", re.DOTALL)

    def __init__(self) -> None:
        self._started: float | None = None
        self._buffers: dict[int, str] = {}
        self._titled: set[int] = set()

    def feed(self, event: Any) -> StreamEvent | None:
        etype = event.type

        if etype == "response.output_item.added" and event.item.type == "reasoning":
            self._started = time.monotonic()
            self._buffers.clear()
            self._titled.clear()
            return StreamEvent(type="status", content="thinking")

        if etype == "response.reasoning_summary_text.delta":
            index = event.summary_index
            self._buffers[index] = self._buffers.get(index, "") + event.delta
            if index not in self._titled:
                match = self._TITLE.match(self._buffers[index])
                if match:
                    self._titled.add(index)
                    return StreamEvent(
                        type="reasoning_step",
                        content=match.group(1).strip(),
                        data={"index": index},
                    )
            return None

        if etype == "response.output_item.done" and event.item.type == "reasoning":
            seconds = (
                round(time.monotonic() - self._started)
                if self._started is not None
                else None
            )
            self._started = None
            return StreamEvent(type="reasoning_done", data={"seconds": seconds})

        return None
    
@dataclass(slots=True)
class StreamEvent:
    """
    Normalized streaming event emitted by an LLM provider.
    The provider-specific streaming API should be converted
    into this common event format before reaching the agent runtime.

    status           content = "started" | "thinking" | "writing"
    reasoning        content = reasoning-summary text delta (full thinking text)
    reasoning_step   content = step title, data = {"index": n}
    reasoning_done   data = {"seconds": n}  -> "Thought for 26s"
    text             content = answer text delta
    refusal          content = refusal text delta
    tool_call_start  tool_name, tool_call_id
    tool_call_delta  arguments = partial JSON args
    tool_call_done   tool_name, tool_call_id, arguments = full JSON args
    completed        data = final AssistantMessage / parsed output
    """

    type: StreamEventType
    content: str | None = None
    tool_name: str | None = None
    tool_call_id: str | None = None
    arguments: str | None = None
    data: Any = None