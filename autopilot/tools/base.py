from __future__ import annotations

import inspect
from typing import Any, Callable, TypeVar, get_type_hints, overload

from pydantic import BaseModel, ConfigDict, create_model

from autopilot.tools.registry import ToolRegistry

F = TypeVar("F", bound=Callable[..., Any])


def _strict_schema(schema: Any) -> Any:
    """Normalize every object schema for strict function calling."""
    if isinstance(schema, dict):
        result = {key: _strict_schema(value) for key, value in schema.items()}

        if result.get("type") == "object" or "properties" in result:
            result["additionalProperties"] = False
            properties = result.get("properties")
            if isinstance(properties, dict):
                result["required"] = list(properties)

        return result

    if isinstance(schema, list):
        return [_strict_schema(item) for item in schema]

    return schema


def _build_args_model(func: Callable[..., Any], *, strict: bool) -> type[BaseModel]:
    signature = inspect.signature(func)

    try:
        hints = get_type_hints(func, include_extras=True)
    except NameError, TypeError:
        hints = {}

    fields: dict[str, Any] = {}
    for parameter in signature.parameters.values():
        if parameter.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            raise TypeError(
                f"tool '{func.__name__}' cannot use *args or **kwargs; "
                "declare explicit parameters instead"
            )

        annotation = hints.get(parameter.name, parameter.annotation)
        if annotation is inspect.Parameter.empty:
            annotation = Any

        default = (
            ... if strict or parameter.default is inspect.Parameter.empty else parameter.default
        )
        fields[parameter.name] = (annotation, default)

    return create_model(f"{func.__name__}Args", __config__=ConfigDict(extra="forbid"), **fields)


@overload
def tool(
    func: F,
    *,
    name: str | None = None,
    defer_loading: bool = False,
    strict: bool = True,
    registry: ToolRegistry | None = None,
    is_read_only: bool = False,
    requires_permission: bool = True,
) -> F: ...


@overload
def tool(
    func: None = None,
    *,
    name: str | None = None,
    defer_loading: bool = False,
    strict: bool = True,
    registry: ToolRegistry | None = None,
    is_read_only: bool = False,
    requires_permission: bool = True,
) -> Callable[[F], F]: ...


def tool(
    func: F | None = None,
    *,
    name: str | None = None,
    defer_loading: bool = False,
    strict: bool = True,
    registry: ToolRegistry | None = None,
    is_read_only: bool = False,
    requires_permission: bool = True,
) -> F | Callable[[F], F]:
    """Decorate a callable as an LLM function tool and register it."""

    def decorator(target: F) -> F:
        description = inspect.getdoc(target)
        if not description:
            raise ValueError(f"{target.__name__} must have a docstring")

        args_model = _build_args_model(target, strict=strict)
        schema = args_model.model_json_schema()
        if strict:
            schema = _strict_schema(schema)

        setattr(
            target,
            "_tool_meta",
            {
                "type": "function",
                "name": name or target.__name__,
                "description": description,
                "parameters": schema,
                "defer_loading": defer_loading,
                "strict": strict,
                "is_read_only": is_read_only,
                "requires_permission": requires_permission,
            },
        )
        setattr(target, "_tool_args_model", args_model)

        target_registry = registry if registry is not None else ToolRegistry()
        target_registry.register(target)
        return target

    return decorator(func) if func is not None else decorator
