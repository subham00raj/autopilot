from typing import Any, List, Optional, Type, Union
from pydantic import BaseModel
from langchain_core.messages import BaseMessage, HumanMessage

from agent.state import AgentState
from schema.agent import PlanSchema
from agent.prompt import create_plan_messages, create_step_messages
from logger import get_logger

logger = get_logger("agent-base")


class BaseAgent:
    """
    BaseAgent provides core lifecycle, planning, step execution, state management,
    and structured inference capabilities (both synchronous and asynchronous).
    """

    def __init__(self, llm: Any):
        self.llm = llm
        self.state = AgentState()
        logger.info(f"Initialized {self.__class__.__name__} with LLM provider: {getattr(llm, 'llm', llm).__class__.__name__}")

    def _to_messages(self, prompt: Union[str, List[BaseMessage]]) -> List[BaseMessage]:
        """Helper to ensure prompt is always a list of BaseMessages."""
        if isinstance(prompt, str):
            return [HumanMessage(content=prompt)]
        return prompt

    async def plan(self, plan_prompt: Union[str, List[BaseMessage]]) -> PlanSchema:
        """
        Asynchronously generates an execution plan using PlanSchema and updates agent state.
        If plan_prompt is a string goal, constructs structured planning messages using prompt.py.
        """
        logger.info("Generating execution plan.")
        if isinstance(plan_prompt, str):
            messages = create_plan_messages(plan_prompt)
        else:
            messages = self._to_messages(plan_prompt)
            
        plan_response: PlanSchema = await self.llm.ainvoke(messages, schema=PlanSchema)
        
        if isinstance(plan_response, PlanSchema) and plan_response.tasks:
            self.state.steps = plan_response.tasks
            self.state.current_step = 0
            self.state.completed = False
            logger.info(f"Plan created with {len(self.state.steps)} tasks:\n{self.state.steps}")
            
        return plan_response

    async def step(self, step_prompt: Optional[Union[str, List[BaseMessage]]] = None, schema: Optional[Type[BaseModel]] = None) -> Union[Any, BaseModel]:
        """
        Asynchronously executes a single action/step and advances agent state.
        If step_prompt is None or a string task description, constructs structured step execution messages using prompt.py.
        """
        if self.is_done:
            logger.warning("Agent step called, but state is already marked completed or all steps finished.")
            return None

        logger.info(f"Executing step {self.state.current_step + 1}/{max(len(self.state.steps), 1)}: {self.current_task}")
        if step_prompt is None or isinstance(step_prompt, str):
            task_desc = step_prompt if isinstance(step_prompt, str) else (self.current_task or "Perform current step")
            messages = create_step_messages(
                task=task_desc,
                current_step=self.state.current_step + 1,
                total_steps=max(len(self.state.steps), 1),
                html=self.state.html
            )
        else:
            messages = self._to_messages(step_prompt)
            
        result = await self.llm.ainvoke(messages, schema=schema)
        
        self.state.current_step += 1
        if self.state.steps and self.state.current_step >= len(self.state.steps):
            self.state.completed = True
            logger.info("All planned steps have been executed. Agent state marked completed.")
            
        return result

    def update_state(self, **kwargs: Any) -> AgentState:
        """Safely updates fields on self.state."""
        for key, value in kwargs.items():
            if hasattr(self.state, key):
                setattr(self.state, key, value)
                logger.debug(f"Updated state.{key} = {value}")
            else:
                logger.warning(f"Attempted to update non-existent state field '{key}'")
        return self.state

    def reset(self) -> None:
        """Resets the agent's state for a new task."""
        self.state = AgentState()
        logger.info("Agent state reset.")

    @property
    def current_task(self) -> Optional[str]:
        """Returns the description of the currently active task, if any."""
        if self.state.steps and 0 <= self.state.current_step < len(self.state.steps):
            return self.state.steps[self.state.current_step]
        return None

    @property
    def is_done(self) -> bool:
        """Returns True if the agent has completed its steps or is explicitly marked completed."""
        if self.state.completed:
            return True
        if self.state.steps and self.state.current_step >= len(self.state.steps):
            return True
        return False
