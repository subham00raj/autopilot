"""Turn MCP tools into Autopilot tools the agent's ToolRegistry can run."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

import jsonschema
from mcp import types

MAX_TOOL_NAME = 64  # OpenAI function names: ^[a-zA-Z0-9_-]{1,64}$
_INVALID_NAME_CHARS = re.compile(r"[^a-zA-Z0-9_-]")


class MCPToolError(RuntimeError):
    """Transport-level failure calling an MCP tool (not a tool-reported error)."""


def tool_name(prefix: str, name: str) -> str:
    """Model-facing tool name: ``<prefix>__<name>``, sanitised and at most 64 chars.

    Names that would exceed the limit are truncated and suffixed with a short
    hash so two long names never collide.
    """
    raw = f"{prefix}__{name}" if prefix else name
    clean = _INVALID_NAME_CHARS.sub("_", raw)
    if len(clean) <= MAX_TOOL_NAME:
        return clean
    digest = hashlib.sha256(raw.encode()).hexdigest()[:8]
    return f"{clean[: MAX_TOOL_NAME - 9]}_{digest}"


def normalize_schema(schema: dict[str, Any] | None) -> dict[str, Any]:
    """Make an MCP input schema acceptable as a function-tool ``parameters`` object."""
    result = copy.deepcopy(schema) if schema else {}
    result.pop("$schema", None)
    if result.get("type") != "object":
        result["type"] = "object"
    result.setdefault("properties", {})
    return result


def _content_to_text(block: Any) -> str:
    if isinstance(block, types.TextContent):
        return block.text
    if isinstance(block, types.ImageContent):
        return f"[image: {block.mime_type}, {len(block.data) * 3 // 4} bytes, not shown]"
    if isinstance(block, types.AudioContent):
        return f"[audio: {block.mime_type}, not shown]"
    if isinstance(block, types.ResourceLink):
        return f"[resource link: {block.name} {block.uri}]"
    if isinstance(block, types.EmbeddedResource):
        resource = block.resource
        if isinstance(resource, types.TextResourceContents):
            return f"[resource {resource.uri}]\n{resource.text}"
        return f"[binary resource {resource.uri}, {resource.mime_type or 'unknown type'}, not shown]"
    return f"[unsupported content: {getattr(block, 'type', type(block).__name__)}]"


def result_to_text(result: types.CallToolResult) -> str:
    """Flatten an MCP tool result into model-readable text.

    Text blocks are kept verbatim; structured content is included as JSON only
    when no text block already carries it. Binary content is described rather
    than inlined, so base64 payloads never flood the context window.
    """
    parts = [_content_to_text(block) for block in result.content]
    if result.structured_content is not None and not any(
        isinstance(block, types.TextContent) for block in result.content
    ):
        parts.append(json.dumps(result.structured_content, ensure_ascii=False, default=str))
    text = "\n".join(part for part in parts if part) or "(no output)"
    if result.is_error:
        # Returned, not raised: the tool ran and reported a failure. Raising would
        # make the agent retry, which is unsafe for tools with side effects.
        return f"Tool reported an error: {text}"
    return text


CallFn = Callable[[str, dict[str, Any]], Awaitable[types.CallToolResult]]


def make_tool(
    server: str,
    prefix: str,
    mcp_tool: types.Tool,
    call: CallFn,
    *,
    defer_loading: bool = False,
) -> Callable[..., Any]:
    """Build an async callable carrying the metadata ToolRegistry expects."""
    name = tool_name(prefix, mcp_tool.name)
    schema = normalize_schema(mcp_tool.input_schema)
    validator = jsonschema.Draft202012Validator(schema)
    annotations = mcp_tool.annotations
    read_only = bool(annotations and annotations.read_only_hint)

    async def run(**kwargs: Any) -> str:
        return result_to_text(await call(mcp_tool.name, kwargs))

    def validate(raw: dict[str, Any]) -> dict[str, Any]:
        errors = sorted(validator.iter_errors(raw), key=lambda e: list(e.path))
        if errors:
            details = "; ".join(
                f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in errors[:5]
            )
            raise ValueError(f"invalid arguments for tool '{name}': {details}")
        return raw

    description = mcp_tool.description or mcp_tool.title or mcp_tool.name
    run.__name__ = name
    run.__doc__ = description
    setattr(
        run,
        "_tool_meta",
        {
            "type": "function",
            "name": name,
            "description": description,
            "parameters": schema,
            "defer_loading": defer_loading,
            # MCP schemas usually have optional fields, which strict mode rejects.
            "strict": False,
            "is_read_only": read_only,
            "requires_permission": not read_only,
            "mcp_server": server,
            "mcp_tool": mcp_tool.name,
        },
    )
    setattr(run, "_tool_validator", validate)
    return run
