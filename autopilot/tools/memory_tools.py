from typing import Optional

from autopilot.memory import AgentMemory, Fact
from autopilot.tools.base import tool

_memory: Optional[AgentMemory] = None


def bind_memory(memory: AgentMemory) -> None:
    """Called by ReActAgent so the `remember` tool below can reach the active memory store."""
    global _memory
    _memory = memory


@tool
async def remember(fact: str) -> str:
    """
    Save a fact worth recalling in future conversations (a user preference,
    a piece of learned information, a decision that was made).

    Args:
        fact: the fact to remember, written as a standalone statement.
    """
    if _memory is None:
        return "Memory is not configured for this agent - nothing was saved."
    await _memory.semantic.add(Fact(text=fact))
    return f"Remembered: {fact}"
