from typing import Callable, Dict, List


class ToolRegistry:

    def __init__(self, tools=None):
        self._tools: Dict[str, Callable] = {}
        if tools is not None:
            for tool in tools:
                self.register(tool)

    def register(self, func: Callable):
        if not hasattr(func, "_tool_meta"):
            raise ValueError(f"{func.__name__} is not decorated with @tool")
        name = func._tool_meta["name"]
        if name in self._tools:
            raise ValueError(f"tool '{name}' already registered")
        self._tools[name] = func
        return func

    def get(self, name: str) -> Callable:
        if name not in self._tools:
            raise KeyError(f"unknown tool '{name}'")
        return self._tools[name]

    def args_model(self, name: str):
        """Return the pydantic model used to validate/coerce arguments for a tool."""
        return self.get(name)._tool_args_model

    def has(self, name: str) -> bool:
        return name in self._tools

    def names(self) -> List[str]:
        return list(self._tools.keys())

    def as_list(self) -> List[dict]:
        return [func._tool_meta for func in self._tools.values()]

    def describe(self) -> str:
        sections = []
        for func in self._tools.values():
            meta = func._tool_meta
            lines = [
                f"Tool: {meta['name']}",
                f"Purpose: {meta['description']}",
            ]
            properties = meta["parameters"].get("properties", {})
            required = set(meta["parameters"].get("required", []))
            if properties:
                lines.append("Arguments:")
                for name, schema in properties.items():
                    arg_type = schema.get("type", "any")
                    desc = schema.get("description", "")
                    req = "required" if name in required else "optional"
                    lines.append(
                        f"  - {name} ({arg_type}, {req}): {desc}"
                    )
            else:
                lines.append("Arguments: None")
            if "returns" in meta:
                lines.append(f"Returns: {meta['returns']}")
            sections.append("\n".join(lines))
        return "\n\n".join(sections)

    def __iter__(self):
        return iter(self._tools.values())

    def __len__(self):
        return len(self._tools)

    def __contains__(self, name: str) -> bool:
        return name in self._tools


registry = ToolRegistry()