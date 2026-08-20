from enum import Enum
from uuid import UUID, uuid4
from typing import List, Optional
from pydantic import BaseModel, Field


class Status(Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class RouteLLM(str, Enum):
    DIRECT = "DIRECT"
    AGENT = "AGENT"


class RouteLLMResponse(BaseModel):
    route: RouteLLM = Field(description="Select DIRECT for simple answers or AGENT for complex multi-step tool execution.")
    reasoning: str = Field(description="One sentence explaining why this route was chosen.")


# ---------------------------------------------------------------------------
# ReAct loop (agent/base.py)
# ---------------------------------------------------------------------------

class ToolCall(BaseModel):
    tool_name: str = Field(description="Exact name of the tool to call, as listed in the available tools.")
    tool_args: str = Field(
        default="{}",
        description='JSON-encoded object of arguments matching the tool\'s parameter schema, e.g. \'{"a": 1, "b": 2}\'. Use "{}" for a tool that takes no arguments.',
    )


class AgentDecision(BaseModel):
    """A single ReAct turn: the model's reasoning plus exactly one of a tool call or a final answer."""
    thought: str = Field(description="Brief reasoning about what to do next, given the task and prior observations.")
    tool_call: Optional[ToolCall] = Field(default=None, description="Set to call a tool. Leave null when giving the final answer.")
    final_answer: Optional[str] = Field(default=None, description="The final answer to the task. Leave null when calling a tool.")


class AgentResult(BaseModel):
    answer: str
    status: Status
    iterations: int
    trace: List[AgentDecision] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Plan -> Execute -> Replan (agent/planner.py, agent/replanner.py, agent/executor.py)
# ---------------------------------------------------------------------------

class Step(BaseModel):
    """Internal bookkeeping record for one plan step. Never produced directly by an LLM call."""
    step_id: UUID = Field(default_factory=uuid4)
    step: str
    status: Status = Status.PENDING
    result: Optional[str] = None
    error: Optional[str] = None


class Planner(BaseModel):
    """Structured output schema for the planner LLM call. Plain step descriptions only -
    bookkeeping fields (step_id/status/result/error) are attached afterwards by AgentState."""
    task: str = Field(description="Restatement of the user's task in one sentence.")
    steps: List[str] = Field(description="Ordered, atomic step descriptions needed to complete the task.")
    parallel_steps: List[int] = Field(
        default_factory=list,
        description="0-based indices into `steps` that are independent of each other and safe to execute concurrently.",
    )


class ReplanAction(str, Enum):
    CONTINUE = "continue"
    REVISE = "revise"
    FINISH = "finish"


class Replan(BaseModel):
    """Structured output schema for the replanner LLM call."""
    action: ReplanAction = Field(description="continue: proceed with the remaining plan unchanged. revise: replace the remaining pending steps. finish: enough information has been gathered to answer the task.")
    steps: Optional[List[str]] = Field(default=None, description="Replacement step descriptions for the remaining pending work. Required when action is 'revise'.")
    response: Optional[str] = Field(default=None, description="The final answer to the user's task. Required when action is 'finish'.")
    reasoning: str = Field(description="One or two sentences explaining this decision.")
