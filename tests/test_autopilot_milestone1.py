import asyncio
import json

import httpx
import pytest
from typer.testing import CliRunner

from autopilot.cli.main import app
from autopilot.core.chat import chat_turn
from autopilot.core.compat import from_legacy, to_legacy
from autopilot.core.events import Error, Stop, TextDelta, ToolCallEnd
from autopilot.core.messages import GenerationParams, Message, TextBlock, ToolDefinition
from autopilot.llm.message import (
    AssistantMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
    UserMessage,
)
from autopilot.memory.store import ConversationStore
from autopilot.providers.anthropic import AnthropicProvider
from autopilot.providers.capabilities import Capabilities, CapabilityRegistry, count_tokens
from autopilot.providers.fallback import FallbackParser
from autopilot.providers.ollama import OllamaProvider
from autopilot.providers.openai import OpenAIProvider
from autopilot.providers.routed import RoutedProvider
from autopilot.settings import load_config

PARAMS = GenerationParams(model="test")


def sse(*chunks):
    return "".join("data: " + (c if isinstance(c, str) else json.dumps(c)) + "\n\n" for c in chunks)


async def collect(provider, tools=()):
    return [
        e
        async for e in provider.stream(
            [Message(role="user", content=[TextBlock(text="hi")])], tools, "system", PARAMS
        )
    ]


@pytest.mark.asyncio
async def test_openai_fragmented_calls_and_usage():
    received = []

    def handler(request):
        received.append(json.loads(request.content))
        return httpx.Response(
            200,
            text=sse(
                {
                    "choices": [
                        {
                            "delta": {
                                "content": "Hi",
                                "reasoning_content": "think",
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "c",
                                        "function": {"name": "read", "arguments": '{"path":'},
                                    }
                                ],
                            }
                        }
                    ]
                },
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [{"index": 0, "function": {"arguments": '"a"}'}}]
                            },
                            "finish_reason": "tool_calls",
                        }
                    ]
                },
                {"choices": [], "usage": {"prompt_tokens": 2, "completion_tokens": 3}},
                "[DONE]",
            ),
        )

    events = await collect(OpenAIProvider("http://test/v1", transport=httpx.MockTransport(handler)))
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["Hi"]
    call = next(e.call for e in events if isinstance(e, ToolCallEnd))
    assert call.arguments == {"path": "a"}
    assert events[-1] == Stop(reason="tool_calls")
    assert received[0]["messages"][0]["role"] == "system"


@pytest.mark.asyncio
async def test_ollama_stream():
    chunks = [
        {
            "message": {
                "content": "hello",
                "thinking": "hmm",
                "tool_calls": [{"function": {"name": "read", "arguments": {"path": "a"}}}],
            }
        },
        {"done": True, "prompt_eval_count": 4, "eval_count": 5},
    ]
    provider = OllamaProvider(
        "http://test",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, text="\n".join(map(json.dumps, chunks)))
        ),
    )
    events = await collect(provider)
    assert events[0].text == "hello"
    assert any(isinstance(e, ToolCallEnd) for e in events)
    assert events[-1].type == "stop"


@pytest.mark.asyncio
async def test_anthropic_stream():
    chunks = [
        {"type": "message_start", "message": {"usage": {"input_tokens": 2}}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hi"}},
        {
            "type": "content_block_start",
            "index": 1,
            "content_block": {"type": "tool_use", "id": "c", "name": "read", "input": {}},
        },
        {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "input_json_delta", "partial_json": '{"path":"a"}'},
        },
        {"type": "content_block_stop", "index": 1},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "tool_use"},
            "usage": {"output_tokens": 5},
        },
        {"type": "message_stop"},
    ]
    events = await collect(
        AnthropicProvider(
            "http://test/v1",
            transport=httpx.MockTransport(lambda _: httpx.Response(200, text=sse(*chunks))),
        )
    )
    assert next(e.call for e in events if isinstance(e, ToolCallEnd)).arguments == {"path": "a"}
    assert events[-1] == Stop(reason="tool_use")


