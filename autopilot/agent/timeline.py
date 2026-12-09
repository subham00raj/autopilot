"""Live terminal timeline for agent runs: thinking lines, tool calls under them
(spinner, then ✓ or ✗ with a result preview), then the answer as Markdown.

    with LiveTimeline() as timeline:
        async for event in agent.astream(prompt):
            timeline.feed(event)
    result = timeline.final

While it runs the display redraws in place; on exit the finished timeline is
printed once, in full (also after an error). Use ``paused()`` around anything
that reads from the terminal, such as an approval prompt.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from rich.console import Console, Group, RenderableType
from rich.live import Live
from rich.markdown import Markdown
from rich.spinner import Spinner
from rich.table import Table
from rich.text import Text

from autopilot.agent.tool_search import SEARCH_TOOL_NAME
from autopilot.llm.types import StreamEvent

_FAILURE_PREFIXES = ("Error executing tool", "Invalid call to", "Error:", "Tool reported an error")
_REJECTED_SUFFIX = "was rejected by the reviewer."


def _short(value: Any, limit: int = 80) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


_LOADED_NAME = re.compile(r"^- ([^:]+):", re.MULTILINE)


def _search_query(arguments: str | None) -> str:
    try:
        return str(json.loads(arguments or "{}").get("query", "")).strip()
    except (ValueError, AttributeError):
        return ""


def _search_summary(result: str, limit: int = 5) -> str:
    """'loaded 8: list_surveys, get_survey, …' from a search_tools result."""
    names = [n.split("__", 1)[-1] for n in _LOADED_NAME.findall(result)]
    if not names:
        return "no matching tools"
    shown = ", ".join(names[:limit]) + (", …" if len(names) > limit else "")
    return f"loaded {len(names)}: {shown}"


def _line(mark: RenderableType, body: Text, indent: int) -> Table:
    grid = Table.grid(padding=(0, 1))
    grid.add_column(width=indent + 1, justify="right")
    grid.add_column(overflow="fold")
    grid.add_row(mark, body)
    return grid


class LiveTimeline:
    def __init__(self, console: Console | None = None) -> None:
        self.console = console or Console()
        self.rows: list[dict[str, Any]] = []  # timeline entries, in order
        self.pending: list[dict[str, Any]] = []  # tool rows still waiting for a result
        self.answer = ""
        self.final: Any = None  # the AgentResult, once the run completes
        self.started = time.monotonic()
        self.seconds: int | None = None  # set once the work is over
        self._working = Spinner("dots", style="cyan")
        self._live: Live | None = None

    # ------------------------------------------------------------ lifecycle
    def __enter__(self) -> LiveTimeline:
        self._live = Live(
            console=self.console,
            get_renderable=self.render,
            refresh_per_second=12,
            transient=True,
        )
        self._live.__enter__()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._stop_clock()
        for row in self.pending:
            row["result"], row["ok"] = "no result", False
        self.pending.clear()
        if self._live is not None:
            live, self._live = self._live, None
            live.__exit__(*exc)
        self.console.print(self.render())

    @contextmanager
    def paused(self) -> Iterator[None]:
        """Stop redrawing (e.g. while asking the user something), then resume."""
        live = self._live
        if live is None:
            yield
            return
        live.stop()
        try:
            yield
        finally:
            live.start()

    # ------------------------------------------------------------ events
    def _stop_clock(self) -> None:
        if self.seconds is None:
            self.seconds = max(1, round(time.monotonic() - self.started))

    def feed(self, event: StreamEvent) -> None:
        if event.type == "reasoning_step":
            self.seconds = None
            self.rows.append({"kind": "thought", "text": event.content})
        elif event.type == "text":
            self._stop_clock()
            self.answer += event.content or ""
        elif event.type == "tool_call_done":
            self.seconds = None
            if self.answer.strip():  # text before a tool call is narration, not the answer
                self.rows.append({"kind": "thought", "text": self.answer.strip()})
            self.answer = ""
            row = {
                "kind": "search" if event.tool_name == SEARCH_TOOL_NAME else "tool",
                "name": event.tool_name,
                "args": event.arguments,
                "result": None,
                "ok": True,
                "spinner": Spinner("dots", style="cyan"),
            }
            self.rows.append(row)
            self.pending.append(row)
        elif event.type == "tool_result" and self.pending:
            row = self.pending.pop(0)  # results arrive in call order
            result = event.data.content
            row["result"] = result
            row["ok"] = not (
                result.startswith(_FAILURE_PREFIXES) or result.endswith(_REJECTED_SUFFIX)
            )
        elif event.type == "agent_completed":
            self._stop_clock()
            self.final = event.data
            # A run can end without streamed text (e.g. a non-streaming model).
            if not self.answer and getattr(self.final, "output", None):
                self.answer = self.final.output

    # ------------------------------------------------------------ rendering
    def render(self) -> Group:
        parts: list[RenderableType] = []
        if self.seconds is None:
            elapsed = int(time.monotonic() - self.started)
            parts.append(_line(self._working, Text(f"Thinking… {elapsed}s", style="bold"), 0))
        else:
            parts.append(Text(f"▾ Thought for {self.seconds}s", style="bold dim"))
        for row in self.rows:
            if row["kind"] == "thought":
                parts.append(_line("•", Text(row["text"], style="dim"), 2))
                continue
            if row["kind"] == "search":
                parts.append(self._render_search(row))
                continue
            body = Text(row["name"], style="bold")
            body.append(f"  {_short(row['args'])}", style="dim")
            mark: RenderableType
            if row["result"] is not None:
                body.append(f"\n→ {_short(row['result'])}", style="dim" if row["ok"] else "red")
                mark = Text("✓" if row["ok"] else "✗", style="green" if row["ok"] else "red")
            else:
                mark = row["spinner"]
            parts.append(_line(mark, body, 6))
        if self.answer:
            parts.append(Text(""))
            parts.append(Markdown(self.answer))
        return Group(*parts)

    @staticmethod
    def _render_search(row: dict[str, Any]) -> Table:
        """A tool search reads as a thinking line, not a tool call."""
        query = _search_query(row["args"])
        target = f'tools for "{query}"' if query else "tools"
        if row["result"] is None:
            return _line(row["spinner"], Text(f"Searching {target}…", style="dim"), 2)
        body = Text(f"Searched {target}", style="dim")
        if row["ok"]:
            body.append(f" → {_search_summary(row['result'])}", style="dim")
        else:
            body.append(f" → {_short(row['result'])}", style="red")
        return _line("•", body, 2)
