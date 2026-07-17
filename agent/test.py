
from langchain.tools import tool
from langchain_tavily import TavilySearch
from llm.inference import LLM
from llm.config import Provider
from agent.state import AgentState
from agent.base import BaseAgent
import asyncio
from logger import get_logger
logger = get_logger("test-agent")

# =========================================================
# 1. DEFINE RUNNABLE TOOLS FOR THE REGISTRY
# =========================================================
@tool
async def calculator(expr: str):
    """
    Calculates a mathematical expression.
    """
    try:
        result = eval(expr)
        return result
    except Exception as e:
        return f"Error: {str(e)}"

@tool
async def web_search(query: str):
    """
    Search the internet for information.
    """
    try:
        search = TavilySearch(max_results=5, topic="general")
        return await search.ainvoke(query)
    except Exception as e:
        return f"Error: {str(e)}"

# =========================================================
# 2. INITIALIZE AGENT STATE WITH MORE COMPLEX PROMPT
# =========================================================
model = LLM(Provider.OPENAI)

initial_state = AgentState(
    query="tell me about sonam wangchuk hunger strike and also calculate 100*2/5 using the calculator tool",
    context="", 
    tool_desc=(
        "1. calculator(expr: str) -> int Use for calculating math expressions.\n"
        "2. web_search(query: str) -> str Use for searching internet.\n"
    )
)

# Register all three tools
real_tools = [calculator, web_search] 
agent = BaseAgent(state=initial_state, llm=model, tools=real_tools)

# =========================================================
# 3. RUNTIME EXECUTION
# =========================================================
async def run_agent():
    # Step A: Let your prompt manager & LLM generate a strict, non-linear PlannerSchema
    plan = await agent.plan()

    # Step B: Watch the DAG execute branches 1 and 2 side-by-side
    execution_results = await agent.execute(plan)

    # Step C: Synthesize final response from execution results
    response = await agent.synthesize(execution_results)
    print(response)

asyncio.run(run_agent())