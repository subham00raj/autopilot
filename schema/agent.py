from typing import List
from pydantic import BaseModel, Field

class PlanSchema(BaseModel):
    tasks: List[str] = Field(description="List of tasks to be performed")