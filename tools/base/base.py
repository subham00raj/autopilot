from abc import ABC, abstractmethod
from typing import Any, Dict


class BaseTool(ABC):

    def __init__(self, name: str, description: str):
        self.name = name
        self.description = description

    @abstractmethod
    async def execute(self, inputs: Dict[str, Any]) -> Any:
        raise NotImplementedError(f"{self.__class__.__name__} must implement execute().")

    async def ainvoke(self, inputs: Dict[str, Any]) -> Any:
        return await self.execute(inputs)

    def __call__(self, inputs: Dict[str, Any]) -> Any:
        return self.ainvoke(inputs)

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(name='{self.name}', description='{self.description}')"
    

class EchoTool(BaseTool):
    def __init__(self):
        super().__init__(name="echo", description="Returns the given text.")

    async def execute(self, inputs: Dict[str, Any]) -> Any:
        return f"Echo: {inputs['text']}"