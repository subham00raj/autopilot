from typing import List
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage


PLAN_SYSTEM_PROMPT = """You are an expert autonomous web browsing planner.
Your goal is to break down any user objective into clean, atomic, sequential browser executable steps.

Rules:
- Keep each step atomic (e.g., "Navigate to URL", "Click button X", "Type text into field Y").
- Never combine unrelated actions into a single step.
- Every step must have clear, measurable success criteria.
- Ensure steps follow logical progression from navigation to interaction to verification."""

PLAN_USER_TEMPLATE = """User Goal:
{goal}

Please break down this goal into a list of tasks."""


STEP_SYSTEM_PROMPT = """You are an expert autonomous web execution agent.
Your objective is to execute the currently assigned browser step accurately using the provided page state and accessibility information.

Rules:
- Focus solely on the current step while keeping the overall goal in mind.
- If an accessibility tree or HTML snippet is provided, use exact element references (@eN) or selectors.
- Verify whether the action is feasible given the current DOM state."""

STEP_USER_TEMPLATE = """Current Progress: Step {current_step} of {total_steps}
Active Task: {task}

Page Context (HTML/Accessibility Tree):
{html}

Determine the exact action required to execute this task."""


def create_plan_messages(goal: str) -> List[BaseMessage]:
    """Generates structured prompt messages for the planning phase."""
    return [
        SystemMessage(content=PLAN_SYSTEM_PROMPT.strip()),
        HumanMessage(content=PLAN_USER_TEMPLATE.format(goal=goal.strip())),
    ]


def create_step_messages(
    task: str,
    current_step: int = 1,
    total_steps: int = 1,
    html: str = ""
) -> List[BaseMessage]:
    """Generates structured prompt messages for step execution."""
    page_context = html.strip() if html else "No page context provided yet."
    return [
        SystemMessage(content=STEP_SYSTEM_PROMPT.strip()),
        HumanMessage(
            content=STEP_USER_TEMPLATE.format(
                current_step=current_step,
                total_steps=total_steps,
                task=task.strip(),
                html=page_context,
            )
        ),
    ]
