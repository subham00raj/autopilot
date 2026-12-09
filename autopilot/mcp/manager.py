"""Connect to MCP servers and expose their tools through a ToolRegistry."""

from __future__ import annotations

import asyncio
import sys
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx2
from mcp import types
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp.types import Implementation

from autopilot.logger import get_logger
from autopilot.mcp.adapter import MCPToolError, make_tool
from autopilot.mcp.auth import build_oauth_provider
from autopilot.mcp.config import MCPServerConfig, load_config
from autopilot.tools.registry import ToolRegistry

logger = get_logger(__name__)


def _describe(error: BaseException) -> str:
    """The real errors inside an ExceptionGroup, not 'unhandled errors in a TaskGroup'."""
    if isinstance(error, BaseExceptionGroup):
        return "; ".join(_describe(e) for e in error.exceptions)
    return f"{type(error).__name__}: {error}"

CLIENT_INFO = Implementation(name="autopilot", version="0.1.0")


@dataclass
class MCPServerStatus:
    name: str
    connected: bool = False
    tools: list[str] = field(default_factory=list)
    error: str | None = None
    server_name: str | None = None
    instructions: str | None = None
    deferred: bool = False
    """Tools are hidden until the agent's search_tools loads them."""


class MCPConnection:
    """One live connection to one MCP server."""

    def __init__(self, config: MCPServerConfig) -> None:
        self.config = config
        self.client: Client | None = None
        self.tools: list[types.Tool] = []

    def _transport(self) -> Any:
        config = self.config
        if config.transport == "stdio":
            assert config.command is not None
            params = StdioServerParameters(
                command=config.command, args=config.args, env=config.env, cwd=config.cwd
            )
            return stdio_client(params, errlog=sys.stderr)

        assert config.url is not None
        headers = dict(config.headers)
        auth: httpx2.Auth | None = None
        if config.auth == "bearer":
            headers["Authorization"] = f"Bearer {config.bearer_token}"
        elif config.auth == "oauth":
            auth = build_oauth_provider(config)
        http_client = create_mcp_http_client(headers=headers or None, auth=auth)
        return _OwnedHTTPTransport(config.url, http_client)

    async def connect(self, stack: AsyncExitStack) -> None:
        client = Client(
            self._transport(),
            client_info=CLIENT_INFO,
            read_timeout_seconds=self.config.call_timeout,
        )
        async with asyncio.timeout(self.config.connect_timeout):
            self.client = await stack.enter_async_context(client)
            self.tools = await self._list_tools()

    async def _list_tools(self) -> list[types.Tool]:
        assert self.client is not None
        tools: list[types.Tool] = []
        cursor: str | None = None
        while True:
            page = await self.client.list_tools(cursor=cursor)
            tools.extend(page.tools)
            cursor = page.next_cursor
            if not cursor:
                return tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> types.CallToolResult:
        if self.client is None:
            raise MCPToolError(f"MCP server '{self.config.name}' is not connected")
        try:
            return await self.client.call_tool(name, arguments)
        except Exception as error:
            raise MCPToolError(
                f"MCP server '{self.config.name}' failed calling '{name}': "
                f"{error or type(error).__name__}"
            ) from error


class _OwnedHTTPTransport:
    """Streamable HTTP transport that also closes the httpx client it was given."""

    def __init__(self, url: str, http_client: httpx2.AsyncClient) -> None:
        self._url = url
        self._http = http_client
        self._stack = AsyncExitStack()

    async def __aenter__(self) -> Any:
        await self._stack.enter_async_context(self._http)
        return await self._stack.enter_async_context(
            streamable_http_client(self._url, http_client=self._http)
        )

    async def __aexit__(self, *exc: Any) -> bool | None:
        return await self._stack.__aexit__(*exc)


