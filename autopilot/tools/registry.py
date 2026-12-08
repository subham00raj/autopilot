from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import Callable, Iterator
from typing import Any, cast

from pydantic import BaseModel


class ToolRegistry:
    _default_tools: dict[str, Callable[..., Any]] = {}

    def __init__(
        self,
        tools: list[Callable[..., Any]] | None = None,
        *,
        isolated: bool = False,
    ) -> None:
        self._tools = {} if isolated else ToolRegistry._default_tools
        if tools is not None:
            for tool in tools:
                self.register(tool)

    def register(self, func: Callable[..., Any]) -> Callable[..., Any]:
        metadata = getattr(func, "_tool_meta", None)
        if metadata is None:
            raise ValueError(f"{func.__name__} is not decorated with @tool")

        name = metadata["name"]
        existing = self._tools.get(name)
        if existing is not None:
            if existing is func:
                return func
            raise ValueError(f"tool '{name}' already registered with a different callable")

        self._tools[name] = func
        return func

    def unregister(self, name: str) -> None:
        """Remove a tool by name (no-op if it is not registered)."""
        self._tools.pop(name, None)

    def get(self, name: str) -> Callable[..., Any]:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise KeyError(f"unknown tool '{name}'") from exc

    def args_model(self, name: str) -> type[BaseModel]:
        """Return the Pydantic model used to validate tool arguments."""
        func = self.get(name)
        try:
            return cast(type[BaseModel], getattr(func, "_tool_args_model"))
        except AttributeError as exc:
            raise ValueError(f"tool '{name}' has no argument model") from exc

    def validate_arguments(
        self,
        name: str,
        arguments: str | dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Parse and validate a tool's arguments exactly once at the boundary."""
        if arguments is None or arguments == "":
            raw: Any = {}
        elif isinstance(arguments, str):
            try:
                raw = json.loads(arguments)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"invalid JSON arguments for tool '{name}': {exc.msg} "
                    f"(line {exc.lineno}, column {exc.colno})"
                ) from exc
        elif isinstance(arguments, dict):
            raw = arguments
        else:
            raise TypeError(f"arguments for tool '{name}' must be a JSON string, dict, or None")

        if not isinstance(raw, dict):
            raise ValueError(f"arguments for tool '{name}' must decode to a JSON object")

        # Tools defined by a JSON Schema (e.g. MCP tools) bring their own validator
        # instead of a Pydantic model built from a Python signature.
        validator = getattr(self.get(name), "_tool_validator", None)
        if validator is not None:
            return cast(dict[str, Any], validator(raw))

        model = self.args_model(name)
        validated = model.model_validate(raw, strict=True)
        return validated.model_dump(mode="python")

    def execute(
        self,
        name: str,
        arguments: str | dict[str, Any] | None = None,
    ) -> Any:
        """Validate arguments and execute a synchronous tool."""
        func = self.get(name)
        if inspect.iscoroutinefunction(func):
            raise TypeError(f"tool '{name}' is async; use aexecute() instead")

        kwargs = self.validate_arguments(name, arguments)
        return func(**kwargs)

    def execute_validated(self, name: str, kwargs: dict[str, Any]) -> Any:
        """Execute a tool using arguments that were already validated."""
        func = self.get(name)
        if inspect.iscoroutinefunction(func):
            raise TypeError(f"tool '{name}' is async; use aexecute_validated() instead")
        return func(**kwargs)

    async def aexecute(
        self,
        name: str,
        arguments: str | dict[str, Any] | None = None,
    ) -> Any:
        """Validate arguments and execute either sync or async tools."""
        kwargs = self.validate_arguments(name, arguments)
        return await self.aexecute_validated(name, kwargs)

    async def aexecute_validated(self, name: str, kwargs: dict[str, Any]) -> Any:
        """Execute a tool using arguments that were already validated."""
        func = self.get(name)
        result = (
            func(**kwargs)
            if inspect.iscoroutinefunction(func)
            else await asyncio.to_thread(func, **kwargs)
        )
        if inspect.isawaitable(result):
            return await result
        return result

    def has(self, name: str) -> bool:
        return name in self._tools

    def names(self) -> list[str]:
        return list(self._tools)

    def as_list(self) -> list[dict[str, Any]]:
        return [getattr(func, "_tool_meta") for func in self._tools.values()]

    def describe(self) -> str:
        sections: list[str] = []
        for func in self._tools.values():
            meta = getattr(func, "_tool_meta")
            lines = [
                f"Tool: {meta['name']}",
                f"Purpose: {meta['description']}",
            ]
            properties = meta["parameters"].get("properties", {})
            required = set(meta["parameters"].get("required", []))

            if properties:
                lines.append("Arguments:")
                for argument_name, schema in properties.items():
                    arg_type = schema.get("type", "any")
                    desc = schema.get("description", "")
                    requirement = "required" if argument_name in required else "optional"
                    lines.append(f"  - {argument_name} ({arg_type}, {requirement}): {desc}")
            else:
                lines.append("Arguments: None")

            sections.append("\n".join(lines))

        return "\n\n".join(sections)

    def __iter__(self) -> Iterator[Callable[..., Any]]:
        return iter(self._tools.values())

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: str) -> bool:
        return name in self._tools
