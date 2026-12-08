"""Model Context Protocol client: connect to MCP servers and expose their
tools to the Autopilot agent through a ToolRegistry."""

from autopilot.mcp.adapter import MCPToolError, result_to_text, tool_name
from autopilot.mcp.auth import FileTokenStorage, build_oauth_provider
from autopilot.mcp.config import MCPServerConfig, load_config, parse_config
from autopilot.mcp.manager import MCPConnection, MCPManager, MCPServerStatus

__all__ = [
    "FileTokenStorage",
    "MCPConnection",
    "MCPManager",
    "MCPServerConfig",
    "MCPServerStatus",
    "MCPToolError",
    "build_oauth_provider",
    "load_config",
    "parse_config",
    "result_to_text",
    "tool_name",
]
