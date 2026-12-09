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

# Seconds to wait before each reconnect attempt after a connection drops.
RECONNECT_DELAYS = (5.0, 15.0, 60.0, 300.0)
# How long a stopping connection may take to close before it is cancelled.
STOP_GRACE = 5.0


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
    """One connection to one MCP server, held open by its own background task.

    The MCP SDK runs each transport in an anyio task group, and a failure
    there (a dropped stream, an OAuth sign-in that times out) cancels the task
    that opened it. Opening it in a dedicated task keeps that failure here:
    the server is marked disconnected and reconnected later, instead of
    cancelling whoever entered the manager (e.g. the web server's lifespan).
    """

    def __init__(self, config: MCPServerConfig, status: MCPServerStatus | None = None) -> None:
        self.config = config
        self.status = status or MCPServerStatus(name=config.name)
        self.client: Client | None = None
        self.tools: list[types.Tool] = []
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self._failures = 0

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

    async def start(self) -> None:
        """Connect in a background task. Returns once connected; raises if the
        first attempt fails (no retry then: the server is skipped)."""
        ready: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(self._supervise(ready), name=f"mcp-{self.config.name}")
        await ready

    async def stop(self) -> None:
        self._stop.set()
        task, self._task = self._task, None
        if task is None or task.done():
            return
        # A sign-in or reconnect wait does not watch the stop flag: cancel it.
        done, _ = await asyncio.wait({task}, timeout=STOP_GRACE)
        if not done:
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _supervise(self, ready: asyncio.Future[None]) -> None:
        while not self._stop.is_set():
            try:
                await self._hold(ready)
            except Exception as error:  # includes ExceptionGroup from the transport
                self.client = None
                if not ready.done():
                    ready.set_exception(error)  # first connect failed: caller logs it
                    return
                self.status.connected = False
                self.status.error = _describe(error)
                delay = RECONNECT_DELAYS[min(self._failures, len(RECONNECT_DELAYS) - 1)]
                self._failures += 1
                logger.error(
                    "MCP server '%s' disconnected: %s. Reconnecting in %.0fs.",
                    self.config.name, self.status.error, delay,
                )
                try:
                    await asyncio.wait_for(self._stop.wait(), delay)
                except TimeoutError:
                    continue
            finally:
                self.client = None
                if self.status.connected:
                    self.status.connected = False

    async def _hold(self, ready: asyncio.Future[None]) -> None:
        """Open the connection and keep it open until ``stop``."""
        async with AsyncExitStack() as stack:
            client = Client(
                self._transport(),
                client_info=CLIENT_INFO,
                read_timeout_seconds=self.config.call_timeout,
            )
            async with asyncio.timeout(self.config.connect_timeout):
                self.client = await stack.enter_async_context(client)
                self.tools = await self._list_tools()
            self.status.connected = True
            self.status.error = None
            if ready.done():
                logger.info("MCP server '%s' reconnected", self.config.name)
            else:
                ready.set_result(None)
            self._failures = 0
            await self._stop.wait()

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
            raise MCPToolError(
                f"MCP server '{self.config.name}' is not connected right now"
                + (f" ({self.status.error})" if self.status.error else "")
            )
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

    One server that fails to connect is logged and skipped, so the agent
    still starts with the others. A server that drops later keeps its tools
    registered (calls fail meanwhile) and reconnects in the background.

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
        self._all: list[MCPConnection] = []

    @classmethod
    def from_file(
        cls, path: str | Path, registry: ToolRegistry | None = None, **kwargs: Any
    ) -> MCPManager:
        return cls(load_config(path), registry, **kwargs)

    async def __aenter__(self) -> MCPManager:
        try:
            for server in self.servers:
                await self._connect(server)
        except BaseException:
            await self.__aexit__(*sys.exc_info())
            raise
        return self

    async def _connect(self, server: MCPServerConfig) -> None:
        status = MCPServerStatus(name=server.name)
        self.status[server.name] = status
        connection = MCPConnection(server, status)
        self._all.append(connection)
        try:
            await connection.start()
        except Exception as error:
            status.error = _describe(error)
            logger.error(
                "MCP server '%s' failed to connect: %s", server.name, status.error, exc_info=error
            )
            if self.raise_on_error:
                raise
            return

        assert connection.client is not None
        info = connection.client.server_info
        status.server_name = info.name if info else None
        status.instructions = connection.client.instructions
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
        connections, self._all = self._all, []
        await asyncio.gather(*(c.stop() for c in connections), return_exceptions=True)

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
