"""Agent processes: build the environment, start, talk to, stop."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

from dock import system
from dock.agents import Agent, remember_load
from dock.config import allowed_variable, base_env
from dock.servers import ServerProblem, Servers, Tool

log = logging.getLogger("dock")

PROTOCOL = 1  # of docs/design/contract.md; the worker has the same number
WORKER = Path(__file__).parent / "worker" / "_dock_worker.py"
CANCEL_TIMEOUT = 5.5  # the agent's process waits 5 s itself
PACKAGES_TIMEOUT = 60  # for running work to end, where its packages cannot be replaced


class AgentError(Exception):
    """A problem in words that can be shown to the person, and the line of the agent it comes from."""

    def __init__(self, message: str, where: dict | None = None) -> None:
        super().__init__(message)
        self.where = where


def agent_env(agent: Agent, state: Path) -> dict[str, str]:
    env = base_env()
    for name in agent.env:
        if name in os.environ and allowed_variable(name):
            env[name] = os.environ[name]
    return env | agent.kind.environment(agent, state)


def uv_path() -> str:
    return shutil.which("uv") or shutil.which("uv", path=str(Path.home() / ".local/bin")) or "uv"


async def uv(agent: Agent, *options: str) -> int:
    """Runs `uv sync` for the agent; returns its exit code."""
    try:
        process, group = await system.start(
            uv_path(), "sync", "--quiet", *options, "--project", str(agent.directory),
            env=base_env(), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
        )
    except OSError as error:
        log.error("Could not start uv (%s): %s", uv_path(), error)
        raise AgentError("uv is not installed" if isinstance(error, FileNotFoundError) else "uv could not be started; see the service log") from None
    try:
        return await process.wait()
    finally:
        if process.returncode is None:
            group.kill()
        await group.gone()


async def interpreter(agent: Agent) -> str:
    """The Python of the agent's own uv environment (ours when it has no pyproject.toml)."""
    if not agent.kind.code or not (agent.directory / "pyproject.toml").is_file():
        return sys.executable
    python = agent.directory / ".venv" / system.VENV_PYTHON
    if system.LOCKS_FILES and any(w.agent.directory == agent.directory for w in LIVING):
        if await uv(agent, "--quiet", "--check") == 0:  # it says nothing at all
            return str(python)
        await packages_unused(agent)
    code = await uv(agent)
    if code != 0:
        log.error("uv sync for agent %s ended with code %s", agent.id, code)
        raise AgentError(f"Could not install the packages of {agent.name}; see the service log")
    if not python.is_file():
        log.error("uv sync for agent %s left no %s", agent.id, python)
        raise AgentError(f"The Python of {agent.name} is missing; see the service log")
    return str(python)


async def packages_unused(agent: Agent) -> None:
    """Waits for processes that have the agent's packages loaded, as uv could then replace only some of them."""
    log.info("The packages of agent %s changed; waiting for its running work to end", agent.id)
    deadline = time.monotonic() + PACKAGES_TIMEOUT
    while any(w.agent.directory == agent.directory for w in LIVING):
        if time.monotonic() > deadline:
            raise AgentError(f"The packages of {agent.name} changed while it is working. Try again when that work has ended")
        await asyncio.sleep(0.05)


LIVING: set[Worker] = set()  # those whose process may still run


class Worker:
    def __init__(self, agent: Agent, servers: Servers | None = None) -> None:
        self.agent, self.servers = agent, servers
        self.tools: dict[str, Tool] = {}  # of its MCP servers, by the name the agent knows
        self.gone: list[str] = []
        self.given_up: set[str] = set()  # tool calls the agent no longer waits for
        self.version = agent.fingerprint()
        self.retired = False  # its files changed: it finishes what it is doing and takes nothing new
        self.info: dict = {}
        self.users = 0
        self.last_used = time.monotonic()
        self.process: asyncio.subprocess.Process | None = None
        self.group: system.Group | None = None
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
        if self.servers is not None and self.agent.mcp:
            try:
                self.tools, self.gone = await self.servers.tools_for(self.agent.directory, self.agent.mcp)
            except ServerProblem as problem:
                if extra_env is None:
                    raise AgentError(str(problem)) from problem
                self.gone = [str(problem)]  # only a look: the rest can still be seen
        try:
            options = self.agent.kind.options(self.agent)
        except OSError as error:
            raise AgentError(f"{self.agent.name} could not be prepared: {error.strerror or error}") from error
        try:
            self.process, self.group = await system.start(
                python, str(WORKER),
                env=agent_env(self.agent, checkpoint.parent) | (extra_env or {}),
                cwd=self.agent.directory,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=64 * 1024 * 1024,
            )
        except OSError as error:
            log.error("Could not start the process of agent %s with %s: %s", self.agent.id, python, error)
            raise AgentError(f"{self.agent.name} could not be started; see the service log") from error
        LIVING.add(self)
        self._loaded = asyncio.get_running_loop().create_future()
        self._reader = asyncio.create_task(self._read())
        self._send({
            "op": "load", "protocol": PROTOCOL, "framework": self.agent.framework, "adapter": self.agent.kind.adapter,
            "agent_dir": str(self.agent.directory),
            "name": self.agent.name, "env": self.agent.env, "entry": self.agent.entry,
            "input": self.agent.input, "output": self.agent.output, "model": self.agent.model, "checkpoint": str(checkpoint),
            "options": options, "tools": [tool.for_agent() for tool in self.tools.values()],
        })
        reply = await self._loaded
        same = reply.get("protocol") == PROTOCOL
        if reply.get("ok") and not same:
            reply = {"ok": False, "problem": f"{self.agent.name} speaks another version of the contract than agent-dock"}
        if state_dir is not None and same and not self.agent.missing_variable():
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
                elif event["type"] == "uncall":
                    self.given_up.add(event["id"])
                elif queue := self._runs.get(event["run"]):
                    queue.put_nowait(event)
        except ConnectionError:  # how Windows may say that the process has ended
            pass
        except Exception:
            log.exception("Lost contact with agent %s", self.agent.id)
        finally:
            self.group.kill()
            if not self._loaded.done():
                self._loaded.set_result({"ok": False})
            if self._described is not None and not self._described.done():
                self._described.set_result({})
            for queue in self._runs.values():
                queue.put_nowait({"type": "error", "message": "The agent's process stopped"})
            for future in self._cancels.values():
                if not future.done():
                    future.set_result(True)
            await self.group.gone()
            LIVING.discard(self)

    def _send(self, command: dict) -> None:
        self.process.stdin.write((json.dumps(command) + "\n").encode())

    def run(self, run_id: str, **request) -> asyncio.Queue:
        if not self.alive:
            raise AgentError("The agent's process stopped")
        queue = self._runs[run_id] = asyncio.Queue()
        self._send({"op": "run", "run": run_id, "name": self.agent.name, "env": self.agent.env, **request})
        return queue

    def answer(self, run_id: str, call: str, ok: bool, text: str) -> None:
        """The result of a tool the agent wanted to use."""
        if self.alive:
            self._send({"op": "result", "run": run_id, "id": call, "ok": ok, "text": text})

    def forget(self, run_id: str) -> None:
        self._runs.pop(run_id, None)

    async def cancel(self, run_id: str) -> None:
        """Stops a run; kills the whole process when the run does not stop."""
        if not self.alive:
            return
        if not (self.agent.kind.shared or self.agent.kind.stops):  # nothing else runs in it, and not every kind can stop by itself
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
        self.group.kill()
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


