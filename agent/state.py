from pydantic import BaseModel, Field

class AgentState(BaseModel):
    goal: str
    current_step: int = 0
    html: str = ""
    completed: bool = False