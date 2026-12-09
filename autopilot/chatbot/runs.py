"""Chat turns that outlive the HTTP request that started them.

A turn runs as a background task and records every SSE frame it produces. The
client that started it reads the frames live; a client whose connection dropped,
or a reloaded page, reads them again from where it left off. Finished turns stay
replayable for ``KEEP_FINISHED`` seconds, then are forgotten (their messages are
in the memory backend by then).

Runs live in this process only: with several API replicas, route each session
to one replica (sticky sessions) or move this to a shared store.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field

KEEP_FINISHED = 120.0
HEARTBEAT = 15.0


@dataclass
class Run:
    user_id: str
    session_id: str
    frames: list[str] = field(default_factory=list)
    done: bool = False
    task: asyncio.Task[None] | None = None
    # Tool calls waiting for the user: approval id -> future of the decision.
    approvals: dict[str, asyncio.Future[str]] = field(default_factory=dict)
    _changed: asyncio.Event = field(default_factory=asyncio.Event)

    def push(self, frame: str) -> None:
        self.frames.append(frame)
        self._wake()

    def finish(self) -> None:
        self.done = True
        self._wake()

    def _wake(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    async def follow(self, after: int) -> AsyncIterator[str]:
        """SSE text from frame number ``after`` (1-based ids) until the run ends,
        with a comment line every ``HEARTBEAT`` seconds to keep proxies from
        closing a quiet connection."""
        index = max(0, after)
        while True:
            changed = self._changed
            while index < len(self.frames):
                yield f"id: {index + 1}\n{self.frames[index]}"
                index += 1
            if self.done:
                return
            try:
                await asyncio.wait_for(changed.wait(), HEARTBEAT)
            except TimeoutError:
                yield ": keep-alive\n\n"


class RunRegistry:
    """At most one run per session."""

    def __init__(self) -> None:
        self._runs: dict[str, Run] = {}

    def get(self, user_id: str, session_id: str) -> Run | None:
        run = self._runs.get(session_id)
        return run if run is not None and run.user_id == user_id else None

    def busy(self, session_id: str) -> bool:
        run = self._runs.get(session_id)
        return run is not None and not run.done

    def start(
        self, user_id: str, session_id: str, produce: Callable[[Run], Awaitable[None]]
    ) -> Run:
        if self.busy(session_id):
            raise RuntimeError("a reply is already running in this session")
        run = Run(user_id, session_id)
        self._runs[session_id] = run

        async def main() -> None:
            try:
                await produce(run)
            finally:
                run.finish()
                asyncio.get_running_loop().call_later(KEEP_FINISHED, self._forget, run)

        run.task = asyncio.create_task(main(), name=f"chat-run-{session_id}")
        return run

    def stop(self, user_id: str, session_id: str) -> bool:
        run = self.get(user_id, session_id)
        if run is None or run.done or run.task is None:
            return False
        run.task.cancel()
        return True

    async def close(self) -> None:
        tasks = [r.task for r in self._runs.values() if r.task and not r.task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._runs.clear()

    def _forget(self, run: Run) -> None:
        if self._runs.get(run.session_id) is run:
            del self._runs[run.session_id]