class MCPManager:
    """Owns MCP connections for the lifetime of an ``async with`` block and
    registers every server's tools in ``registry``.

    One failing server is logged and skipped, so the agent still starts with
    the others. Enter and exit in the same task: the MCP SDK uses anyio
    cancel scopes, which must not cross tasks.

        registry = ToolRegistry(isolated=True)
        async with MCPManager.from_file("mcp.json", registry) as mcp:
            agent = Agent(model, tools=registry.as_list(), registry=registry)
            await agent.arun("...")
    """

    def __init__(
        self,
        servers: list[MCPServerConfig],
        registry: ToolRegistry | None = None,
        *,
        raise_on_error: bool = False,
    ) -> None:
        names = [server.name for server in servers]
        if len(names) != len(set(names)):
            raise ValueError("MCP server names must be unique")
        self.servers = [server for server in servers if server.enabled]
        self.registry = registry if registry is not None else ToolRegistry(isolated=True)
        self.raise_on_error = raise_on_error
        self.connections: dict[str, MCPConnection] = {}
        self.status: dict[str, MCPServerStatus] = {}
        self._registered: list[str] = []
        self._stack: AsyncExitStack | None = None

    @classmethod
    def from_file(
        cls, path: str | Path, registry: ToolRegistry | None = None, **kwargs: Any
    ) -> MCPManager:
        return cls(load_config(path), registry, **kwargs)

    async def __aenter__(self) -> MCPManager:
        self._stack = AsyncExitStack()
        try:
            for server in self.servers:
                await self._connect(server)
        except BaseException:
            await self.__aexit__(*sys.exc_info())
            raise
        return self

    async def _connect(self, server: MCPServerConfig) -> None:
        assert self._stack is not None
        status = MCPServerStatus(name=server.name)
        self.status[server.name] = status
        connection = MCPConnection(server)
        # Each server gets its own stack so a failed connect unwinds only itself.
        server_stack = AsyncExitStack()
        try:
            await connection.connect(server_stack)
        except Exception as error:
            await server_stack.aclose()
            status.error = _describe(error)
            logger.error(
                "MCP server '%s' failed to connect: %s", server.name, status.error, exc_info=error
            )
            if self.raise_on_error:
                raise
            return
        self._stack.push_async_callback(server_stack.aclose)

        assert connection.client is not None
        info = connection.client.server_info
        status.server_name = info.name if info else None
        status.instructions = connection.client.instructions
        status.connected = True
        self.connections[server.name] = connection

        wanted = [t for t in connection.tools if server.wants_tool(t.name)]
        status.deferred = server.defers(len(wanted))
        for mcp_tool in wanted:
            func = make_tool(
                server.name,
                server.prefix,
                mcp_tool,
                connection.call_tool,
                defer_loading=status.deferred,
            )
            name = func._tool_meta["name"]  # type: ignore[attr-defined]
            if self.registry.has(name):
                logger.warning("MCP tool '%s' skipped: name already registered", name)
                continue
            self.registry.register(func)
            self._registered.append(name)
            status.tools.append(name)
        logger.info(
            "MCP server '%s' connected: %d tool(s)%s",
            server.name,
            len(status.tools),
            " (deferred: loaded on demand via search_tools)" if status.deferred else "",
        )

    async def __aexit__(self, *exc: Any) -> None:
        for name in self._registered:
            self.registry.unregister(name)
        self._registered.clear()
        self.connections.clear()
        if self._stack is not None:
            stack, self._stack = self._stack, None
            await stack.aclose()

    def tools(self) -> list[dict[str, Any]]:
        """Tool specs for the MCP tools only (pass to ``Agent(tools=...)``)."""
        return [self.registry.get(name)._tool_meta for name in self._registered]  # type: ignore[attr-defined]

    def instructions(self) -> str:
        """Server-provided usage instructions, for appending to a system prompt."""
        blocks = [
            f"## {status.name}\n{status.instructions.strip()}"
            for status in self.status.values()
            if status.connected and status.instructions
        ]
        return "\n\n".join(blocks)
