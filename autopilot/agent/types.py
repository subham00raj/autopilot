from dataclasses import dataclass, field
from typing import Any, Literal

from autopilot.llm.message import AssistantMessage, ChatMessage, ToolMessage


@dataclass(slots=True)
class AgentStep:
    """One iteration of the ReAct loop: the model's turn, plus the results
    of whatever tool calls it made (empty if it didn't call any)."""

    iteration: int
    assistant_message: AssistantMessage
    tool_messages: list[ToolMessage] = field(default_factory=list)
    task_id: str | None = None


@dataclass(slots=True)
class AgentResult:
    """
    Final outcome of an `Agent.arun`/`run` call.

    `messages` is the full transcript (system/user/assistant/tool messages,
    in order) — pass it back in as `history` on the next call to continue
    the conversation, since the agent itself is stateless between calls.

    `state` is whatever opaque object was passed into `arun(..., state=...)`
    (e.g. a `BrowserState`) — the agent doesn't inspect or mutate it, only
    threads it through, so tools that hold a reference to it (browser tool
    closures, say) can update it during the run and the caller can inspect
    it afterwards, or pass it back in to resume the same live session.

    `task_id` identifies this run for correlation with anything recorded via
    a `MemoryProvider` (episodic log entries, retries, etc.); it's generated
    automatically if not supplied to `arun`/`run`.

    `status` is `"completed"` when the model produced a final answer, or
    `"max_iterations"` when the loop hit its budget and `Agent` was
    constructed with `raise_on_max_iterations=False` — `output` is `None`
    in that case rather than a possibly-truncated guess.
    """

    output: str | None
    messages: list[ChatMessage]
    steps: list[AgentStep]
    iterations: int
    state: Any = None
    task_id: str | None = None
    status: Literal["completed", "max_iterations"] = "completed"