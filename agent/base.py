from typing import Any, List

from prompt.manager import PromptManager
from llm.inference import ChatLLM

from agent.state import AgentState
from agent.schema import PlannerSchema, Status

from agent.planner import Planner
from agent.replanner import Replanner

from logger import get_logger

logger = get_logger("agent-base")


class BaseAgent:

    def __init__(self, state: AgentState, tools: List[Any]):
        self.llm = ChatLLM()
        self.state = state
        self.prompt_manager = PromptManager()
        self.replanner = Replanner()
        self.tools = [func._tool_meta for func in tools]
        self.planner = Planner(self.state, self.tools)

    # ──────────────────────────────────────────────────────────────────────
    # Plan
    # ──────────────────────────────────────────────────────────────────────

    async def plan(self) -> PlannerSchema:
        logger.info("Generating initial execution plan.")
        plan = await self.planner.plan()
        self.state.steps = plan.steps
        self.state.task = plan.task
        return plan

    # ──────────────────────────────────────────────────────────────────────
    # Execute
    # ──────────────────────────────────────────────────────────────────────
    async def execute_single_step(self, step_id: int):
        if step.status == Status.COMPLETED:
            return
            
        logger.info(f"Executing step {step_id}.")
        step = self.state.steps[step_id]
        tool_meta = next((t for t in self.tools if t.name == step.tool), None)
        if not tool_meta:
            raise ValueError(f"Tool {step.tool} not found.")
        tool = tool_meta()
        tool_input = {item.key: item.value for item in step.tool_input}
        result = await tool(**tool_input)
        step.status = Status.COMPLETED
        return result



if __name__ == "__main__":
    import asyncio, pprint
    from agent.state import AgentState
    from agent.schema import PlannerSchema
    from llm.inference import ChatLLM
    from tools.base import tool

    @tool(name="weather_api")
    def get_weather(city: str):
        """Fetches the current weather for a given city."""
        return "24°C, sunny"

    @tool(name="calculator")
    def calculate(expression: str):
        """Calculates the result of a mathematical expression."""
        return eval(expression)

    state = AgentState(
    query="What is the weather like today? Tell me what is 43/432. also tell me about tajmahal",
    context="The user is located in New York City."
    )
    agent = BaseAgent(state, tools=[get_weather, calculate])
 
    async def main():
        plan = await agent.plan()
        pprint.pprint(agent.state)

    asyncio.run(main())
