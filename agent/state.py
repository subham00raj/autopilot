from typing import List
from pydantic import BaseModel, Field

class AgentState(BaseModel):
    query: str
    steps: List[str] = Field(default_factory=list)
    current_step: int = 0
    html: str = ""
    completed: bool = False
