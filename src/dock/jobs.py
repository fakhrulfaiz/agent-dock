"""Background commands for a harness CLI: start, list, read recent output, stop, and end with the program."""

from __future__ import annotations

import asyncio
import atexit
import os
import re
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from dock import system

MAX_LINES = 500
MAX_JOBS = 20


@dataclass
class Job:
    id: str
    command: str
    cwd: str
    started: float
    process: asyncio.subprocess.Process
    group: system.Group
    lines: deque[str] = field(default_factory=lambda: deque(maxlen=MAX_LINES))
    code: int | None = None
    _waiter: asyncio.Task | None = None

    @property
    def running(self) -> bool:
        return self.code is None and self.process.returncode is None

    def about(self) -> dict:
        return {"id": self.id, "command": self.command, "running": self.running, "code": self.code, "started": self.started, "lines": len(self.lines)}


def clean_env(extra_skip: set[str] = frozenset()) -> dict[str, str]:
    """Environment for background commands: no variables named like keys, tokens, secrets or passwords."""
    return {k: v for k, v in os.environ.items() if k not in extra_skip and not re.search(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL", k.upper())}


class Jobs:
    """Long-running shell commands started in this session. All end when the session or program ends."""

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._next = 1
        atexit.register(self._kill_sync)

    def _kill_sync(self) -> None:
        for job in list(self._jobs.values()):
            if job.running:
                try:
                    job.group.kill()
                except OSError:
                    pass

    async def start(self, command: str, cwd: Path, env: dict[str, str] | None = None) -> Job:
        command = command.strip()
        if not command:
            raise ValueError("Write a command to run")
        if sum(1 for one in self._jobs.values() if one.running) >= MAX_JOBS:
            raise ValueError(f"At most {MAX_JOBS} background commands may run at once")
        shell = ["cmd.exe", "/c", command] if os.name == "nt" else ["/bin/sh", "-c", command]
        lines: deque[str] = deque(maxlen=MAX_LINES)
        process, group = await system.start(
            *shell, cwd=cwd, env=env if env is not None else clean_env(), merged=True,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        )
        job_id = str(self._next)
        self._next += 1
        job = Job(job_id, command, str(cwd), time.time(), process, group, lines)
        job._waiter = asyncio.create_task(self._watch(job))
        self._jobs[job_id] = job
        return job

    async def _watch(self, job: Job) -> None:
        try:
            if job.process.stdout is not None:
                while raw := await job.process.stdout.readline():
                    job.lines.append(raw.decode("utf-8", "replace").rstrip("\r\n"))
            job.code = await job.process.wait()
        except asyncio.CancelledError:
            pass

    def list(self) -> list[dict]:
        return [job.about() for job in self._jobs.values()]

    def running_count(self) -> int:
        return sum(1 for job in self._jobs.values() if job.running)

    def read(self, job_id: str, tail: int = 80) -> str:
        job = self._jobs.get(str(job_id))
        if job is None:
            raise ValueError(f"No background command #{job_id}")
        status = "running" if job.running else f"exited ({job.code})"
        output = "\n".join(list(job.lines)[-tail:]) or "(no output yet)"
        return f"#{job.id} [{status}] $ {job.command}\n{output}"

    async def stop(self, job_id: str) -> bool:
        job = self._jobs.get(str(job_id))
        if job is None:
            return False
        if job.running:
            job.group.kill()
            await job.group.gone()
            job.code = job.process.returncode if job.process.returncode is not None else -1
        return True

    async def stop_all(self) -> int:
        stopped = 0
        for job in list(self._jobs.values()):
            if job.running:
                job.group.kill()
                await job.group.gone()
                job.code = job.process.returncode if job.process.returncode is not None else -1
                stopped += 1
        return stopped