@pytest.mark.asyncio
async def test_retry_only_before_first_event():
    attempts = 0

    def handler(_):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return httpx.Response(503)
        return httpx.Response(
            200, text=sse({"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]})
        )

    events = await collect(
        OpenAIProvider("http://test", transport=httpx.MockTransport(handler), backoff=0)
    )
    assert attempts == 3 and events[-1].type == "stop"
    attempts = 0

    def partial(_):
        nonlocal attempts
        attempts += 1
        return httpx.Response(200, text=sse({"choices": [{"delta": {"content": "partial"}}]}))

    events = await collect(
        OpenAIProvider("http://test", transport=httpx.MockTransport(partial), backoff=0)
    )
    assert attempts == 1 and isinstance(events[-1], Error)


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", [OpenAIProvider, OllamaProvider, AnthropicProvider])
async def test_http_errors_are_redacted(provider):
    events = await collect(
        provider(
            "http://test",
            api_key="SECRET",
            transport=httpx.MockTransport(lambda _: httpx.Response(401, text="SECRET")),
        )
    )
    assert len(events) == 1 and isinstance(events[0], Error)
    assert "SECRET" not in events[0].model_dump_json()


class FakeProvider:
    def __init__(self, text="answer", failure=False):
        self.text, self.failure = text, failure
        self.histories = []

    async def stream(self, messages, tools, system, params):
        self.histories.append(messages)
        yield TextDelta(text=self.text)
        if self.failure:
            yield Error(code="oops", message="test error")
        else:
            yield Stop(reason="stop")


@pytest.mark.asyncio
async def test_persistence_resume_switch_and_branch(tmp_path):
    path = tmp_path / "history.db"
    store = ConversationStore(path)
    session = store.create()
    first = FakeProvider()
    events = [e async for e in chat_turn(store, session, first, "ollama", PARAMS, "one")]
    assert events[-1].payload.status == "completed"
    assert [e.sequence for e in events] == list(range(1, len(events) + 1))
    store.close()
    store = ConversationStore(path)
    second = FakeProvider("second")
    _ = [e async for e in chat_turn(store, session, second, "openai", PARAMS, "two")]
    assert [m.text for m in second.histories[0]] == ["one", "answer", "two"]
    old = store.history(session)
    fork = Message(role="user", parent_id=old[1].id, content=[TextBlock(text="edited")])
    store.append(session, fork)
    assert [m.text for m in store.history(session)] == ["one", "answer", "edited"]
    assert len(store.history(session, old[-1].id)) == 4
    assert store.events(session)[-1].payload.type == "run_finished"
    other = store.create()
    with pytest.raises(ValueError):
        store.append(other, Message(role="user", parent_id=fork.id, content=[]))
    with pytest.raises(KeyError):
        store.head("missing")
    store.close()


@pytest.mark.asyncio
async def test_failed_response_not_committed(tmp_path):
    store = ConversationStore(tmp_path / "h.db")
    session = store.create()
    events = [
        e
        async for e in chat_turn(
            store, session, FakeProvider(failure=True), "openai", PARAMS, "one"
        )
    ]
    assert events[-1].payload.status == "failed"
    assert len(store.history(session)) == 1
    assert any(e.payload.type == "text_delta" for e in store.events(session))
    store.close()


@pytest.mark.asyncio
async def test_cancellation_recorded(tmp_path):
    started = asyncio.Event()
    closed = asyncio.Event()

    class Blocking:
        async def stream(self, *args):
            try:
                started.set()
                await asyncio.Event().wait()
                yield TextDelta(text="unreachable")
            finally:
                closed.set()

    store = ConversationStore(tmp_path / "h.db")
    session = store.create()

    async def consume():
        return [e async for e in chat_turn(store, session, Blocking(), "ollama", PARAMS, "hi")]

    task = asyncio.create_task(consume())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert closed.is_set()
    assert store.events(session)[-1].payload.status == "cancelled"
    store.close()


def test_fallback_parser():
    tool = ToolDefinition(name="read", description="read", parameters={"type": "object"})
    parser = FallbackParser([tool])
    visible, calls = parser.parse(
        'before<tool_call>{"name":"read","arguments":{"path":"a"}}</tool_call>after'
    )
    assert visible == "beforeafter" and calls[0].arguments == {"path": "a"}
    for bad in (
        "<tool_call>{}</tool_call>",
        "<tool_call>{",
        '<tool_call>{"name":"read","arguments":[]}</tool_call>',
    ):
        with pytest.raises(ValueError):
            parser.parse(bad)


@pytest.mark.asyncio
async def test_routed_fallback():
    provider = RoutedProvider(
        FakeProvider('<tool_call>{"name":"read","arguments":{}}</tool_call>'), Capabilities()
    )
    events = await collect(
        provider, [ToolDefinition(name="read", description="read", parameters={})]
    )
    assert any(isinstance(e, ToolCallEnd) for e in events)
    assert events[-1].reason == "tool_calls"
    provider = RoutedProvider(FakeProvider("<tool_call>invalid</tool_call>"), Capabilities())
    events = await collect(
        provider, [ToolDefinition(name="read", description="read", parameters={})]
    )
    assert isinstance(events[-1], Error)


@pytest.mark.parametrize(
    "message",
    [
        UserMessage("hi"),
        SystemMessage("system"),
        AssistantMessage("yes", tool_calls=[ToolCall("c", "read", "{}")]),
        ToolMessage("ok", "c"),
    ],
)
def test_existing_message_compatibility(message):
    canonical = from_legacy(message)
    restored = from_legacy(to_legacy(canonical))
    assert restored.role == canonical.role and restored.content == canonical.content


def test_config_precedence(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".autopilot").mkdir()
    (tmp_path / ".autopilot/config.toml").write_text('[harness]\nmodel="user"\n')
    workspace = tmp_path / "workspace"
    (workspace / ".harness").mkdir(parents=True)
    (workspace / ".harness/config.toml").write_text('[harness]\nmodel="workspace"\n')
    assert load_config(workspace).model == "workspace"
    monkeypatch.setenv("AUTOPILOT_MODEL", "env")
    assert load_config(workspace).model == "env"
    assert load_config(workspace, model="flag").model == "flag"


def test_capabilities():
    registry = CapabilityRegistry()
    assert not registry.get("local", "unknown").tools
    registry.register("local", "test", Capabilities(tools=True))
    assert registry.get("local", "test").tools
    assert count_tokens("") == 0


def test_cli_history_export(tmp_path):
    path = tmp_path / "h.db"
    store = ConversationStore(path)
    session = store.create("test")
    store.append(session, Message(role="user", content=[TextBlock(text="hello")]))
    store.close()
    runner = CliRunner()
    assert session in runner.invoke(app, ["history", "--database", str(path)]).output
    result = runner.invoke(app, ["export", session, "--database", str(path)])
    assert result.exit_code == 0 and json.loads(result.output)[0]["role"] == "user"
    result = runner.invoke(
        app, ["export", session, "--database", str(path), "--format", "markdown"]
    )
    assert "hello" in result.output


def test_cli_chat_and_interactive_model_switch(tmp_path, monkeypatch):
    from autopilot.cli import main

    providers = []

    def factory(config):
        provider = FakeProvider(config.provider)
        providers.append(provider)
        return provider

    monkeypatch.setattr(main, "create_provider", factory)
    runner = CliRunner()
    database = str(tmp_path / "cli.db")
    result = runner.invoke(app, ["chat", "hello", "--database", database])
    assert result.exit_code == 0 and "ollama" in result.output
    result = runner.invoke(
        app,
        ["chat", "--database", database],
        input="one\n/model openai other http://localhost:1234/v1\ntwo\n/exit\n",
    )
    assert result.exit_code == 0
    assert [m.text for m in providers[-1].histories[0]] == ["one", "ollama", "two"]

