from dataclasses import dataclass

from autopilot.memory.base import BaseMemory
from autopilot.memory.episodic import Episode, EpisodicMemory
from autopilot.memory.procedural import Procedure, ProceduralMemory
from autopilot.memory.semantic import Fact, SemanticMemory
from autopilot.memory.store import DEFAULT_DB_PATH, get_connection
from autopilot.memory.working import WorkingItem, WorkingMemory

__all__ = [
    "BaseMemory",
    "Episode",
    "EpisodicMemory",
    "Procedure",
    "ProceduralMemory",
    "Fact",
    "SemanticMemory",
    "WorkingItem",
    "WorkingMemory",
    "AgentMemory",
    "create_default_memory",
]


@dataclass
class AgentMemory:
    """Bundles all four memory types behind one shared SQLite connection."""
    working: WorkingMemory
    episodic: EpisodicMemory
    semantic: SemanticMemory
    procedural: ProceduralMemory


def create_default_memory(session_id: str = "default", db_path: str = DEFAULT_DB_PATH) -> AgentMemory:
    conn = get_connection(db_path)
    return AgentMemory(
        working=WorkingMemory(session_id=session_id, conn=conn),
        episodic=EpisodicMemory(conn=conn),
        semantic=SemanticMemory(conn=conn),
        procedural=ProceduralMemory(conn=conn),
    )
