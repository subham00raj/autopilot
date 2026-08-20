from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any
from agent.schema import StepSchema

@dataclass
class AgentState:
    query: str
    context: str | None = None
    task: str | None = field(default = None)
    steps: list[StepSchema] = field(default_factory = list)
    tool_results: dict[str | int, Any] = field(default_factory=dict)