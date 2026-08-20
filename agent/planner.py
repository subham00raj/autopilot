from typing import List
from llm.inference import ChatLLM
from agent.state import AgentState
from agent.schema import PlannerSchema
from prompt.manager import PromptManager
from logger import get_logger

logger = get_logger("planner")


class Planner:

    planner_prompt = "base-agent/planner.md"

    def __init__(self, state: AgentState, tools: List):
        self.model = ChatLLM()
        self.tools = tools
        self.state = state
        self.prompt_manager = PromptManager()
    
    def _build_prompt(self) -> str:
        vars = {
            "query": self.state.query,
            "tool": self.tools,
            "context": self.state.context,
        }
        messages = self.prompt_manager.compile(self.planner_prompt, type="chat", **vars)
        return messages
    
    async def plan(self) -> PlannerSchema:
        messages = self._build_prompt()
        plan = await self.model.ainvoke(messages, schema = PlannerSchema)
        return plan


if __name__ == "__main__":
    from pprint import pprint
    query = "tell me the weather today and followed by answer this 234/543"
    tool = "calculator, weather"
    context = "user is located in patna"
    state = AgentState(query=query, tool=tool, context=context)
    plan = Planner(state)
    pprint(plan.plan().model_dump())