"""MCP server configuration.

Servers are described in a JSON file using the familiar ``mcpServers`` layout::

    {
      "mcpServers": {
        "xebo_uat": {
          "url": "https://example.com/mcp",
          "auth": "oauth"
        },
        "files": {
          "command": "npx",
          "args": ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"]
        }
      }
    }

A server with ``url`` uses Streamable HTTP; one with ``command`` runs as a stdio
subprocess. ``${VAR}`` anywhere in a string value is replaced by that environment
variable, so secrets (bearer tokens, API keys) stay out of the file.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


DEFER_THRESHOLD = 20
"""Servers with more tools than this defer them unless configured otherwise."""


class MCPServerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    """Short identifier; also the default tool-name prefix."""

    # Streamable HTTP
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    auth: Literal["none", "bearer", "oauth"] = "none"
    bearer_token: str | None = None
    oauth_scope: str | None = None
    oauth_callback_port: int = 33418

    # stdio
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] | None = None
    cwd: str | None = None

    # Behaviour
    enabled: bool = True
    tool_prefix: str | None = None
    """Prefix for registered tool names. Defaults to ``name``; ``""`` disables it."""
    include_tools: list[str] | None = None
    exclude_tools: list[str] = Field(default_factory=list)
    defer_loading: bool | None = None
    """Hide this server's tools until the agent's search_tools finds them.
    ``None`` (default) defers automatically when the server has more than
    ``DEFER_THRESHOLD`` tools; ``true``/``false`` force it."""
    connect_timeout: float = 30.0
    call_timeout: float | None = 120.0

    @model_validator(mode="after")
    def _check_transport(self) -> MCPServerConfig:
        if bool(self.url) == bool(self.command):
            raise ValueError(f"MCP server '{self.name}': set exactly one of 'url' or 'command'")
        if self.auth == "bearer" and not self.bearer_token:
            raise ValueError(f"MCP server '{self.name}': auth 'bearer' needs 'bearer_token'")
        if self.command and self.auth != "none":
            raise ValueError(f"MCP server '{self.name}': auth applies to 'url' servers only")
        return self

    @property
    def transport(self) -> Literal["http", "stdio"]:
        return "http" if self.url else "stdio"

    @property
    def prefix(self) -> str:
        return self.name if self.tool_prefix is None else self.tool_prefix

    def defers(self, tool_count: int) -> bool:
        if self.defer_loading is not None:
            return self.defer_loading
        return tool_count > DEFER_THRESHOLD

    def wants_tool(self, tool_name: str) -> bool:
        if tool_name in self.exclude_tools:
            return False
        return self.include_tools is None or tool_name in self.include_tools


def _expand_env(value: Any) -> Any:
    if isinstance(value, str):

        def replace(match: re.Match[str]) -> str:
            var = match.group(1)
            if var not in os.environ:
                raise ValueError(f"environment variable '{var}' referenced in MCP config is not set")
            return os.environ[var]

        return _ENV_PATTERN.sub(replace, value)
    if isinstance(value, dict):
        return {key: _expand_env(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_expand_env(item) for item in value]
    return value


def parse_config(data: dict[str, Any]) -> list[MCPServerConfig]:
    """Parse an ``{"mcpServers": {...}}`` mapping into server configs."""
    servers = data.get("mcpServers", data.get("servers"))
    if not isinstance(servers, dict):
        raise ValueError("MCP config must contain an 'mcpServers' object")
    configs = []
    for name, raw in servers.items():
        if not isinstance(raw, dict):
            raise ValueError(f"MCP server '{name}' must be an object")
        # Only expand variables for enabled servers, so a disabled entry can
        # reference a secret that is not set on this machine.
        if raw.get("enabled", True):
            raw = _expand_env(raw)
        configs.append(MCPServerConfig(**{**raw, "name": name}))
    return configs


def load_config(path: str | Path) -> list[MCPServerConfig]:
    """Load server configs from a JSON file."""
    with open(path, encoding="utf-8") as handle:
        return parse_config(json.load(handle))
