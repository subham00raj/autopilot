import asyncio
from typing import Any, List, Optional, Dict, Set
from prompt.manager import PromptManager
from agent.state import AgentState
from schema.agent import PlannerSchema, StepSchema
from logger import get_logger

logger = get_logger("agent-base")


class BaseAgent:
    """
    BaseAgent provides core lifecycle, planning, resilient DAG step execution, 
    state management, and structured inference capabilities.
    """

    planner_prompt = "base-agent/planner.md"

    def __init__(self, state: AgentState, llm: Any, tools: Optional[List[Any]] = None):
        self.llm = llm
        self.state = state
        self.prompt_manager = PromptManager()
        self.tool_registry: Dict[str, Any] = {}
        if tools:
            self.tool_registry = {
                getattr(t, "name", t.__class__.__name__.lower()): t for t in tools
            }
        logger.info(f"Initialized {self.__class__.__name__} with LLM provider: {getattr(llm, 'llm', llm).__class__.__name__}")

    async def plan(self) -> PlannerSchema:
        logger.info("Generating execution plan.")
        vars = {
            "query": self.state.query,
            "tool_desc": self.state.tool_desc,
            "context": self.state.context,
        }
        messages = self.prompt_manager.compile(self.planner_prompt, type="chat", **vars)
        plan = await self.llm.ainvoke(messages, schema=PlannerSchema)        
        return plan

    def _resolve_runtime_values(self, data: Any, results_store: Dict[Any, Any]) -> Any:
        """
        Recursively maps runtime outputs into downstream step arguments.
        Replaces "$id" tokens or matching integers cleanly.
        """
        if isinstance(data, str) and data.startswith("$"):
            token = data.lstrip("$")
            # Handle numerical IDs (like 1) or string IDs (like 'fetch_step')
            lookup_key = int(token) if token.isdigit() else token
            return results_store.get(lookup_key, data)
        
        if isinstance(data, dict):
            return {k: self._resolve_runtime_values(v, results_store) for k, v in data.items()}
        
        if isinstance(data, list):
            return [self._resolve_runtime_values(item, results_store) for item in data]
            
        return data

    async def _execute_single_step(self, step: StepSchema, results_store: Dict[Any, Any], running_steps: Set[Any], completed_steps: Set[Any]) -> None:
        """Invokes a standalone tool task safely with isolated context mapping."""
        step_id = step.id
        tool_name = step.tool
        
        running_steps.add(step_id)
        logger.info(f"Launching Step [{step_id}] using tool: '{tool_name}'")
        logger.info(f"Executing task : {step.task}")

        try:
            if tool_name not in self.tool_registry:
                raise KeyError(f"Tool '{tool_name}' is required by Step [{step_id}] but not registered.")
            
            tool = self.tool_registry[tool_name]
            
            # Resolve placeholders using data matrix collected so far
            raw_input = getattr(step, "tool_input", {}) or {}
            resolved_inputs = self._resolve_runtime_values(raw_input, results_store)
            
            # Polmorphic execution invocation
            if hasattr(tool, "ainvoke"):
                output = await tool.ainvoke(resolved_inputs)
            elif hasattr(tool, "execute"):
                output = await tool.execute(resolved_inputs)
            else:
                output = await tool(resolved_inputs)
                
            results_store[step_id] = output
            completed_steps.add(step_id)
            logger.info(f"Step [{step_id}] successfully completed.")
            
        except Exception as e:
            logger.error(f"Execution failed on Step [{step_id}]: {str(e)}")
            raise e
        finally:
            running_steps.remove(step_id)

    async def execute(self, plan: PlannerSchema) -> Dict[Any, Any]:
        """
        Executes the plan using a highly optimized, concurrent 
        Directed Acyclic Graph (DAG) queue controller loop.
        """
        logger.info("Starting DAG runtime controller loop.")
        
        results_store: Dict[Any, Any] = {}
        completed_steps: Set[Any] = set()
        running_steps: Set[Any] = set()
        
        total_steps = len(plan.steps)

        # Main orchestration pump loop
        while len(completed_steps) < total_steps:
            tasks_to_fire = []

            for step in plan.steps:
                step_id = step.id
                
                if step_id in completed_steps or step_id in running_steps:
                    continue
                
                dependencies = getattr(step, "depends_on", []) or []
                
                # Check if all prerequisites have landed in the completed set
                if all(dep in completed_steps for dep in dependencies):
                    # Wrap execution inside a task tracker tracking system
                    coro = self._execute_single_step(step, results_store, running_steps, completed_steps)
                    tasks_to_fire.append(asyncio.create_task(coro))

            if tasks_to_fire:
                logger.info(f"Dispatching batch of {len(tasks_to_fire)} task(s) concurrently.")
                # Using return_exceptions=False ensures that errors bubbling up break the execution fast,
                # preventing the engine from hanging in a permanent deadlock state on failures.
                await asyncio.gather(*tasks_to_fire, return_exceptions=False)
            else:
                # Defensive check: if tasks are running, let them breathe.
                # If nothing is running and nothing fired, you have an unresolvable graph (deadlock).
                if not running_steps:
                    raise RuntimeError("DAG Deadlock Detected! Unresolvable dependency paths inside plan schema.")
                await asyncio.sleep(0.02)

        logger.info("Plan DAG execution completely finished.")
        
        # Merge back cleanly into global state store matrix
        if not isinstance(self.state.context, dict):
            self.state.context = {}
        self.state.context["execution_history"] = results_store
        
        return results_store
    

