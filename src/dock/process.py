"""Agent processes: build the environment, start, talk to, stop."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import signal
import sys
import time
from pathlib import Path

from dock.agents import Agent, remember_load

log = logging.getLogger("dock")

WORKER = Path(__file__).parent / "worker" / "_dock_worker.py"
PASSED_ON = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LANGUAGE", "TZ", "TMPDIR", "UV_CACHE_DIR")
# CrewAI: no telemetry, tracing, prompts or version check, and no reading of .env files.
CREWAI_ENV = {
    "CREWAI_DISABLE_TELEMETRY": "true", "OTEL_SDK_DISABLED": "true",
    "CREWAI_TRACING_ENABLED": "false", "CREWAI_TESTING": "true", "CREWAI_DISABLE_VERSION_CHECK": "true",
    "PYTHON_DOTENV_DISABLED": "true",
}
CANCEL_TIMEOUT = 5.5  # the agent's process waits 5 s itself


class AgentError(Exception):
    """A problem in words that can be shown to the person."""


def base_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k in PASSED_ON or k.startswith("LC_")}


def agent_env(agent: Agent, storage: Path) -> dict[str, str]:
    env = base_env()
    for name in agent.env:
        if name in os.environ and not name.startswith("DOCK_"):
            env[name] = os.environ[name]
    if agent.framework == "crewai":
        env |= CREWAI_ENV | {"CREWAI_STORAGE_DIR": str(storage)}
    return env


def uv_path() -> str:
    return shutil.which("uv") or str(Path.home() / ".local/bin/uv")


async def interpreter(agent: Agent) -> str:
    """The Python of the agent's own uv environment (ours when it has no pyproject.toml)."""
    if not (agent.directory / "pyproject.toml").is_file():
        return sys.executable
    try:
        sync = await asyncio.create_subprocess_exec(
            uv_path(), "sync", "--quiet", "--project", str(agent.directory),
            env=base_env(), stdin=asyncio.subprocess.DEVNULL, stdout=sys.stderr, stderr=sys.stderr,
            start_new_session=True,
        )
    except OSError:
        raise AgentError("uv is not installed") from None
    try:
        code = await sync.wait()
    finally:
        if sync.returncode is None:
            kill_group(sync.pid)
    if code != 0:
        raise AgentError(f"Could not install the packages of {agent.name}; see the service log")
    return str(agent.directory / ".venv" / "bin" / "python")


def kill_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


