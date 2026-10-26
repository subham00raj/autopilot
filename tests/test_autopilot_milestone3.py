import asyncio
import json
import time

import httpx
import pytest

from autopilot.core.events import Stop, TextDelta, ThinkingDelta, ToolCallEnd, Usage
from autopilot.core.messages import ToolCallBlock
from autopilot.server.app import create_app
from autopilot.settings import Config

TOKEN = "test-local-token"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


class Provider:
    async def stream(self, messages, tools, system, params):
        text = next(m.text for m in reversed(messages) if m.role == "user")
        if messages[-1].role == "user" and text.startswith("write"):
            yield ToolCallEnd(
                call=ToolCallBlock(
                    call_id="write-call",
                    name="write_file",
                    arguments={"path": "hello.txt", "content": "hello from tool"},
                )
            )
            yield Stop(reason="tool_calls")
            return
        if messages[-1].role == "user" and text == "sleep":
            yield ToolCallEnd(
                call=ToolCallBlock(
                    call_id="sleep-call", name="bash", arguments={"command": "sleep 30"}
                )
            )
            yield Stop(reason="tool_calls")
            return
        yield ThinkingDelta(text="Checking the workspace.")
        for part in ["Hello ", params.model, "."]:
            yield TextDelta(text=part)
            await asyncio.sleep(0.01)
        yield Usage(input_tokens=8, output_tokens=4)
        yield Stop(reason="stop")


@pytest.fixture
async def client(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    config = Config(workspace=root, database=tmp_path / "h.db", audit_path=tmp_path / "audit.jsonl")
    app = create_app(config, token=TOKEN, provider_factory=lambda _: Provider())
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8765",
            headers=HEADERS,
        ) as client:
            yield client, app


async def session(client):
    response = await client.post("/api/sessions", json={})
    assert response.status_code == 200, response.text
    return response.json()["id"]


async def wait_for(client, sid, predicate):
    for _ in range(200):
        detail = (await client.get(f"/api/sessions/{sid}")).json()
        if predicate(detail):
            return detail
        await asyncio.sleep(0.01)
    raise AssertionError("Timed out waiting for session state")


@pytest.mark.asyncio
async def test_auth_origin_and_host(client):
    c, app = client
    response = await c.get("/api/config", headers={"Authorization": ""})
    assert response.status_code == 401
    assert (
        await c.get("/api/config", headers={"Origin": "https://evil.example"})
    ).status_code == 403
    assert (await c.get("/api/config", headers={"Host": "evil.example"})).status_code == 400
    response = await c.get("/api/config")
    assert response.status_code == 200
    assert TOKEN not in response.text
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert (await c.get("/docs")).status_code == 404


@pytest.mark.asyncio
async def test_stream_replay_and_history(client):
    c, _ = client
    sid = await session(c)
    rid = (await c.post(f"/api/sessions/{sid}/runs", json={"text": "hello"})).json()["run_id"]
    response = await c.get(f"/api/runs/{rid}/events")
    assert response.headers["content-type"].startswith("text/event-stream")
    events = [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]
    assert events[-1]["payload"]["status"] == "completed"
    assert any(e["payload"]["type"] == "thinking_delta" for e in events)
    sequence = events[-2]["sequence"]
    replay = await c.get(f"/api/runs/{rid}/events", headers={"Last-Event-ID": str(sequence)})
    assert replay.text.count("data: ") == 1
    assert (await c.get(f"/api/sessions/{sid}")).json()["messages"][-1]["role"] == "assistant"
    assert (await c.get("/api/sessions")).json()[0]["title"] == "hello"


@pytest.mark.asyncio
async def test_approve_and_deny(client):
    c, app = client
    sid = await session(c)
    rid = (await c.post(f"/api/sessions/{sid}/runs", json={"text": "write a file"})).json()[
        "run_id"
    ]
    detail = await wait_for(c, sid, lambda d: bool(d["approvals"]))
    assert "+hello from tool" in detail["approvals"][0]["preview"]
    assert (await c.post(f"/api/sessions/{sid}/runs", json={"text": "second"})).status_code == 409
    response = await c.post(f"/api/runs/{rid}/approvals/write-call", json={"approved": True})
    assert response.status_code == 200
    await wait_for(c, sid, lambda d: d["active_run"] is None)
    assert (app.state.sessions.config.workspace / "hello.txt").read_text() == "hello from tool"
    assert (
        await c.post(f"/api/runs/{rid}/approvals/write-call", json={"approved": True})
    ).status_code == 409
    sid2 = await session(c)
    rid2 = (await c.post(f"/api/sessions/{sid2}/runs", json={"text": "write denied"})).json()[
        "run_id"
    ]
    await wait_for(c, sid2, lambda d: bool(d["approvals"]))
    await c.post(f"/api/runs/{rid2}/approvals/write-call", json={"approved": False})
    detail = await wait_for(c, sid2, lambda d: d["active_run"] is None)
    assert any(b.get("is_error") for m in detail["messages"] for b in m["content"])


