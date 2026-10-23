"""Bounded POSIX process groups with cancellation and managed background jobs."""

import asyncio
import os
import signal
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

from autopilot.tools.workspace import Workspace


@dataclass
class Job:
    process: asyncio.subprocess.Process
    reader: asyncio.Task[None]
    watcher: asyncio.Task[None]
    cwd_file: BinaryIO
    output: bytearray
    truncated: bool = False
    timed_out: bool = False


class LocalRunner:
    def __init__(
        self,
        workspace: Workspace,
        *,
        output_limit: int = 16000,
        memory_mb: int = 512,
        env_allowlist: list[str] | None = None,
    ) -> None:
        self.workspace = workspace
        self.cwd = workspace.root
        self.output_limit = output_limit
        self.memory_mb = memory_mb
        self.env_allowlist = (
            env_allowlist if env_allowlist is not None else ["PATH", "LANG", "LC_ALL", "TERM"]
        )
        self.jobs: dict[str, Job] = {}

    @staticmethod
    def kill(process: asyncio.subprocess.Process, *, include_exited: bool = False) -> None:
        if process.returncode is not None and not include_exited:
            return
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    async def start(self, command: str, timeout: float) -> str:
        if len(self.jobs) >= 64:
            for old_id, old_job in list(self.jobs.items()):
                if old_job.watcher.done():
                    if not old_job.cwd_file.closed:
                        old_job.cwd_file.close()
                    del self.jobs[old_id]
                    break
            else:
                raise ValueError("Maximum of 64 active jobs reached")
        env = {name: os.environ[name] for name in self.env_allowlist if name in os.environ}
        env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
        # Do not inherit BASH_ENV, HOME, API credentials or Python startup hooks.
        cwd_file = tempfile.TemporaryFile()
        fd = cwd_file.fileno()

        try:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                str(Path(__file__).with_name("limits.py")),
                str(self.memory_mb),
                f"trap 'pwd -P >&{fd}' EXIT\n" + command,
                cwd=self.cwd,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                stdin=asyncio.subprocess.DEVNULL,
                start_new_session=True,
                pass_fds=(fd,),
            )
        except BaseException:
            cwd_file.close()
            raise
        output = bytearray()

        async def drain() -> None:
            assert process.stdout is not None
            while data := await process.stdout.read(8192):
                room = max(0, self.output_limit - len(output))
                output.extend(data[:room])
                if len(data) > room:
                    job.truncated = True

        async def watch() -> None:
            try:
                await asyncio.wait_for(process.wait(), timeout)
            except TimeoutError:
                job.timed_out = True
            finally:
                # Also kills children left running after their parent shell exits.
                self.kill(process, include_exited=True)
                await process.wait()
                await job.reader

        job = Job(
            process, asyncio.create_task(drain()), asyncio.create_task(watch()), cwd_file, output
        )
        job_id = uuid4().hex
        self.jobs[job_id] = job
        return job_id

    async def result(
        self, job_id: str, *, wait: bool = False
    ) -> dict[str, str | int | bool | None]:
        job = self.jobs[job_id]
        if wait:
            try:
                await asyncio.shield(job.watcher)
            except asyncio.CancelledError:
                self.kill(job.process)
                await asyncio.shield(job.watcher)
                raise
        done = job.watcher.done()
        if done and not job.cwd_file.closed:
            job.cwd_file.seek(0)
            path = job.cwd_file.read().decode(errors="replace").strip()
            job.cwd_file.close()
            if path:
                candidate = Path(path).resolve()
                if candidate.is_dir() and candidate.is_relative_to(self.workspace.root):
                    self.cwd = candidate
        return {
            "job_id": job_id,
            "status": "finished" if done else "running",
            "exit_code": job.process.returncode,
            "output": job.output.decode(errors="replace"),
            "truncated": job.truncated,
            "timed_out": job.timed_out,
            "cwd": str(self.cwd),
        }

    async def cancel(self, job_id: str) -> None:
        job = self.jobs[job_id]
        self.kill(job.process)
        await asyncio.shield(job.watcher)

    async def close(self) -> None:
        for job in self.jobs.values():
            self.kill(job.process)
        for job in self.jobs.values():
            await asyncio.shield(job.watcher)
            if not job.cwd_file.closed:
                job.cwd_file.close()
        self.jobs.clear()
