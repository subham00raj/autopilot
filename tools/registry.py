from typing import Dict, List, Any
from tools.base import BaseTool, DynamicTool

class ToolRegistry:
    """
    Stores and manages all available tools.
    """

    def __init__(self):
        self._tools: Dict[str, BaseTool] = {}

    def register(self, tool: BaseTool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' is already registered.")

        self._tools[tool.name] = tool

    def unregister(self, name: str) -> None:
        self._tools.pop(name, None)

    def get(self, name: str) -> BaseTool:
        if name not in self._tools:
            raise KeyError(f"Tool '{name}' not found.")
        return self._tools[name]

    def exists(self, name: str) -> bool:
        return name in self._tools

    def list(self) -> List[str]:
        return list(self._tools.keys())

    async def execute(self, name: str, **kwargs):
        tool = self.get(name)
        return await tool(**kwargs)


def register_toolkit(registry: ToolRegistry, toolkit_instance: Any) -> None:
    """
    Discovers all @tool decorated methods in a multi-tool class instance,
    converts them into BaseTools, and signs them into the registry.
    """
    for attr_name in dir(toolkit_instance):
        attr = getattr(toolkit_instance, attr_name)
        if hasattr(attr, "_tool_meta"):
            meta = attr._tool_meta
            dynamic_tool = DynamicTool(
                name=meta["name"],
                description=meta["description"],
                input_schema=meta["schema"],
                func=attr
            )
            registry.register(dynamic_tool)