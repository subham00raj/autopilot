import json
import sys
from pathlib import Path
from typing import Any

import pytest
from mcp import types

from autopilot.agent.agent import Agent
from autopilot.llm.base import BaseChatModel
from autopilot.llm.message import AssistantMessage, ToolCall, ToolMessage
from autopilot.llm.types import StreamEvent
from autopilot.mcp import MCPManager, MCPServerConfig, parse_config, result_to_text, tool_name
from autopilot.tools.registry import ToolRegistry

SERVER = str(Path(__file__).with_name("mcp_test_server.py"))


def stdio_config(**overrides: Any) -> MCPServerConfig:
    return MCPServerConfig(name="test", command=sys.executable, args=[SERVER], **overrides)


# ---------------------------------------------------------------- config


def test_parse_config_expands_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XEBO_TOKEN", "secret")
    [server] = parse_config(
        {"mcpServers": {"x": {"url": "https://h/mcp", "auth": "bearer", "bearer_token": "${XEBO_TOKEN}"}}}
    )
    assert server.transport == "http"
    assert server.bearer_token == "secret"


def test_parse_config_missing_env_fails() -> None:
    with pytest.raises(ValueError, match="NOPE_NOT_SET"):
        parse_config({"mcpServers": {"x": {"url": "https://h/${NOPE_NOT_SET}"}}})


def test_disabled_server_does_not_need_env() -> None:
    [server] = parse_config({"mcpServers": {"x": {"url": "${NOPE_NOT_SET}", "enabled": False}}})
    assert not server.enabled


def test_config_requires_one_transport() -> None:
    with pytest.raises(ValueError):
        MCPServerConfig(name="x")
    with pytest.raises(ValueError):
        MCPServerConfig(name="x", url="https://h", command="cmd")


# ---------------------------------------------------------------- adapter


def test_tool_name_is_sanitised_and_bounded() -> None:
    assert tool_name("xebo uat", "list.surveys") == "xebo_uat__list_surveys"
    long_a = tool_name("srv", "a" * 100)
    long_b = tool_name("srv", "a" * 99 + "b")
    assert len(long_a) == 64 and long_a != long_b


def test_result_to_text_handles_errors_and_binary() -> None:
    result = types.CallToolResult(
        content=[
            types.TextContent(type="text", text="boom"),
            types.ImageContent(type="image", data="aGVsbG8=", mime_type="image/png"),
        ],
        is_error=True,
    )
    text = result_to_text(result)
    assert text.startswith("Tool reported an error: boom")
    assert "aGVsbG8=" not in text


def test_structured_content_used_when_no_text() -> None:
    result = types.CallToolResult(content=[], structured_content={"n": 1})
    assert json.loads(result_to_text(result)) == {"n": 1}


# ---------------------------------------------------------------- live stdio server


async def test_manager_registers_and_calls_tools() -> None:
    registry = ToolRegistry(isolated=True)
    async with MCPManager([stdio_config()], registry) as mcp:
        assert mcp.status["test"].connected
        assert set(registry.names()) == {"test__add", "test__greet", "test__fail"}
        assert "Use add" in mcp.instructions()

        add_meta = registry.get("test__add")._tool_meta
        assert add_meta["is_read_only"] and not add_meta["requires_permission"]
        assert registry.get("test__greet")._tool_meta["requires_permission"]

        assert await registry.aexecute("test__add", '{"a": 2, "b": 3}') == "5"
        assert await registry.aexecute("test__greet", {"name": "Ada"}) == "Hello, Ada."
        assert (await registry.aexecute("test__fail", {"reason": "nope"})).startswith(
            "Tool reported an error"
        )
        with pytest.raises(ValueError, match="invalid arguments"):
            registry.validate_arguments("test__add", {"a": "two", "b": 3})

    # Tools are removed once the connection closes.
    assert len(registry) == 0


async def test_include_exclude_and_prefix() -> None:
    registry = ToolRegistry(isolated=True)
    config = stdio_config(tool_prefix="", include_tools=["add", "greet"], exclude_tools=["greet"])
    async with MCPManager([config], registry):
        assert registry.names() == ["add"]


async def test_failed_server_is_skipped() -> None:
    registry = ToolRegistry(isolated=True)
    broken = MCPServerConfig(name="broken", command="/nonexistent/mcp-server")
    async with MCPManager([broken, stdio_config()], registry) as mcp:
        assert not mcp.status["broken"].connected and mcp.status["broken"].error
        assert mcp.status["test"].connected


# ---------------------------------------------------------------- agent integration


class ScriptedModel(BaseChatModel):
    """Calls test__add once, then answers with the tool result."""

    def __init__(self) -> None:
        super().__init__(model="scripted", api_key="unused")
        self.seen_tools: list[str] = []

    async def astream(self, messages: Any, output_format: Any = None, tools: Any = None, **kwargs: Any):
        self.seen_tools = [t["name"] for t in tools or []]
        last = messages[-1]
        if isinstance(last, ToolMessage):
            reply = AssistantMessage(content=f"The sum is {last.content}.")
        else:
            reply = AssistantMessage(
                tool_calls=[ToolCall(id="c1", name="test__add", arguments='{"a": 40, "b": 2}')]
            )
        yield StreamEvent(type="completed", data=reply)


async def test_agent_uses_mcp_tools() -> None:
    registry = ToolRegistry(isolated=True)
    async with MCPManager([stdio_config()], registry) as mcp:
        model = ScriptedModel()
        agent = Agent(model, tools=mcp.tools(), registry=registry)
        result = await agent.arun("what is 40 + 2?")
    assert "test__add" in model.seen_tools
    assert result.output == "The sum is 42."
