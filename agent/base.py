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
    synthesizer_prompt = "base-agent/synthesizer.md"

    def __init__(self, state: AgentState, llm: Any, tools: Optional[List[Any]] = None):
        self.llm = llm
        self.state = state
        self.prompt_manager = PromptManager()
        self.tool_registry: Dict[str, Any] = {}
        if tools:
            for t in tools:
                name = getattr(t, "name", t.__class__.__name__).strip().lower()
                self.tool_registry[name] = t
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
        if isinstance(data, str):
            if data.startswith("$"):
                token = data.lstrip("$")
                # Handle numerical IDs (like 1) or string IDs (like 'fetch_step')
                lookup_key = int(token) if token.isdigit() else token
                if lookup_key in results_store:
                    return results_store[lookup_key]
            # Handle string interpolation if token is embedded within string
            for k, v in results_store.items():
                token_str = f"${k}"
                if token_str in data and isinstance(v, (str, int, float)):
                    data = data.replace(token_str, str(v))
            return data
        
        if isinstance(data, dict):
            return {k: self._resolve_runtime_values(v, results_store) for k, v in data.items()}
        
        if isinstance(data, list):
            return [self._resolve_runtime_values(item, results_store) for item in data]
            
        if hasattr(data, "key") and hasattr(data, "value"):
            return {data.key: self._resolve_runtime_values(data.value, results_store)}
            
        return data

    async def _execute_single_step(self, step: StepSchema, results_store: Dict[Any, Any], running_steps: Set[Any], completed_steps: Set[Any]) -> None:
        """Invokes a standalone tool task safely with isolated context mapping."""
        step_id = step.id
        tool_name = step.tool
        
        running_steps.add(step_id)
        logger.info(f"Launching Step [{step_id}] using tool: '{tool_name}'")
        logger.info(f"Executing task : {step.task}")

        try:
            lookup_name = tool_name.strip().lower().strip('\'"') if isinstance(tool_name, str) else tool_name
            if lookup_name not in self.tool_registry:
                raise KeyError(f"Tool '{tool_name}' is required by Step [{step_id}] but not registered.")
            
            tool = self.tool_registry[lookup_name]
            
            # Resolve placeholders using data matrix collected so far
            raw_input = getattr(step, "tool_input", {}) or {}
            if isinstance(raw_input, list):
                dict_input = {}
                for item in raw_input:
                    if hasattr(item, "key") and hasattr(item, "value"):
                        dict_input[item.key] = item.value
                    elif isinstance(item, dict) and "key" in item and "value" in item:
                        dict_input[item["key"]] = item["value"]
                raw_input = dict_input
                
            resolved_inputs = self._resolve_runtime_values(raw_input, results_store)
            
            # Polmorphic execution invocation
            if hasattr(tool, "ainvoke"):
                output = await tool.ainvoke(resolved_inputs)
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

    async def synthesize(self, execution_results: Optional[Dict[Any, Any]] = None) -> str:
        """
        Synthesizes a natural language response answering the query based on execution results.
        """
        logger.info("Synthesizing final response from execution results.")
        results = execution_results if execution_results is not None else self.state.context.get("execution_history", {})
        try:
            vars = {
                "query": self.state.query,
                "execution_results": str(results),
                "context": str(self.state.context),
            }
            messages = self.prompt_manager.compile(self.synthesizer_prompt, type="chat", **vars)
            response = await self.llm.ainvoke(messages)
            return getattr(response, "content", str(response))
        except Exception as e:
            logger.warning(f"Could not fetch/compile '{self.synthesizer_prompt}', falling back to direct prompt: {e}")
            from langchain_core.messages import SystemMessage, HumanMessage
            sys_msg = SystemMessage(content="You are a helpful AI assistant. Answer the user's query comprehensively based on the provided execution results from tool runs.")
            hum_msg = HumanMessage(content=f"User Query: {self.state.query}\n\nExecution Results:\n{results}")
            response = await self.llm.ainvoke([sys_msg, hum_msg])
            return getattr(response, "content", str(response))

    async def run(self) -> str:
        """
        Runs the full end-to-end agent workflow: plan -> execute -> synthesize.
        """
        plan = await self.plan()
        results = await self.execute(plan)
        response = await self.synthesize(results)
        return response