class Worker:
    def __init__(self, agent: Agent) -> None:
        self.agent = agent
        self.info: dict = {}
        self.users = 0
        self.last_used = time.monotonic()
        self.process: asyncio.subprocess.Process | None = None
        self._runs: dict[str, asyncio.Queue] = {}
        self._cancels: dict[str, asyncio.Future] = {}
        self._loaded: asyncio.Future | None = None
        self._reader: asyncio.Task | None = None

    @property
    def alive(self) -> bool:
        return self.process is not None and self.process.returncode is None and not self._reader.done()

    async def start(self, checkpoint: Path, state_dir: Path | None = None) -> None:
        python = await interpreter(self.agent)
        self.process = await asyncio.create_subprocess_exec(
            python, str(WORKER),
            env=agent_env(self.agent, checkpoint.with_name(f"{self.agent.id}.crewai")), cwd=self.agent.directory,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=sys.stderr,
            start_new_session=True, limit=64 * 1024 * 1024,
        )
        self._loaded = asyncio.get_running_loop().create_future()
        self._reader = asyncio.create_task(self._read())
        self._send({
            "op": "load", "framework": self.agent.framework, "agent_dir": str(self.agent.directory),
            "name": self.agent.name, "env": self.agent.env, "entry": self.agent.entry,
            "input": self.agent.input, "output": self.agent.output, "model": self.agent.model, "checkpoint": str(checkpoint),
        })
        reply = await self._loaded
        if state_dir is not None and reply.get("type") == "loaded" and not self.agent.missing_variable():
            remember_load(state_dir, self.agent, None if reply["ok"] else reply["problem"])
        if not reply.get("ok"):
            await self.stop()
            raise AgentError(reply.get("problem") or f"{self.agent.name} did not start; see the service log")
        self.info = reply

    async def _read(self) -> None:
        try:
            while line := await self.process.stdout.readline():
                event = json.loads(line)
                if event["type"] == "loaded":
                    self._loaded.set_result(event)
                elif event["type"] == "cancelled":
                    future = self._cancels.get(event["run"])
                    if future and not future.done():
                        future.set_result(event["clean"])
                elif queue := self._runs.get(event["run"]):
                    queue.put_nowait(event)
        except Exception:
            log.exception("Lost contact with agent %s", self.agent.id)
        finally:
            kill_group(self.process.pid)
            if not self._loaded.done():
                self._loaded.set_result({"ok": False})
            for queue in self._runs.values():
                queue.put_nowait({"type": "error", "message": "The agent's process stopped"})
            for future in self._cancels.values():
                if not future.done():
                    future.set_result(True)

    def _send(self, command: dict) -> None:
        self.process.stdin.write((json.dumps(command) + "\n").encode())

    def run(self, run_id: str, **request) -> asyncio.Queue:
        if not self.alive:
            raise AgentError("The agent's process stopped")
        queue = self._runs[run_id] = asyncio.Queue()
        self._send({"op": "run", "run": run_id, "name": self.agent.name, "env": self.agent.env, **request})
        return queue

    def forget(self, run_id: str) -> None:
        self._runs.pop(run_id, None)

    async def cancel(self, run_id: str) -> None:
        """Stops a run; kills the whole process when the run does not stop."""
        if not self.alive:
            return
        future = self._cancels[run_id] = asyncio.get_running_loop().create_future()
        self._send({"op": "cancel", "run": run_id})
        try:
            clean = await asyncio.wait_for(future, CANCEL_TIMEOUT)
        except TimeoutError:
            clean = False
        finally:
            self._cancels.pop(run_id, None)
        if not clean:
            log.warning("Agent %s did not stop, killing its process", self.agent.id)
            await self.kill()

    async def kill(self) -> None:
        if self.process is None:
            return
        kill_group(self.process.pid)
        await self.process.wait()
        await asyncio.wait([self._reader])

    async def stop(self) -> None:
        if self.process is None:
            return
        self.process.stdin.close()  # the process ends its own group
        try:
            await asyncio.wait_for(self.process.wait(), 3)
        except TimeoutError:
            pass
        await self.kill()


class Pool:
    """One process per agent, started when needed and stopped when idle."""

    def __init__(self, state_dir: Path, idle_seconds: float) -> None:
        self.state_dir = state_dir
        self.idle_seconds = idle_seconds
        self.workers: dict[str, Worker] = {}
        self._starting: dict[str, asyncio.Task] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def acquire(self, agent: Agent) -> Worker:
        async with self._locks.setdefault(agent.id, asyncio.Lock()):
            worker = self.workers.get(agent.id)
            if worker is None or not worker.alive:
                task = self._starting.get(agent.id)
                if task is None or task.done():
                    task = self._starting[agent.id] = asyncio.create_task(self._start(agent))
                worker = await asyncio.shield(task)  # a stopped message must not stop a start
            worker.users += 1
            return worker

    async def _start(self, agent: Agent) -> Worker:
        worker = Worker(agent)
        try:
            await worker.start(self.state_dir / f"{agent.id}.checkpoints.sqlite3", self.state_dir)
        except BaseException:
            await worker.kill()
            raise
        self.workers[agent.id] = worker
        return worker

    def release(self, worker: Worker) -> None:
        worker.users -= 1
        worker.last_used = time.monotonic()

    async def reap_forever(self) -> None:
        while True:
            await asyncio.sleep(min(30.0, max(self.idle_seconds / 4, 0.1)))
            for agent_id, worker in list(self.workers.items()):
                async with self._locks[agent_id]:
                    if worker.users == 0 and time.monotonic() - worker.last_used >= self.idle_seconds:
                        log.info("Stopping idle agent %s", agent_id)
                        self.workers.pop(agent_id, None)
                        await worker.stop()

    async def close(self) -> None:
        for task in self._starting.values():
            task.cancel()
        await asyncio.gather(*self._starting.values(), return_exceptions=True)
        await asyncio.gather(*(w.stop() for w in self.workers.values()))
        self.workers.clear()
