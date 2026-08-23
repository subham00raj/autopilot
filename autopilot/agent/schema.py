from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field

from autopilot.llm.base import ToolCall


class Status(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ToolExecution(BaseModel):
    """Record of one tool call the agent made and what came back from it."""
    call: ToolCall
    output: Optional[str] = None
    error: Optional[str] = None
    duration_ms: float = 0.0
    approved: bool = True


class AgentStep(BaseModel):
    """One ReAct loop iteration: the model's turn plus any tool executions it triggered."""
    iteration: int
    content: Optional[str] = None
    tool_executions: List[ToolExecution] = Field(default_factory=list)


class AgentResult(BaseModel):
    answer: str
    status: Status
    iterations: int
    trace: List[AgentStep] = Field(default_factory=list)


class AgentEventType(str, Enum):
    TOKEN = "token"
    """A text delta from the model - append it to the running assistant message."""
    TOOL_CALL = "tool_call"
    """The model requested a tool call, about to be executed."""
    TOOL_RESULT = "tool_result"
    """A tool call finished (or failed) and its result was fed back to the model."""
    FINAL = "final"
    """The run finished - `content` carries the final answer."""


class AgentEvent(BaseModel):
    """One increment of `ReActAgent.astream(...)` - a token, a tool lifecycle event, or the final answer."""
    type: AgentEventType
    content: Optional[str] = None
    tool_call: Optional[ToolCall] = None
    tool_execution: Optional[ToolExecution] = None
    result: Optional[AgentResult] = None
    """Set only on the terminal `FINAL` event - the complete result, same as `run()` returns."""
