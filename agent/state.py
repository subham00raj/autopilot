from typing import List, Optional
from pydantic import BaseModel, Field

class AgentState(BaseModel):
    query: str = Field(..., description="The user's query or goal for the agent.")
    context: Optional[str] = Field(default=None, description="Optional context for the agent's task.")
    tool_desc: Optional[str] = Field(default=None, description="Optional description of available tools for the agent.")
