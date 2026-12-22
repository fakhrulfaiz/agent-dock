"""Agent processes: build the environment, start, talk to, stop."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import signal
import sys
import tempfile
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
    """A problem in words that can be shown to the person, and the line of the agent it comes from."""

    def __init__(self, message: str, where: dict | None = None) -> None:
        super().__init__(message)
        self.where = where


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
        self.version = agent.fingerprint()
        self.retired = False  # its files changed: it finishes what it is doing and takes nothing new
        self.info: dict = {}
        self.users = 0
        self.last_used = time.monotonic()
        self.process: asyncio.subprocess.Process | None = None
        self._runs: dict[str, asyncio.Queue] = {}
        self._cancels: dict[str, asyncio.Future] = {}
        self._loaded: asyncio.Future | None = None
        self._described: asyncio.Future | None = None
        self._reader: asyncio.Task | None = None

    @property
    def alive(self) -> bool:
        return self.process is not None and self.process.returncode is None and not self._reader.done()

    async def start(self, checkpoint: Path, state_dir: Path | None = None, extra_env: dict | None = None) -> None:
        python = await interpreter(self.agent)
        self.process = await asyncio.create_subprocess_exec(
            python, str(WORKER),
            env=agent_env(self.agent, checkpoint.with_name(f"{self.agent.id}.crewai")) | (extra_env or {}),
            cwd=self.agent.directory,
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
            raise AgentError(reply.get("problem") or f"{self.agent.name} did not start; see the service log", reply.get("where"))
        self.info = reply

    async def describe(self) -> dict:
        self._described = asyncio.get_running_loop().create_future()
        self._send({"op": "describe"})
        reply = await self._described
        if "view" not in reply:
            raise AgentError(reply.get("problem", "The agent's process stopped"))
        return reply["view"]

    async def _read(self) -> None:
        try:
            while line := await self.process.stdout.readline():
                event = json.loads(line)
                if event["type"] == "loaded":
                    self._loaded.set_result(event)
                elif event["type"] == "described":
                    self._described.set_result(event)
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
            if self._described is not None and not self._described.done():
                self._described.set_result({})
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
        if self.agent.own_process:  # nothing else runs in it, and a crew cannot stop by itself
            await self.kill()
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


async def inspect(agent: Agent, state_dir: Path) -> dict:
    """Loads the agent in a process of its own, takes no message, and says what is in it."""
    # Code that wants a key while loading gets a stand-in, so an agent can be seen before its keys are set.
    missing = {name: "not-set" for name in agent.env if not os.environ.get(name)}
    with tempfile.TemporaryDirectory() as scratch:
        worker = Worker(agent)
        try:
            await worker.start(Path(scratch) / "checkpoints.sqlite3", state_dir, missing)
            info = worker.info
            return {
                "ok": True, "input": info["input"], "output": info["output"], "inputs": info["inputs"],
                "warnings": info.get("warnings", []), **await worker.describe(),
            }
        except AgentError as error:
            return {"ok": False, "problem": str(error), "where": error.where}
        finally:
            await worker.stop()


class Inspector:
    """What is in each agent, remembered until its files change."""

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.known: dict[str, tuple[str, dict]] = {}
        self.working: dict[str, asyncio.Task] = {}

    async def look(self, agent: Agent, fresh: bool = False) -> dict:
        version = agent.fingerprint()
        known = self.known.get(agent.id)
        if known and known[0] == version and not fresh:
            return known[1]
        task = self.working.get(f"{agent.id} {version}")
        if task is None:
            task = asyncio.create_task(self._look(agent, version))
            self.working[f"{agent.id} {version}"] = task
        return await asyncio.shield(task)

    async def _look(self, agent: Agent, version: str) -> dict:
        try:
            result = await inspect(agent, self.state_dir)
            self.known[agent.id] = (version, result)
            return result
        finally:
            self.working.pop(f"{agent.id} {version}", None)

    async def close(self) -> None:
        tasks = list(self.working.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class Pool:
    """The agents' processes, started when needed and stopped when idle.

    A graph's conversations share one process. A running crew has one to itself, because only
    killing it can stop a crew; up to `crew_processes` per agent, then messages wait their turn.
    """

    def __init__(self, state_dir: Path, idle_seconds: float, crew_processes: int) -> None:
        self.state_dir = state_dir
        self.idle_seconds = idle_seconds
        self.crew_processes = crew_processes
        self.workers: dict[str, list[Worker]] = {}
        self._starting: set[asyncio.Task] = set()
        self._shared_start: dict[str, tuple[str, asyncio.Task]] = {}
        self._stopping: set[asyncio.Task] = set()
        self._locks: dict[str, asyncio.Lock] = {}
        self._slots: dict[str, asyncio.Semaphore] = {}

    async def acquire(self, agent: Agent) -> Worker:
        return await (self._acquire_own(agent) if agent.own_process else self._acquire_shared(agent))

    async def _acquire_shared(self, agent: Agent) -> Worker:
        async with self._locks.setdefault(agent.id, asyncio.Lock()):
            worker = self._living(agent)
            if worker is None:
                version = agent.fingerprint()
                started, task = self._shared_start.get(agent.id, ("", None))
                if task is None or task.done() or started != version:
                    task = self._start(agent)
                    self._shared_start[agent.id] = (version, task)
                worker = await asyncio.shield(task)  # a stopped message must not stop a start
            worker.users += 1
            return worker

    async def _acquire_own(self, agent: Agent) -> Worker:
        slot = self._slots.setdefault(agent.id, asyncio.Semaphore(self.crew_processes))
        await slot.acquire()  # first come, first served
        worker = self._living(agent)
        if worker is None:
            task = self._start(agent)
            try:
                worker = await asyncio.shield(task)
            except BaseException:
                # Stopped while starting: the process is kept, idle, for the next message.
                task.add_done_callback(lambda _: slot.release())
                raise
        worker.users += 1
        return worker

    def _living(self, agent: Agent) -> Worker | None:
        """A process that can take a run now, with the agent's files as they are now."""
        version = agent.fingerprint()
        workers = self.workers[agent.id] = [w for w in self.workers.get(agent.id, []) if w.alive]
        for worker in workers:
            worker.retired = worker.retired or worker.version != version
        self._sweep(agent.id)
        return next((w for w in workers if not w.retired and (not w.agent.own_process or w.users == 0)), None)

    def retire(self, agent_id: str) -> None:
        """Files of the agent changed. Work in progress is left to finish."""
        for worker in self.workers.get(agent_id, []):
            worker.retired = True
        self._shared_start.pop(agent_id, None)
        self._sweep(agent_id)

    def _sweep(self, agent_id: str) -> None:
        for worker in [w for w in self.workers.get(agent_id, []) if w.retired and w.users == 0]:
            self.workers[agent_id].remove(worker)
            task = asyncio.create_task(worker.stop(), name=agent_id)
            self._stopping.add(task)
            task.add_done_callback(self._stopping.discard)

    async def settled(self, agent_id: str) -> None:
        """Waits until nothing of the agent is starting or stopping."""
        self.retire(agent_id)
        while tasks := [t for t in (*self._starting, *self._stopping) if t.get_name() == agent_id]:
            await asyncio.wait(tasks)
            self.retire(agent_id)

    def _start(self, agent: Agent) -> asyncio.Task:
        async def start() -> Worker:
            worker = Worker(agent)
            try:
                await worker.start(self.state_dir / f"{agent.id}.checkpoints.sqlite3", self.state_dir)
            except BaseException:
                await worker.kill()
                raise
            self.workers.setdefault(agent.id, []).append(worker)
            return worker

        task = asyncio.create_task(start(), name=agent.id)
        self._starting.add(task)
        task.add_done_callback(self._starting.discard)
        return task

    def release(self, worker: Worker) -> None:
        worker.users -= 1
        worker.last_used = time.monotonic()
        if worker.agent.own_process:
            self._slots[worker.agent.id].release()
        if worker.retired:
            self._sweep(worker.agent.id)

    async def reap_forever(self) -> None:
        while True:
            await asyncio.sleep(min(30.0, max(self.idle_seconds / 4, 0.1)))
            for agent_id in list(self.workers):
                async with self._locks.setdefault(agent_id, asyncio.Lock()):
                    for worker in list(self.workers[agent_id]):
                        if worker.users == 0 and time.monotonic() - worker.last_used >= self.idle_seconds:
                            log.info("Stopping idle agent %s", agent_id)
                            self.workers[agent_id] = [w for w in self.workers[agent_id] if w is not worker]
                            await worker.stop()

    async def close(self) -> None:
        starting = list(self._starting)
        for task in starting:
            task.cancel()
        await asyncio.gather(*starting, return_exceptions=True)
        await asyncio.gather(*self._stopping, *(w.stop() for workers in self.workers.values() for w in workers))
        self.workers.clear()
