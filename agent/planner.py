from base_agent import BaseAgent


class PlannerAgent(BaseAgent):

    SYSTEM_PROMPT = """
    You are an expert planner.

    Break every task into browser executable steps.

    Rules:

    - Keep each step atomic.
    - Never combine unrelated actions.
    - Every step must have measurable success criteria.
    """

    async def create_plan(self, goal: str):

        prompt = f"""
        User Goal:

        {goal}
        """

        return await self.think(
            prompt,
            schema=ExecutionPlan
        )