if __name__ == "__main__":
    from llm.inference import LLM
    from llm.config import Provider
    from agent.state import AgentState
    from agent.base import BaseAgent
    import asyncio

    # =========================================================
    # 1. DEFINE REAL RUNNABLE TOOLS FOR THE REGISTRY
    # =========================================================
    class LocalWeatherApi:
        @property
        def name(self) -> str:
            return "weather_api"

        async def ainvoke(self, inputs: dict) -> dict:
            logger.info("⏳ [API Call] Fetching weather matrix (taking 1.5s)...")
            await asyncio.sleep(1.5)  # Simulates true network latency
            return {"temp": "26°C", "conditions": "Clear Skies"}

    class LocalFlightSearch:
        @property
        def name(self) -> str:
            return "flight_search"

        async def ainvoke(self, inputs: dict) -> dict:
            logger.info("⏳ [API Call] Searching active flight options (taking 1.5s)...")
            await asyncio.sleep(1.5)  # Simulates true network latency
            return {"best_price": "₹45,000", "airline": "Air India", "duration": "7h 30m"}

    class LocalWebSearch:
        @property
        def name(self) -> str:
            return "web_search"

        async def ainvoke(self, inputs: dict) -> dict:
            # This step will run LAST because it depends on the dynamic output of previous tasks
            logger.info(f"⏳ [API Call] Synthesizing summary with data payload: {inputs}...")
            await asyncio.sleep(0.5)
            return "Summary: Flight found for ₹45,000 via Air India under beautiful 26°C clear skies."


    # =========================================================
    # 2. INITIALIZE AGENT STATE WITH MORE COMPLEX PROMPT
    # =========================================================
    model = LLM(Provider.OPENAI)
    
    initial_state = AgentState(
        query="Check flight prices from New Delhi to Tokyo, get current weather in Tokyo, and create a vacation overview summary.",
        context="", 
        tool_desc=(
            "1. weather_api(location: str) -> {temp, conditions} Use for current weather lookups.\n"
            "2. flight_search(origin: str, destination: str) -> {best_price, airline, duration} Use for live flight prices.\n"
            "3. web_search(query: str) -> str Use to compile/synthesize final consolidated reports."
        )
    )

    # Register all three tools
    real_tools = [LocalWeatherApi(), LocalFlightSearch(), LocalWebSearch()] 
    agent = BaseAgent(state=initial_state, llm=model, tools=real_tools)

    # =========================================================
    # 3. RUNTIME EXECUTION
    # =========================================================
    async def run_agent():
        # Step A: Let your prompt manager & LLM generate a strict, non-linear PlannerSchema
        plan = await agent.plan()
    
        # Step B: Watch the DAG execute branches 1 and 2 side-by-side
        execution_results = await agent.execute(plan)
        
        print("\n--- Final Aggregated Execution Store Matrix ---")
        print(execution_results)

    asyncio.run(run_agent())