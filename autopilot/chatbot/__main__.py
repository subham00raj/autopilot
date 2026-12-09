"""Run the chatbot.

    python -m autopilot.chatbot                 chat in the terminal
    python -m autopilot.chatbot --session ID    continue a session
    python -m autopilot.chatbot serve           start the HTTP API (uvicorn)

Terminal commands: /new, /sessions, /quit.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys

from rich.console import Console
from rich.prompt import Confirm

from autopilot.agent.timeline import LiveTimeline
from autopilot.chatbot.bot import Chatbot
from autopilot.chatbot.settings import ChatbotSettings

console = Console()

# The timeline of the turn in progress, so the approval prompt can pause it.
_timeline: LiveTimeline | None = None
# Tool calls run in parallel; approval questions are asked one at a time.
_approval_lock = asyncio.Lock()


def short(value: object, limit: int = 300) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


async def approve(name: str, args: dict[str, object]) -> bool:
    """Ask before a tool that changes data runs. The live display is paused
    so its redraws do not overwrite the question."""

    def ask() -> bool:
        console.print(f"[yellow]Allow [bold]{name}[/bold]?[/yellow] [dim]{short(json.dumps(args))}[/dim]")
        return Confirm.ask("Run it", default=False, console=console)

    async with _approval_lock:
        if _timeline is None:
            return await asyncio.to_thread(ask)
        with _timeline.paused():
            return await asyncio.to_thread(ask)


async def turn(bot: Chatbot, user: str, session_id: str, text: str) -> None:
    """One turn, shown with the same live timeline as Agent's demo."""
    global _timeline
    with LiveTimeline(console) as timeline:
        _timeline = timeline
        try:
            async for event in bot.astream(user, session_id, text):
                timeline.feed(event)
        finally:
            _timeline = None
    if timeline.final is None:
        console.print("[red](no answer)[/red]")
    console.print()


async def repl(session_arg: str | None) -> None:
    settings = ChatbotSettings.from_env()
    user = os.getenv("AUTOPILOT_USER_ID") or getpass.getuser()
    async with Chatbot.from_settings(settings, approval_callback=approve) as bot:
        if bot.mcp:
            for status in bot.mcp.status.values():
                state = f"{len(status.tools)} tools" if status.connected else f"failed: {status.error}"
                if status.connected and status.deferred:
                    state += ", loaded on demand"
                console.print(f"[dim]MCP {status.name}: {state}[/dim]")

        session = await bot.backend.get_session(user, session_arg) if session_arg else None
        if session_arg and session is None:
            console.print(f"[red]No session {session_arg} for {user}[/red]")
            return
        session = session or await bot.backend.create_session(user)
        console.print(f"[dim]user {user} · session {session.id} · /quit to exit[/dim]\n")

        while True:
            try:
                text = (await asyncio.to_thread(console.input, "[bold green]you ›[/bold green] ")).strip()
            except EOFError, KeyboardInterrupt:
                break
            if not text:
                continue
            if text in {"/quit", "/exit"}:
                break
            if text == "/new":
                session = await bot.backend.create_session(user)
                console.print(f"[dim]new session {session.id}[/dim]")
                continue
            if text == "/sessions":
                for s in await bot.backend.list_sessions(user, 20):
                    console.print(f"[dim]{s.id}[/dim]  {s.title}")
                continue
            try:
                await turn(bot, user, session.id, text)
            except KeyboardInterrupt:
                console.print("[yellow]interrupted[/yellow]")
            except Exception as error:
                console.print(f"[red]error: {error}[/red]")


def serve(host: str, port: int) -> None:
    import uvicorn

    from autopilot.chatbot.api import create_app

    uvicorn.run(create_app(), host=host, port=port, proxy_headers=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = parser.add_subparsers(dest="command")
    parser.add_argument("--session", help="session id to continue")
    serve_parser = sub.add_parser("serve", help="run the HTTP API")
    serve_parser.add_argument("--host", default=os.getenv("AUTOPILOT_HOST", "127.0.0.1"))
    serve_parser.add_argument("--port", type=int, default=int(os.getenv("AUTOPILOT_PORT", "8000")))
    options = parser.parse_args()

    if options.command == "serve":
        serve(options.host, options.port)
    else:
        asyncio.run(repl(options.session))
    return 0


if __name__ == "__main__":
    sys.exit(main())