@pytest.mark.asyncio
async def test_stop_running_tool(client):
    c, app = client
    sid = await session(c)
    rid = (await c.post(f"/api/sessions/{sid}/runs", json={"text": "sleep"})).json()["run_id"]
    await wait_for(c, sid, lambda d: bool(d["approvals"]))
    await c.post(f"/api/runs/{rid}/approvals/sleep-call", json={"approved": True})
    for _ in range(100):
        if app.state.sessions.runtimes[sid].runner.jobs:
            break
        await asyncio.sleep(0.01)
    started = time.monotonic()
    assert (await c.post(f"/api/runs/{rid}/stop", json={})).status_code == 200
    assert time.monotonic() - started < 2
    detail = (await c.get(f"/api/sessions/{sid}")).json()
    assert detail["active_run"] is None
    assert detail["events"][-1]["payload"]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_edit_regenerate_and_branch_selection(client):
    c, _ = client
    sid = await session(c)
    await c.post(f"/api/sessions/{sid}/runs", json={"text": "original"})
    original = await wait_for(c, sid, lambda d: d["active_run"] is None and len(d["messages"]) == 2)
    head = original["head_id"]
    response = await c.post(
        f"/api/sessions/{sid}/runs",
        json={
            "action": "edit",
            "message_id": original["messages"][0]["id"],
            "text": "edited",
            "provider": "openai",
            "model": "other",
        },
    )
    assert response.status_code == 200
    detail = await wait_for(c, sid, lambda d: d["active_run"] is None and len(d["branches"]) == 2)
    assert detail["messages"][0]["content"][0]["text"] == "edited"
    assert "other" in detail["messages"][-1]["content"][0]["text"]
    await c.post(f"/api/sessions/{sid}/head", json={"head_id": head})
    detail = (await c.get(f"/api/sessions/{sid}")).json()
    assert detail["messages"][0]["content"][0]["text"] == "original"
    response = await c.post(
        f"/api/sessions/{sid}/runs", json={"action": "regenerate", "message_id": head}
    )
    assert response.status_code == 200
    detail = await wait_for(c, sid, lambda d: d["active_run"] is None and len(d["branches"]) == 3)
    assert detail["messages"][0]["content"][0]["text"] == "original"


@pytest.mark.asyncio
async def test_validation_and_session_isolation(client):
    c, _ = client
    sid = await session(c)
    assert (await c.post(f"/api/sessions/{sid}/runs", json={"text": ""})).status_code == 422
    assert (
        await c.post(f"/api/sessions/{sid}/runs", json={"text": "hi", "permission_mode": "auto"})
    ).status_code == 422
    assert (await c.get("/api/sessions/missing")).status_code == 404
    assert (await c.post("/api/runs/missing/stop")).status_code == 404
    assert (
        await c.post(
            f"/api/sessions/{sid}/runs", json={"text": "x", "base_url": "file:///etc/passwd"}
        )
    ).status_code == 422
    assert (await c.post(f"/api/sessions/{sid}/head", json={"head_id": "other"})).status_code == 404


@pytest.mark.asyncio
async def test_cancel_pending_approval_and_invalid_cursors(client):
    c, app = client
    sid = await session(c)
    rid = (await c.post(f"/api/sessions/{sid}/runs", json={"text": "write stop"})).json()["run_id"]
    await wait_for(c, sid, lambda d: bool(d["approvals"]))
    assert (await c.post(f"/api/sessions/{sid}/head", json={"head_id": None})).status_code == 409
    assert (
        await c.get(f"/api/runs/{rid}/events", headers={"Last-Event-ID": "invalid"})
    ).status_code == 422
    await c.post(f"/api/runs/{rid}/stop", json={})
    assert not (app.state.sessions.config.workspace / "hello.txt").exists()
    detail = (await c.get(f"/api/sessions/{sid}")).json()
    assert detail["approvals"] == []
    assert detail["events"][-1]["payload"]["status"] == "cancelled"
    assert (
        await c.get("/api/config?token=" + TOKEN, headers={"Authorization": ""})
    ).status_code == 401


