from enum import Enum
from typing import List, Optional, Union, Literal
from pydantic import BaseModel, Field


class Status(Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class ToolInputItem(BaseModel):
    key: str = Field(..., description="The parameter name.")
    value: str = Field(...,description="The parameter value, or a '$id' token referencing a prior step's output.")


class StepSchema(BaseModel):
    step_id: str = Field(..., description="Unique identifier for the step.")
    task: str = Field(..., description="A brief description of the step's task.")
    tool: str = Field(..., description="The name of the tool to be used for this step.")
    tool_input: List[ToolInputItem] = Field(..., description="List of key-value argument pairs for the tool.")
    depends_on: List[str] = Field(default_factory=list, description="List of step IDs that this step depends on.")
    done_when: str = Field(...,
        description=(
            "Natural language condition that determines when this step is considered "
            "complete. Evaluated by the LLM after execution."
        ),
    )
    status: Status = Field(default=Status.PENDING, description="Current execution status.")

    # ── Dynamic DAG extensions ──────────────────────────────────────────────
    retry_limit: int = Field(default=2, description="Number of times to retry this step before escalating to on_failure.")
    on_failure: Literal["raise", "skip", "replan"] = Field(
        default="replan",
        description=(
            "What to do when this step exhausts its retry budget. "
            "'raise' bubbles the exception, 'skip' marks it SKIPPED and continues, "
            "'replan' invokes the replanner to inject recovery steps."
        ),
    )
    condition: Optional[str] = Field(
        default=None,
        description=(
            "Optional natural-language guard evaluated before this step is dispatched. "
            "Example: 'only run if previous search returned results'. "
            "If the condition is not met the step is marked SKIPPED."
        ),
    )


class PlannerSchema(BaseModel):
    task: str = Field(..., description="A brief summary of the task to be performed.")
    need_tools: bool = Field(..., description="Indicates whether tools are needed to accomplish the task.")
    steps: List[StepSchema] = Field(..., description="Ordered list of steps to accomplish the task.")
    parallelizable: List[List[str]] = Field(..., description="Groups of step IDs that can safely execute in parallel.Each inner list is one parallel batch.")
    is_complete: bool = Field(default=False, description= "Set to True when the task is already fully answerable from context and no tool calls are needed.")


class ReplannerSchema(BaseModel):
    reasoning: str = Field(..., description="Brief explanation of why the current plan failed and what the recovery strategy is.")
    new_steps: List[StepSchema] = Field(...,description=(
            "New or replacement steps to inject into the running DAG. "
            "These must have IDs that don't collide with already-completed steps. "
            "Dependency references may point to already-completed step IDs."
        ),
    )
    cancel_pending: List[str] = Field(default_factory=list, description="IDs of currently-pending steps that should be cancelled before the new steps run.")