async def inspect(agent: Agent, state_dir: Path, servers: Servers | None = None) -> dict:
    """Loads the agent in a process of its own, takes no message, and says what is in it."""
    # Code that wants a key while loading gets a stand-in, so an agent can be seen before its keys are set.
    missing = {name: "not-set" for name in agent.env if not os.environ.get(name)}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        worker = Worker(agent, servers)
        try:
            await worker.start(Path(scratch) / "checkpoints.sqlite3", state_dir, missing)
            info = worker.info
            return {
                "ok": True, "input": info["input"], "output": info["output"], "inputs": info["inputs"],
                "warnings": [*info.get("warnings", []), *worker.gone], "abilities": info["abilities"],
                **(await worker.describe() if {"picture", "offers"} & set(info["abilities"]) else {}),
            }
        except AgentError as error:
            return {"ok": False, "problem": str(error), "where": error.where}
        finally:
            await worker.stop()


class Inspector:
    """What is in each agent, remembered until its files change."""

    def __init__(self, state_dir: Path, servers: Servers | None = None) -> None:
        self.state_dir, self.servers = state_dir, servers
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
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.cancelled():
                return {"ok": False, "problem": "The agent was closed", "where": None}
            raise

    async def _look(self, agent: Agent, version: str) -> dict:
        try:
            result = await inspect(agent, self.state_dir, self.servers)
            self.known[agent.id] = (version, result)
            return result
        finally:
            self.working.pop(f"{agent.id} {version}", None)

    async def close(self, agent_id: str | None = None) -> None:
        """Ends the looks into one agent, or into all."""
        tasks = [task for key, task in self.working.items() if agent_id in (None, key.split()[0])]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class Pool:
    """The agents' processes, started when needed and stopped when idle.

    The conversations of a kind that is `shared` have one process together. A run of another kind has one to
    itself, because only killing it can stop such a run; up to `crew_processes` per agent, then messages wait their turn.
    """

    def __init__(self, state_dir: Path, idle_seconds: float, crew_processes: int, servers: Servers | None = None) -> None:
        self.servers = servers
        self.state_dir = state_dir
        self.idle_seconds = idle_seconds
        self.crew_processes = crew_processes
        self.workers: dict[str, list[Worker]] = {}
        self._starting: set[asyncio.Task] = set()
        self._shared_start: dict[str, tuple[str, asyncio.Task]] = {}
        self._stopping: set[asyncio.Task] = set()
        self.leaving: set[str] = set()  # being deleted: nothing of them starts any more
        self._locks: dict[str, asyncio.Lock] = {}
        self._slots: dict[str, asyncio.Semaphore] = {}

    async def acquire(self, agent: Agent) -> Worker:
        if agent.id in self.leaving:
            raise AgentError("This agent no longer exists")
        return await (self._acquire_shared(agent) if agent.kind.shared else self._acquire_own(agent))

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
        slot = self._slots.setdefault(agent.id, asyncio.Semaphore(agent.kind.processes or self.crew_processes))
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
        return next((w for w in workers if not w.retired and (w.agent.kind.shared or w.users == 0)), None)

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
        """Ends what is starting, waits for what is stopping. The agent has no run."""
        self.retire(agent_id)
        for task in self._starting:
            if task.get_name() == agent_id:
                task.cancel()
        while tasks := [t for t in (*self._starting, *self._stopping) if t.get_name() == agent_id]:
            await asyncio.wait(tasks)
            self.retire(agent_id)

    def _start(self, agent: Agent) -> asyncio.Task:
        async def start() -> Worker:
            worker = Worker(agent, self.servers)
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
        if not worker.agent.kind.shared:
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