@pytest.mark.asyncio
async def test_runtime_start_failure_produces_terminal_event(client):
    c, app = client
    app.state.sessions.factory = lambda _: (_ for _ in ()).throw(
        RuntimeError("private credentials")
    )
    sid = await session(c)
    rid = (await c.post(f"/api/sessions/{sid}/runs", json={"text": "hello"})).json()["run_id"]
    detail = await wait_for(c, sid, lambda d: d["active_run"] is None and bool(d["events"]))
    assert detail["events"][-1]["payload"]["status"] == "failed"
    assert detail["events"][-2]["payload"]["type"] == "error"
    response = await c.get(f"/api/runs/{rid}/events")
    assert "private credentials" not in response.text


@pytest.mark.asyncio
async def test_random_tokens_and_static_ui(client):
    c, _ = client
    assert create_app().state.token != create_app().state.token
    response = await c.get("/")
    # Source checkouts without a frontend build return an actionable 503.
    assert response.status_code in (200, 503)
    assert TOKEN not in response.text
    assert response.headers["referrer-policy"] == "no-referrer"


@pytest.mark.asyncio
async def test_reused_call_id_cannot_reuse_an_approval(client):
    c, app = client

    class ReusedCallProvider:
        async def stream(self, messages, tools, system, params):
            yield ToolCallEnd(
                call=ToolCallBlock(
                    call_id="same-id",
                    name="write_file",
                    arguments={
                        "path": "once.txt",
                        "content": "first" if messages[-1].role == "user" else "second",
                    },
                )
            )
            yield Stop(reason="tool_calls")

    app.state.sessions.factory = lambda _: ReusedCallProvider()
    sid = await session(c)
    rid = (await c.post(f"/api/sessions/{sid}/runs", json={"text": "write"})).json()["run_id"]
    await wait_for(c, sid, lambda d: bool(d["approvals"]))
    await c.post(f"/api/runs/{rid}/approvals/same-id", json={"approved": True})
    detail = await wait_for(c, sid, lambda d: d["active_run"] is None)
    assert (app.state.sessions.config.workspace / "once.txt").read_text() == "first"
    assert any(e["payload"].get("code") == "duplicate_call_id" for e in detail["events"])
    assert (
        await c.post(f"/api/runs/{rid}/approvals/same-id", json={"approved": True})
    ).status_code == 409


@pytest.mark.asyncio
async def test_non_openai_provider_is_rejected(client):
    c, _ = client
    sid = await session(c)
    response = await c.post(
        f"/api/sessions/{sid}/runs", json={"text": "hello", "provider": "unsupported"}
    )
    assert response.status_code == 422
    assert (await c.get(f"/api/sessions/{sid}")).json()["messages"] == []


def test_web_launcher_uses_loopback_and_skips_occupied_port(tmp_path, monkeypatch, capsys):
    import socket

    from autopilot.server import __main__ as launcher

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("AUTOPILOT_WORKSPACE", str(tmp_path))
    occupied = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    occupied.bind(("127.0.0.1", 0))
    port = occupied.getsockname()[1]
    monkeypatch.setenv("AUTOPILOT_PORT", str(port))
    captured = []

    def run(server, sockets):
        captured.append(sockets[0].getsockname())
        assert server.config.host == "127.0.0.1"
        assert server.config.access_log is False

    monkeypatch.setattr(launcher.uvicorn.Server, "run", run)
    try:
        launcher.main()
    finally:
        occupied.close()
    assert captured[0][0] == "127.0.0.1"
    assert captured[0][1] > port
    assert f"http://127.0.0.1:{captured[0][1]}/#token=" in capsys.readouterr().out


@pytest.mark.parametrize("value", ["0", "80", "65536", "invalid"])
def test_web_launcher_rejects_invalid_ports(monkeypatch, value):
    from autopilot.server.__main__ import main

    monkeypatch.setenv("AUTOPILOT_PORT", value)
    with pytest.raises(ValueError):
        main()
