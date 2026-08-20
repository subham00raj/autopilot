from abc import ABC, abstractmethod
from typing import Any, Generic, TypeVar
from pydantic import BaseModel


T = TypeVar("T", bound=BaseModel)


class BaseMemory(ABC, Generic[T]):
    """
    Base interface for all agent memory types.

    Examples:
        - WorkingMemory
        - EpisodicMemory
        - SemanticMemory
        - ProceduralMemory
    """

    @abstractmethod
    async def add(self, memory: T) -> None:
        """Store a memory."""
        pass

    @abstractmethod
    async def get(self, memory_id: str) -> T | None:
        """Retrieve a specific memory by ID."""
        pass

    @abstractmethod
    async def search(
        self,
        query: str,
        limit: int = 5,
        **kwargs: Any,
    ) -> list[T]:
        """Retrieve memories relevant to a query."""
        pass

    @abstractmethod
    async def update(
        self,
        memory_id: str,
        memory: T,
    ) -> None:
        """Update an existing memory."""
        pass

    @abstractmethod
    async def delete(self, memory_id: str) -> None:
        """Delete a memory."""
        pass

    @abstractmethod
    async def clear(self) -> None:
        """Clear memories managed by this instance."""
        pass