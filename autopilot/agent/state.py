from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from autopilot.agent.schema import Planner, Status, Step


@dataclass
class AgentState:
    query: str
    task: Optional[str] = None
    steps: List[Step] = field(default_factory=list)
    history: List[Dict[str, Any]] = field(default_factory=list)
    status: Status = Status.PENDING
    final_response: Optional[str] = None

    def set_plan(self, plan: Planner) -> None:
        """Adopt a fresh plan, replacing any existing steps."""
        self.task = plan.task
        self.steps = [Step(step=description) for description in plan.steps]
        self.status = Status.IN_PROGRESS
        self.record("planner", f"Planned {len(self.steps)} step(s): {plan.steps}")

    def revise_pending(self, descriptions: List[str]) -> None:
        """Replace all not-yet-completed steps with a new set of step descriptions."""
        self.steps = [s for s in self.steps if s.status in (Status.COMPLETED, Status.SKIPPED)]
        self.steps.extend(Step(step=description) for description in descriptions)
        self.record("replanner", f"Revised remaining plan to {len(descriptions)} step(s): {descriptions}")

    def pending_steps(self) -> List[Step]:
        return [s for s in self.steps if s.status == Status.PENDING]

    def completed_steps(self) -> List[Step]:
        return [s for s in self.steps if s.status == Status.COMPLETED]

    def next_batch(self, parallel_indices: List[int]) -> List[Step]:
        """
        Return the next batch of pending steps to execute.

        A batch is either a single step, or a contiguous run of pending steps
        whose original plan indices were all flagged as safe to parallelize.
        """
        pending = [(i, s) for i, s in enumerate(self.steps) if s.status == Status.PENDING]
        if not pending:
            return []

        first_index, first_step = pending[0]
        if first_index not in parallel_indices:
            return [first_step]

        batch = []
        for i, s in pending:
            if i in parallel_indices:
                batch.append(s)
            else:
                break
        return batch

    def mark(self, step_id, status: Status, result: Optional[str] = None, error: Optional[str] = None) -> None:
        for s in self.steps:
            if s.step_id == step_id:
                s.status = status
                s.result = result
                s.error = error
                return
        raise KeyError(f"unknown step_id '{step_id}'")

    def is_done(self) -> bool:
        return self.status in (Status.COMPLETED, Status.FAILED)

    def record(self, role: str, content: Any) -> None:
        self.history.append({"role": role, "content": content})

    def summary(self) -> str:
        """Human-readable snapshot of the plan and its progress, for replanner prompts."""
        if not self.steps:
            return f"Task: {self.task}\nNo steps planned yet."
        lines = [f"Task: {self.task}"]
        for i, s in enumerate(self.steps):
            line = f"[{i}] ({s.status.value}) {s.step}"
            if s.result:
                line += f" -> result: {s.result}"
            if s.error:
                line += f" -> error: {s.error}"
            lines.append(line)
        return "\n".join(lines)
