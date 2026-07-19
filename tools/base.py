from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Any, Type, Callable
from pydantic import BaseModel

class BaseTool(ABC):
    """
    Base class for every tool.
    """
    name: str
    description: str
    input_schema: Type[BaseModel]

    async def __call__(self, **kwargs) -> Any:
        validated_inputs = self.input_schema(**kwargs)
        return await self.execute(validated_inputs)

    @abstractmethod
    async def execute(self, inputs: BaseModel) -> Any:
        raise NotImplementedError

class DynamicTool(BaseTool):
    """
    Adapter that wraps a class method or function into a valid BaseTool instance.
    This ensures LLMs can read its schema metadata seamlessly.
    """
    def __init__(self, name: str, description: str, input_schema: Type[BaseModel], func: Callable):
        self.name = name
        self.description = description
        self.input_schema = input_schema
        self.func = func

    async def execute(self, inputs: BaseModel) -> Any:
        return await self.func(inputs)

def tool(name: str, description: str, schema: Type[BaseModel]):
    """Decorator to tag and describe methods within a multi-tool class."""
    def decorator(func: Callable):
        func._tool_meta = {"name": name, "description": description, "schema": schema}
        return func
    return decorator