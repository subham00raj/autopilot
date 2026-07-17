from typing import List, Dict, Any
from pydantic import BaseModel, Field

class ToolInputItem(BaseModel):
    key: str = Field(..., description="The parameter name.")
    value: str = Field(..., description="The parameter value, or a '$id' token referencing a prior step's output.")

class StepSchema(BaseModel):
    id: int = Field(..., description="Unique identifier for the step.")
    task: str = Field(..., description="A brief description of the step's task.")
    tool: str = Field(..., description="The name of the tool to be used for this step.")
    tool_input: List[ToolInputItem] = Field(..., description="List of key-value argument pairs for the tool.")
    depends_on: List[int] = Field(..., description="List of step IDs that this step depends on.")
    done_when: str = Field(..., description="A condition or criteria that determines when the step is considered complete.")
    
class PlannerSchema(BaseModel):
    task_understanding: str = Field(..., description="A brief summary of the task to be performed.")
    need_tools: bool = Field(..., description="Indicates whether tools are needed to accomplish the task.")
    steps: List[StepSchema] = Field(..., description="A list of steps to accomplish the task.")
    parallelizable: List[List[int]] = Field(..., description="A list of lists, where each inner list contains the IDs of steps that can be executed in parallel.")

