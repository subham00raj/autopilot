"""Deterministic provider for browser tests only; never used by the application."""

import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import uvicorn

from autopilot.core.events import Stop, TextDelta, ThinkingDelta, ToolCallEnd, Usage
from autopilot.core.messages import ToolCallBlock
from autopilot.server.app import create_app
from autopilot.settings import Config


class FixtureProvider:
    async def stream(self, messages, tools, system, params):
        text = next(m.text for m in reversed(messages) if m.role == "user")
        if messages[-1].role == "user" and text.startswith("write"):
            yield ToolCallEnd(
                call=ToolCallBlock(
                    call_id="write-call",
                    name="write_file",
                    arguments={"path": "greeting.py", "content": 'print("Hello, Autopilot")\n'},
                )
            )
            yield Stop(reason="tool_calls")
            return
        if messages[-1].role == "user" and text.startswith("sleep"):
            yield ToolCallEnd(
                call=ToolCallBlock(
                    call_id="sleep-call", name="bash", arguments={"command": "sleep 30"}
                )
            )
            yield Stop(reason="tool_calls")
            return
        yield ThinkingDelta(text="I will inspect the workspace and check the relevant files.")
        if text.startswith("long"):
            for _ in range(100):
                yield TextDelta(text="Still working. ")
                await asyncio.sleep(0.05)
        else:
            answer = 'The workspace is ready.\n\n### A small, readable starting point\n\nKeep the entry point focused and separate the reusable logic.\n\n```python\ndef greet(name: str) -> str:\n    return f"Hello, {name}"\n\nprint(greet("Autopilot"))\n```\n\n- The function is easy to test.\n- The script runs locally.\n\nEverything is saved in this conversation.'
            for part in answer.split(" "):
                yield TextDelta(text=part + " ")
                await asyncio.sleep(0.012)
        yield Usage(input_tokens=283, output_tokens=112)
        yield Stop(reason="stop")


if __name__ == "__main__":
    root = Path(tempfile.mkdtemp(prefix="autopilot-ui-test-"))
    workspace = root / "workspace"
    workspace.mkdir()
    config = Config(
        workspace=workspace,
        database=root / "history.db",
        audit_path=root / "audit.jsonl",
        native_tools=True,
    )
    from fastapi import HTTPException, Request

    from autopilot.core.messages import Message, TextBlock

    app = create_app(
        config, token="browser-test-token", provider_factory=lambda _: FixtureProvider()
    )

    @app.post("/__test/large")
    async def seed_large(request: Request) -> dict[str, str]:
        if request.headers.get("authorization") != "Bearer browser-test-token":
            raise HTTPException(401)
        store = app.state.sessions.store
        sid = store.create("Long conversation")
        for index in range(260):
            for role, text in (
                ("user", f"Question {index}"),
                ("assistant", f"Response {index}: This is a persisted conversation message."),
            ):
                store.append(
                    sid,
                    Message(role=role, parent_id=store.head(sid), content=[TextBlock(text=text)]),
                )
        return {"id": sid}

    uvicorn.run(app, host="127.0.0.1", port=8876, access_log=False)
