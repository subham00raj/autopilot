from typing import Any, Callable, TypeAlias

from autopilot.llm.message import AssistantMessage, ToolMessage
from autopilot.tools.registry import ToolRegistry

# A tool passed to `ainvoke`/`invoke`/`astream`/`stream` can be either a
# function decorated with `@tool` (from `autopilot.tools.base`) or an
# already-built spec dict in the same shape `@tool` produces.
ToolLike: TypeAlias = Callable[..., Any] | dict[str, Any]


def get_tool_spec(tool: ToolLike) -> dict[str, Any]:
    """
    Returns the canonical tool spec for a `@tool`-decorated function, or
    passes an already-built spec dict through unchanged.

    The canonical shape (produced by `autopilot.tools.base.tool`) is:
        {"type": "function", "name", "description", "parameters", "strict",
         "defer_loading"}
    — i.e. OpenAI's Responses API function-tool shape, which each provider's
    `serialize_tools` converts to its own wire format.
    """
    if isinstance(tool, dict):
        return tool

    meta = getattr(tool, "_tool_meta", None)
    if meta is None:
        name = getattr(tool, "__name__", repr(tool))
        raise ValueError(f"{name!r} is not decorated with @tool (no _tool_meta found)")
    return meta


def resolve_tools(tools: list[ToolLike] | None) -> list[dict[str, Any]] | None:
    """Normalizes a list of `@tool`-decorated functions and/or raw spec
    dicts into a list of canonical spec dicts. Returns None for an empty or
    missing list, so callers can `if tool_specs is not None: ...` cleanly."""
    if not tools:
        return None
    return [
        {
            k: v
            for k, v in get_tool_spec(t).items()
            if k not in {"is_read_only", "requires_permission"}
        }
        for t in tools
    ]


async def execute_tool_calls(
    assistant_message: AssistantMessage,
    registry: ToolRegistry | None = None,
) -> list[ToolMessage]:
    """
    Executes every `ToolCall` on `assistant_message` and returns the
    matching `ToolMessage`s, in the same order, ready to append to the
    conversation.

    This is a pure mechanical-boilerplate helper — it does not call the
    model again, decide how many rounds to run, or catch execution errors.
    Those are agent-policy decisions (retry, max iterations, turning a
    failure into a message the model can see) that belong in the caller
    (e.g. an agent loop), not here. A tool that raises will propagate.

    Uses `ToolRegistry.aexecute`, so both sync and async tools work.
    """
    registry = registry if registry is not None else ToolRegistry()
    results: list[ToolMessage] = []
    for tool_call in assistant_message.tool_calls:
        output = await registry.aexecute(tool_call.name, tool_call.arguments)
        results.append(ToolMessage(content=str(output), tool_call_id=tool_call.id))
    return results
