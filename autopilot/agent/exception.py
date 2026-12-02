from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from autopilot.agent.types import AgentStep
    from autopilot.llm.message import ChatMessage


class AgentError(Exception):
    """Base class for all agent-level errors."""


class AgentMaxIterationsError(AgentError):
    """
    Raised when the ReAct loop hits `max_iterations` without the model
    producing a final (non-tool-call) response, and `Agent` was constructed
    with `raise_on_max_iterations=True` (the default).

    Carries the partial transcript, steps, and `state` so far, so a caller
    can inspect what the agent was doing before giving up (log it, surface
    it to a human, resume it with a higher limit, or — for a browser task —
    grab a screenshot of wherever it got stuck).
    """

    def __init__(
        self,
        message: str,
        messages: "list[ChatMessage]",
        steps: "list[AgentStep]",
        state: Any = None,
    ) -> None:
        super().__init__(message)
        self.messages = messages
        self.steps = steps
        self.state = state


class AgentBudgetError(AgentError):
    """
    Raised when a run exceeds one of its resource budgets
    (`max_tool_calls` or `max_wall_clock_seconds`) before the model
    produces a final answer.

    Carries the partial transcript, steps, and `state` so far, same as
    `AgentMaxIterationsError` — a browser/QA run that trips a budget has
    usually made real progress (navigated, clicked, asserted something)
    that's worth inspecting rather than discarding.
    """

    def __init__(
        self,
        message: str,
        budget: str,
        messages: "list[ChatMessage]",
        steps: "list[AgentStep]",
        state: Any = None,
    ) -> None:
        super().__init__(message)
        self.budget = budget
        self.messages = messages
        self.steps = steps
        self.state = state


class AgentToolError(AgentError):
    """
    Raised when a tool call fails and the agent's `on_tool_error` policy is
    set to `"raise"` (`"message"` is the default, and instead turns the
    failure into a `ToolMessage` the model can see and react to).

    Every tool call in the triggering turn is still given a matching
    `ToolMessage` (including the one that failed) before this is raised, so
    `messages` is a valid, resumable transcript — not just the failing
    call's context. `tool_name`/`cause` identify the *first* tool call that
    failed if several were made in the same turn.
    """

    def __init__(
        self,
        message: str,
        tool_name: str,
        cause: Exception,
        messages: "list[ChatMessage] | None" = None,
        steps: "list[AgentStep] | None" = None,
        state: Any = None,
    ) -> None:
        super().__init__(message)
        self.tool_name = tool_name
        self.__cause__ = cause
        self.messages = messages
        self.steps = steps
        self.state = state