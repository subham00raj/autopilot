from dataclasses import dataclass, field
from typing import List

from autopilot.agent.schema import AgentStep, Status
from autopilot.llm.base import Message


@dataclass
class AgentState:
    """Mutable bookkeeping for a single `ReActAgent.run(...)` call."""

    query: str
    session_id: str = "default"
    messages: List[Message] = field(default_factory=list)
    trace: List[AgentStep] = field(default_factory=list)
    iteration: int = 0
    status: Status = Status.PENDING

    def append(self, message: Message) -> None:
        self.messages.append(message)

    def record_step(self, step: AgentStep) -> None:
        self.trace.append(step)

    def is_done(self) -> bool:
        return self.status in (Status.COMPLETED, Status.FAILED)

    def summary(self) -> str:
        """Human-readable snapshot of the run so far, useful for logging/debugging."""
        lines = [f"Query: {self.query}", f"Status: {self.status.value}", f"Iterations: {self.iteration}"]
        for step in self.trace:
            lines.append(f"[{step.iteration}] {step.content or '(tool call turn)'}")
            for execution in step.tool_executions:
                outcome = execution.error or execution.output
                lines.append(f"    -> {execution.call.name}({execution.call.arguments}) = {outcome}")
        return "\n".join(lines)
