from __future__ import annotations
from typing import Any, Dict
from prompt.manager import PromptManager
from llm.inference import ChatLLM
from agent.schema import ReplannerSchema, StepSchema
from logger import get_logger
from dataclasses import dataclass
logger = get_logger("replanner")

@dataclass
class ReplannerInput:
    query: str
    task_understanding: str
    tool_desc: str
    dag_snapshot: Dict[str, Any]
    completed_outputs: Dict[Any, Any]
    failed_step: StepSchema
    error: Exception

    def __post_init__(self):
        self.error = str(self.error)[:500]


class Replanner:

    replanner_prompt = "base-agent/replanner.md"

    def __init__(self) -> None:
        self.model = ChatLLM()
        self.prompt_manager = PromptManager()

    async def replan(self, request: ReplannerInput) -> ReplannerSchema:
        logger.info(f"Replanner invoked for failed step '{request.failed_step.step_id}': {request.error}")
        message = self.prompt_manager.compile(self.replanner_prompt, type = "chat",**request.__dict__)
        response = await self.model.ainvoke(message, schema=ReplannerSchema)
        logger.info(
            f"Replanner produced {len(response.new_steps)} new step(s) "
            f"and cancelled {len(response.cancel_pending)} pending step(s). "
            f"Reasoning: {response.reasoning}"
        )
        return response