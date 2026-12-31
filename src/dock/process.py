"""Agent processes: build the environment, start, talk to, stop."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path, PurePosixPath

from dock import attachments, fence, forms, heavy, linked, needs, practice, system, team, variables, waiting
from dock.agents import Agent, remember_load
from dock.config import allowed_variable, base_env, file_bytes, number
from dock.connections import Access, Swapped, through
from dock.files import COMPILED, FileProblem
from dock.limits import Full, Gate, in_dollars, too_much
from dock.messages import MAX_LINE, BadMessage, checked, explained
from dock.sandbox import Relay, SandboxProblem, There, prepare
from dock.servers import OWN_SCREEN, ServerProblem, Servers, Tool

log = logging.getLogger("dock")

PROTOCOL = 1  # of docs/design/contract.md; the worker has the same number
WORKER = Path(__file__).parent / "worker" / "_dock_worker.py"
CANCEL_TIMEOUT = 5.5  # the agent's process waits 5 s itself
LOAD_TIMEOUT = 60  # for a program that is not ours to say that it is ready
BUILD_TIMEOUT = 900
INSTALL_TIMEOUT = 3600  # packages with models in them can be gigabytes
INSPECT_TIMEOUT = 300  # for the code to be imported, when somebody only looks
BUILT = ".dock-build"  # in the agent's folder: what its last build was made from
PACKAGES_TIMEOUT = 60  # for running work to end, where its packages cannot be replaced
STAND_IN_SECRET = "sk-dock-standin-" + "0" * 32  # 48-char realistic dummy value for length validators during inspection


class AgentError(Exception):
    """A problem in words that can be shown to the person, and the line of the agent it comes from."""

    def __init__(self, message: str, where: dict | None = None, broken: bool = False) -> None:
        super().__init__(message)
        self.where = where
        self.broken = broken  # values that are missing are not why


class InstallError(AgentError):
    """Its packages or its build failed, so its code never ran."""


def why_not_installed(said: str) -> str:
    """The package and the reason, from what uv wrote, in a line. Empty when it says nothing that can be read."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", said)
    head, causes, specific, last = "", [], "", None
    for line in text.splitlines():
        if found := re.match(r"\s*(error:|\u00d7|cause:|Caused by:|\u2570\u2500\u25b6|\u251c\u2500\u25b6)\s*(.*)", line):
            if found[1] in ("error:", "\u00d7"):
                head, last = head or found[2], None
            else:
                causes.append(found[2].strip())
                last = len(causes) - 1
        elif not specific and re.search(r"(?i)\b\w*error\b\s*:", line) and not line.lstrip().startswith(("hint", "help")):
            specific, last = line.strip(), None
        elif last is not None and line.startswith((" ", "\t")) and line.strip() and not line.strip().startswith("["):
            causes[last] += f" {line.strip()}"  # uv wraps long sentences
        else:
            last = None
    reason = specific or next((c for c in reversed(causes) if c != "The build backend returned an error"), "")
    found = ": ".join(filter(None, (head, reason)))
    found = re.sub(r"://[^/@\s]+@", "://***@", found)  # the password of a package index
    return found if len(found) <= 400 else f"{found[:397]}..."


def agent_env(agent: Agent, state: Path) -> dict[str, str]:
    env = {} if agent.there else base_env() | ({} if agent.fenced else places(agent))
    for name in agent.env:
        if allowed_variable(name) and (value := agent.value_of(agent.key_for(name))):
            env[name] = value
    if agent.linked:  # Python writes nothing into the folder of the person
        env["PYTHONPYCACHEPREFIX"] = str(agent.directory.resolve() / COMPILED)
    return env | agent.kind.environment(agent, state)


def connected(access: Access, env: dict[str, str]) -> dict[str, str]:
    """A proxy of the network must not get what stays on this computer."""
    return {**env, **access.env, "NO_PROXY": ",".join(filter(None, (env.get("NO_PROXY"), "127.0.0.1")))}


def places(agent: Agent) -> dict[str, str]:
    return {name: os.environ[name] for name in agent.kind.places if name in os.environ}


def uv_path() -> str:
    return shutil.which("uv") or shutil.which("uv", path=str(Path.home() / ".local/bin")) or "uv"


def environment_of(agent: Agent) -> Path:
    """Where its packages are: in its own folder, or in DOCK_PACKAGES_DIR, as a container must not use those made for another system."""
    if agent.fenced:  # apart, as it could put anything there, and what is without a fence must not run that
        return agent.walls.packages
    if place := os.environ.get("DOCK_PACKAGES_DIR"):
        folder = agent.directory.resolve()  # its copy, for a coding agent, has packages of its own
        return Path(place).resolve() / f"{folder.name}-{hashlib.sha256(str(folder).encode()).hexdigest()[:8]}"
    return agent.directory / ".venv"


def forget_packages(agent: Agent) -> None:
    """Those outside of its folder, when it is deleted."""
    if os.environ.get("DOCK_PACKAGES_DIR") and environment_of(agent).is_dir():
        system.retry(shutil.rmtree, environment_of(agent))


@contextlib.asynccontextmanager
async def installing(agent: Agent, command: list[str], env: dict[str, str], blocked: list[str]):
    """The command and variables of an install or a build step: behind the fence of the agent, when it has one.
    An install can run code of the agent. `blocked` gets what the fence refused."""
    if not agent.fenced:
        yield command, env
        return
    if problem := fence.unavailable():
        raise AgentError(f"{agent.name} cannot start: {problem}")
    needs = agent.kind.needs(agent)
    agent.walls.packages.mkdir(parents=True, exist_ok=True)
    needs.write.append(agent.walls.packages)
    around = fence.Fence(agent.walls, needs, installs=True, note=blocked.append)
    try:
        await around.open()
        wrapped = around.command(command, agent.code), around.environment(env)
        yield wrapped
    finally:
        around.close()


async def uv(agent: Agent, *options: str, blocked: list[str] | None = None, said: list[str] | None = None, what: str = "sync") -> int:
    """Runs `uv sync`, or `uv lock`, for the agent; returns its exit code. `said` gets what it wrote."""
    command = [uv_path(), what, "--quiet", *options, "--project", str(agent.directory)]
    env = base_env() | {"UV_PROJECT_ENVIRONMENT": str(environment_of(agent))}
    async with installing(agent, command, env, [] if blocked is None else blocked) as (command, env):
        try:
            heard = None if said is None else said.append
            process, group = await system.start(*command, heard=heard, env=env, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL)
        except OSError as error:
            log.error("Could not start uv (%s): %s", uv_path(), error)
            raise AgentError("uv is not installed" if isinstance(error, FileNotFoundError) else "uv could not be started; see the service log") from None
        try:
            async with asyncio.timeout(INSTALL_TIMEOUT):
                return await process.wait()
        except TimeoutError:
            raise InstallError(f"Installing the packages of {agent.name} took longer than {INSTALL_TIMEOUT // 60} minutes") from None
        finally:
            if process.returncode is None:
                group.kill()
            await group.gone()


async def interpreter(agent: Agent, light: heavy.Light | None = None) -> str:
    """The Python of the agent's own uv environment (ours when it has no pyproject.toml). With `light`, big packages are not installed; it gets which."""
    if agent.packages:
        agent = replace(agent, directory=agent.packages, packages=None)
    if agent.kind.code and agent.linked:
        try:
            await asyncio.to_thread(linked.derive, agent.directory, agent.kind)
        except FileProblem as problem:
            raise InstallError(str(problem)) from None
    if not agent.kind.code or not (agent.directory / "pyproject.toml").is_file():
        return sys.executable
    python = environment_of(agent) / system.VENV_PYTHON
    if system.LOCKS_FILES and any(w.agent.directory == agent.directory for w in LIVING):
        if await uv(agent, "--quiet", "--check") == 0:  # it says nothing at all
            return str(python)
        await packages_unused(agent)
    blocked: list[str] = []
    said: list[str] = []
    code = await uv(agent, blocked=blocked, said=said, what="lock") if light else 0
    if light and code == 0:
        light.read(agent.directory / "uv.lock", agent.kind.packages)
    if code == 0:
        code = await uv(agent, *(word for name in (light.skip if light else ()) for word in ("--no-install-package", name)), blocked=blocked, said=said)
    if code != 0:
        log.error("uv sync for agent %s ended with code %s", agent.id, code)
        why = why_not_installed("".join(said)[-20_000:])
        for name in filter(variables.may_be_secret, agent.env):
            if name not in agent.values and len(value := agent.value_of(agent.key_for(name)) or "") >= 6:
                why = why.replace(value, "***")
        text = f"Could not install the packages of {agent.name}: {why}" if why else f"Could not install the packages of {agent.name}; see the service log"
        raise InstallError(f"{text}{''.join(f'. {one}' for one in blocked[:1])}")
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


building: dict[Path, asyncio.Lock] = {}


async def build(agent: Agent) -> None:
    """Builds the agent when its files changed since the last time."""
    steps = agent.kind.build(agent)
    if not steps:
        return
    async with building.setdefault(agent.directory, asyncio.Lock()):
        note = agent.directory / BUILT
        if agent.fenced:  # the agent can write its folder, so a link there must not say where we write
            agent.walls.data.mkdir(parents=True, exist_ok=True, mode=0o700)
            note = agent.walls.data / BUILT
        try:
            before = note.read_text(encoding="utf-8")
        except (OSError, ValueError):
            before = ""
        # The version is taken again, as a message may have waited here for a build.
        if before == f"{agent.fingerprint()} {agent.build}" and shutil.which(agent.kind.command(agent)[0]):
            return
        if system.LOCKS_FILES:
            await packages_unused(agent)
        for step in steps:
            await run_step(agent, step)
        try:
            note.write_text(f"{agent.fingerprint()} {agent.build}", encoding="utf-8")
        except OSError as error:
            log.warning("Agent %s will be built again next time: %s", agent.id, error)


async def run_step(agent: Agent, step: list[str]) -> None:
    said: list[str] = []
    blocked: list[str] = []
    log.info("Building agent %s: %s", agent.id, " ".join(step))
    async with installing(agent, step, base_env() | ({} if agent.fenced else places(agent)), blocked) as (command, env):
        await built(agent, step, command, env, said, blocked)


async def built(agent: Agent, step: list[str], command: list[str], env: dict[str, str], said: list[str], blocked: list[str]) -> None:
    try:
        process, group = await system.start(*command, heard=said.append, env=env, cwd=agent.code, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE)
    except OSError as error:
        log.error("Could not start %s: %s", step[0], error)
        raise AgentError(f"{Path(step[0]).name} could not be started; see the service log") from error
    try:
        async with asyncio.timeout(BUILD_TIMEOUT):
            shown = (await process.stdout.read()).decode("utf-8", "replace")
            code = await process.wait()
    except TimeoutError:
        raise AgentError(f"Building {agent.name} took longer than {BUILD_TIMEOUT // 60} minutes") from None
    finally:
        group.kill()
        await group.gone()
    if code != 0:
        log.error("Building agent %s ended with code %s\n%s", agent.id, code, shown)
        problem, where = explained("".join(said) + "\n" + shown, agent.code)
        text = f"Could not build {agent.name}: {problem}" if problem else f"Could not build {agent.name}; see the service log"
        raise InstallError(f"{text}{''.join(f'. {one}' for one in blocked[:1])}", where)


LIVING: set[Worker] = set()  # those whose process may still run


class Worker:
    def __init__(self, agent: Agent, servers: Servers | None = None, answers: list[dict] | None = None) -> None:
        """`answers`: those of models and tools for a practice run, in which nobody is asked."""
        self.agent, self.servers, self.answers = agent, servers, answers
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
        self.files = Path()  # where the files of its messages are
        self.there: There | None = None  # its sandbox, when it runs in one
        self.relay: Relay | None = None  # to its model, from there
        self._runs: dict[str, asyncio.Queue] = {}
        self._cancels: dict[str, asyncio.Future] = {}
        self._loaded: asyncio.Future | None = None
        self._described: asyncio.Future | None = None
        self._offered: asyncio.Future | None = None
        self._reader: asyncio.Task | None = None
        self._secrets = [agent.value_of(agent.key_for(name)) or "" for name in agent.env if variables.may_be_secret(name) and name not in agent.values]  # as they are now; they can be set anew while it runs
        self.access: Access | None = None  # to its model, when that is asked through agent-dock
        self._asked = False  # a model, as far as its framework tells
        self._words = ""  # the last of what a program that is not ours wrote to stderr
        self.fence: fence.Fence | None = None  # around it, when it runs behind one
        self.attended: dict[str, bool] = {}  # by run: whether a person can be asked
        self._blocked: list[str] = []  # by the fence, while it loaded
        self._sites: dict[asyncio.Future, str] = {}  # questions of the fence that wait, with their run

    @property
    def alive(self) -> bool:
        return self.process is not None and self.process.returncode is None and not self._reader.done()

    async def start(self, checkpoint: Path, state_dir: Path | None = None, extra_env: dict | None = None, load_seconds: float | None = None, light: heavy.Light | None = None, allow_gone_servers: bool = False) -> None:
        """`load_seconds`: how long loading its code may take, once its packages are there. `light`: big packages and models have stand-ins."""
        foreign = self.agent.kind.command is not None  # not our worker
        if self.agent.requires and needs.book.wake is not None:
            try:
                await needs.book.wake(self.agent.keys_of or self.agent.counted_as or self.agent.id)
            except FileProblem as problem:
                raise AgentError(str(problem)) from None
        self.files = checkpoint.with_name(f"{self.agent.id}.files")
        if self.agent.fenced:  # before anything of it runs, or is installed
            if problem := fence.unavailable():
                raise AgentError(f"{self.agent.name} cannot start: {problem}")
            # What a framework saves is where only this agent writes.
            data = self.agent.walls.data / "data" if state_dir is not None and checkpoint.parent == state_dir else checkpoint.parent / "fenced"
            data.mkdir(parents=True, exist_ok=True, mode=0o700)
            checkpoint = data / checkpoint.name
        if self.agent.in_sandbox:
            command = await self._go_there(checkpoint, state_dir)
            checkpoint = self._checkpoint_there(checkpoint, state_dir)
        elif foreign:
            try:
                await build(self.agent)
            except AgentError as problem:
                if state_dir is not None:
                    remember_load(state_dir, self.agent, str(problem))
                raise
            self.version = self.agent.fingerprint()  # a build may write files too
            command = self.agent.kind.command(self.agent)
        else:
            command = [await interpreter(self.agent, light), str(WORKER)]
        if self.servers is not None and (self.agent.servers or self.agent.agents):
            try:
                mates, missing = await asyncio.to_thread(team.tools_for, self.agent, self.servers.load)
                wanted = [replace(s, there=self.there.sandbox) if s is OWN_SCREEN else s for s in self.agent.servers]
                self.tools, self.gone = await self.servers.tools_for(self.agent.code, wanted)
                self.tools, self.gone = self.tools | mates, self.gone + missing
            except ServerProblem as problem:
                if not allow_gone_servers:
                    raise AgentError(str(problem)) from problem
                self.gone = [str(problem)]  # only a look: the rest can still be seen
        self.tools = {**self.tools, **self.agent.page_tools}
        try:
            options = self.agent.kind.options(self.agent)
        except OSError as error:
            raise AgentError(f"{self.agent.name} could not be prepared: {error.strerror or error}") from error
        env = agent_env(self.agent, checkpoint.parent) | (extra_env or {})
        if self.agent.connection:
            self.access = await through.open(self.agent.connection, self.agent.budget)
            self._secrets += [self.access.key, self.access.token]
            env = connected(self.access, env)
            if self.answers is not None:  # its code finds an address, and nobody answers there
                through.shut(self.access)
                self.access = None
        elif self.agent.swap and self.answers is None:
            self.access = await through.swapped(self.agent, state_dir)
            self.access.note = self._note
            self._secrets += [*self.access.secrets, self.access.token]
            env = connected(self.access, env)
        if self.answers is not None:
            env = practice.environment(self.agent, env)
        try:
            if self.there:
                await self._start_there(command, env, foreign)
            else:
                if self.agent.fenced:
                    command, env = await self._fenced(command, env, checkpoint.parent)
                self.process, self.group = await system.start(
                    *command, heard=self._hear if foreign else None, env=env, cwd=self.agent.code,
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=64 * 1024 * 1024,
                )
        except OSError as error:
            self._shut()
            log.error("Could not start the process of agent %s with %s: %s", self.agent.id, command[0], error)
            raise AgentError(f"{self.agent.name} could not be started; see the service log") from error
        LIVING.add(self)
        self._loaded = asyncio.get_running_loop().create_future()
        self._reader = asyncio.create_task(self._read())
        self._send({
            "op": "load", "protocol": PROTOCOL, "framework": self.agent.framework, "adapter": self.agent.kind.adapter, "made_with": list(self.agent.kind.packages),
            "agent_dir": self.there.folder if self.there else str(self.agent.code),
            "name": self.agent.name, "env": self.agent.given, "entry": self.agent.entry,
            "input": self.agent.input, "output": self.agent.output, "model": self.agent.code_model if self.agent.swap else self.agent.model, "checkpoint": str(checkpoint),
            "store": str(checkpoint.with_name(f"{self.agent.id}.store.sqlite3")), "memory": self.agent.memory,
            **({"takes": forms.names(self.agent.takes)} if self.agent.takes else {}), **({"returns": forms.names(self.agent.returns)} if self.agent.returns else {}),
            **({"accepts": self.agent.accepts} if self.agent.accepts else {}), **self.agent.shows.for_process(),
            **({"page_state": forms.names(self.agent.page_state)} if self.agent.page_state else {}),
            **({"returning": forms.for_model(self.agent.returns)} if self.agent.returns and not foreign else {}),
            **({} if foreign else {"files": str(self.there.root / "files" if self.there else self.files)}),
            **({"stand_ins": light.stand_ins} if light and light.stand_ins else {}),
            **({"practice": self.answers} if self.answers is not None else {}),
            "options": options, "tools": [tool.for_agent() for tool in self.tools.values()],
        })
        try:
            reply = await asyncio.wait_for(self._loaded, LOAD_TIMEOUT if foreign else load_seconds)
        except TimeoutError:
            await self.kill()
            why = "It has to answer load, see the guide Agents in any language" if foreign else "Its code may be waiting for a server or a database while it is imported"
            reply = {"ok": False, "protocol": PROTOCOL, "problem": f"{self.agent.name} did not say that it is ready. {why}"}
        if foreign:
            reply = await self._as_ours(reply)
        same = reply.get("protocol") == PROTOCOL
        if reply.get("ok") and not same:
            reply = {"ok": False, "problem": f"{self.agent.name} speaks another version of the contract than agent-dock"}
        if state_dir is not None and same and not self.agent.missing_variable():
            remember_load(state_dir, self.agent, None if reply["ok"] else reply["problem"])
        if not reply.get("ok"):
            await self.stop()
            said = reply.get("problem") or f"{self.agent.name} did not start; see the service log"
            raise AgentError(f"{said}{''.join(f'. {one}' for one in self._blocked[:1])}", reply.get("where"), reply.get("broken") is True)
        self.info = reply

    async def _fenced(self, command: list[str], env: dict[str, str], data: Path) -> tuple[list[str], dict[str, str]]:
        """The same behind its fence."""
        needs = self.agent.kind.needs(self.agent)
        self.files.mkdir(parents=True, exist_ok=True, mode=0o700)
        needs.read.append(self.files)  # those of its messages
        needs.write.append(data)
        self.fence = fence.Fence(self.agent.walls, needs, nests=self.agent.kind.nests, ports=[self.access.port] if self.access else [], ask=None if self.agent.boxed and self.agent.network else self._ask_site, note=self._note)
        await self.fence.open()
        return self.fence.command(command, self.agent.code), self.fence.environment(env)

    async def _ask_site(self, host: str, port: int) -> bool:
        """Asks the person, when it is clear whose request this is, and one is there."""
        if len(self._runs) != 1:
            return False
        [(run, queue)] = self._runs.items()
        if not self.attended.get(run):
            return False
        answered = asyncio.get_running_loop().create_future()
        self._sites[answered] = run
        queue.put_nowait({"type": "site", "id": f"site-{secrets.token_hex(6)}", "host": host, "port": port, "answered": answered})
        try:
            async with asyncio.timeout(number("DOCK_ANSWER_MINUTES", "30", float) * 60):
                return await answered
        except TimeoutError:
            return False
        finally:
            self._sites.pop(answered, None)

    def _note(self, text: str, fine: bool = False) -> None:
        """Something was refused: it is told to the runs that may have asked for it."""
        if not self._runs:
            self._blocked.append(text)
        for queue in self._runs.values():
            queue.put_nowait({"type": "fenced", "text": text, "fine": fine})

    async def _go_there(self, checkpoint: Path, state_dir: Path | None) -> list[str]:
        """Prepares its sandbox; returns the command that starts it there."""
        version = self.agent.fingerprint()
        try:
            self.there = await prepare(self.agent, state_dir or checkpoint.parent)
        except SandboxProblem as problem:
            why, where = explained(problem.said, self.agent.code) if problem.said else (None, None)
            raise AgentError(f"{problem}: {why}" if why else str(problem), where) from problem
        self.version, self.agent = version, replace(self.agent, there=str(self.there.root))
        return self.agent.kind.command(self.agent) if self.agent.kind.command else [self.there.python, str(self.there.root / "worker" / WORKER.name)]

    def _checkpoint_there(self, checkpoint: Path, state_dir: Path | None) -> PurePosixPath:
        return self.there.root / ("state" if checkpoint.parent == state_dir else "look") / checkpoint.name

    async def _start_there(self, command: list[str], env: dict[str, str], foreign: bool) -> None:
        try:
            if self.access:
                self.relay = await Relay(self.access.port).start(self.there)
                env = {name: value.replace(f"127.0.0.1:{self.access.port}", f"127.0.0.1:{self.relay.port}") for name, value in env.items()}
            self.process = self.group = await self.there.start(command, env, self._hear if foreign else None)
        except SandboxProblem as problem:
            self._shut()
            raise AgentError(str(problem)) from problem

    def _hear(self, text: str) -> None:
        if self.there:  # so that a line of its code can be found here
            text = text.replace(self.there.folder, str(self.agent.code))
        self._words = (self._words + text)[-8000:]

    async def _as_ours(self, reply: dict) -> dict:
        """What a program that is not ours answered to `load`, with what it left out."""
        if not reply.get("ok") and "problem" not in reply:  # it ended
            await asyncio.wait([self._reader])
            problem, where = explained(self._words, self.agent.code)
            why = f"{self.agent.name} ended before it was ready"
            return {"ok": False, "protocol": PROTOCOL, "problem": f"{why}: {self._hide(problem)}" if problem else f"{why}; see the service log", "where": where}
        abilities = {*reply.get("abilities", []), "waits"} - {"shared", "offers"}
        return {**reply, "abilities": sorted(abilities if "keeps" in abilities else abilities | {"history"})}

    def _hide(self, text: str) -> str:
        """Without the values of the agent's variables."""
        for value in self._secrets:
            if len(value) >= 6:
                text = text.replace(value, "***")
        return text

    def _understood(self, line: bytes) -> dict | None:
        """The message in a line of a program that is not ours, or None when it is something else."""
        shown = self._hide(line.decode("utf-8", "replace").rstrip()[:MAX_LINE])
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            event = None
        if not isinstance(event, dict) or "type" not in event:
            log.info("%s printed: %s", self.agent.id, shown)
            return None
        try:
            event = checked(event)
        except (BadMessage, RecursionError) as problem:
            log.error("Agent %s sent a message that is not right: %s: %s", self.agent.id, problem, shown)
            text = f"{self.agent.name} sent a message that is not right: {problem}"
            kind = event.get("type")
            if kind in ("loaded", "described"):
                return {"type": kind, "ok": False, "protocol": PROTOCOL, "problem": text}
            return {"type": "error", "run": event.get("run") if isinstance(event.get("run"), str) else next(iter(self._runs), ""), "message": text, "where": None}
        if (future := {"loaded": self._loaded, "described": self._described}.get(event["type"], self)) is None or (future is not self and future.done()):
            return None  # nobody asked
        for name in ("message", "problem"):
            if name in event:
                event[name] = self._hide(event[name])
        return event

    async def describe(self) -> dict:
        self._described = asyncio.get_running_loop().create_future()
        self._send({"op": "describe"})
        reply = await self._described
        if "view" not in reply:
            raise AgentError(reply.get("problem", "The agent's process stopped"))
        return reply["view"]

    async def offered(self) -> dict:
        """The tools of the MCP servers in its code, by server."""
        if self._offered is None or self._offered.done():
            self._offered = asyncio.get_running_loop().create_future()
            self._send({"op": "offered"})
        reply = await asyncio.shield(self._offered)
        if "servers" not in reply:
            raise AgentError(reply.get("problem", "The agent's process stopped"))
        return {name: {**one, **({"problem": self._hide(one["problem"])} if "problem" in one else {})} for name, one in reply["servers"].items()}

    async def _read(self) -> None:
        try:
            while line := await self.process.stdout.readline():
                event = self._understood(line) if self.agent.kind.command else json.loads(line)
                if event is None:
                    continue
                if event["type"] == "loaded":
                    self._loaded.set_result(event)
                elif event["type"] == "described":
                    self._described.set_result(event)
                elif event["type"] == "offered":
                    self._offered.set_result(event)
                elif event["type"] == "cancelled":
                    future = self._cancels.get(event["run"])
                    if future and not future.done():
                        future.set_result(event["clean"])
                elif event["type"] == "uncall":
                    self.given_up.add(event["id"])
                elif queue := self._runs.get(event["run"]):
                    self._unswapped(event)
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
            if self._offered is not None and not self._offered.done():
                self._offered.set_result({})
            for queue in self._runs.values():
                queue.put_nowait({"type": "error", "message": "The agent's process stopped"})
            for future in self._cancels.values():
                if not future.done():
                    future.set_result(True)
            self._shut()
            await self.group.gone()
            LIVING.discard(self)

    def _unswapped(self, event: dict) -> None:
        """An address in the code itself goes past us, and a person should know who answered."""
        if isinstance(self.access, Swapped):
            self._asked = self._asked or event["type"] == "trace" and event.get("kind") == "model"
            if event["type"] == "done" and self._asked and not self.access.total:
                self.access.say("Its code asks a model at an address of its own, so the model you chose was not asked")

    def _shut(self) -> None:
        if self.access is not None:
            through.shut(self.access)
        if self.relay is not None:
            self.relay.close()
        if self.fence is not None:
            self.fence.close()
        for answered in self._sites:
            if not answered.done():
                answered.set_result(False)

    def counted(self) -> dict | None:
        """The tokens of its run, when only that one can have used them. For a kind that does not tell them itself."""
        return self.access.tokens() if self.access and not self.agent.kind.shared else None

    def paid(self) -> dict | None:
        """The same in money."""
        cost = self.access.cost() if self.access and not self.agent.kind.shared else None
        return in_dollars(cost) if cost is not None else None

    def _send(self, command: dict) -> None:
        self.process.stdin.write((json.dumps(command) + "\n").encode())

    def run(self, run_id: str, attended: bool = False, **request) -> asyncio.Queue:
        """`attended`: a person is there, whom the fence can ask."""
        if not self.alive:
            raise AgentError("The agent's process stopped")
        if self.access is not None:
            self.access.begin()
        if self.fence is not None and not self._runs:
            self.fence.begin()
        self.attended[run_id] = attended
        if self.agent.swap:  # the code knows its own names only
            request["model"] = self.agent.code_model
        if self.answers is not None:
            request["practice"] = True
        elif self.agent.record:
            request["record"] = True
        queue = self._runs[run_id] = asyncio.Queue()
        self._send({"op": "run", "run": run_id, "name": self.agent.name, "env": self.agent.given, **request})
        return queue

    async def place(self, path: Path) -> str:
        """Where the agent finds a file of a message."""
        if not self.there:
            return str(path)
        try:
            return await self.there.put(f"files/{path.parent.name}/{path.name}", await asyncio.to_thread(path.read_bytes))
        except SandboxProblem as problem:
            raise AgentError(str(problem)) from problem

    async def fetch(self, path: str, largest: int) -> bytes:
        """What is in a file the agent gives. Raises attachments.Refused."""
        if not self.there:
            return await asyncio.to_thread(attachments.fetched, self.agent, path, largest, self.fence.tmp if self.fence else None)
        try:
            return await self.there.get(path, largest)
        except SandboxProblem as problem:
            raise attachments.Refused(str(problem)) from problem

    async def given(self, event: dict, already: int, largest: int) -> dict:
        """The file of an event, when the agent may give it. `already`: how many it gave. Raises attachments.Refused."""
        if already >= attachments.MOST:
            raise attachments.Refused(f"An agent can give at most {attachments.MOST} files with one reply")
        data = await self.fetch(event["path"], largest)
        return attachments.made(event.get("name") or re.split(r"[/\\]", event["path"])[-1], "", data)

    async def take(self, run_id: str, event: dict, already: int) -> dict | None:
        """The same where no service is behind it, with the answer the agent waits for. Raises when it did not want one and the file is refused."""
        try:
            file = await self.given(event, already, file_bytes())
        except attachments.Refused as problem:
            if "id" not in event:
                raise
            self.answer(run_id, event["id"], False, str(problem))
            return None
        if "id" in event:
            self.answer(run_id, event["id"], True, file["name"])
        return file

    def answer(self, run_id: str, call: str, ok: bool, text: str, pictures: list[dict] = ()) -> None:
        """The result of a tool the agent wanted to use."""
        if self.alive:
            self._send({"op": "result", "run": run_id, "id": call, "ok": ok, "text": text, **({"pictures": pictures} if pictures else {})})

    def forget(self, run_id: str) -> None:
        self._runs.pop(run_id, None)
        self.attended.pop(run_id, None)
        for answered, run in self._sites.items():
            if run == run_id and not answered.done():
                answered.set_result(False)

    async def cancel(self, run_id: str) -> None:
        """Stops a run; kills the whole process when the run does not stop."""
        if not self.alive:
            return
        if not (self.agent.kind.shared or self.agent.kind.stops):  # nothing else runs in it, and not every kind can stop by itself
            await self.kill()
            return
        if (going_on := self._cancels.get(run_id)) is not None:  # a person stops it just when its time is over
            await asyncio.wait([going_on], timeout=CANCEL_TIMEOUT)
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


OFFLINE = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}


def waits(left: heavy.Light | None) -> dict:
    return {"waits": about} if left and (about := left.for_page()) else {}


async def inspect(agent: Agent, state_dir: Path, servers: Servers | None = None, light: bool = False, seconds: float = INSPECT_TIMEOUT) -> dict:
    """Loads the agent in a process of its own, takes no message, and says what is in it. `light`: without what is big to download; `waits` says what that is."""
    left = heavy.Light(await asyncio.to_thread(heavy.local_models, agent.code)) if light and agent.kind.code and agent.kind.command is None and not agent.in_sandbox else None
    # Code that wants a key while loading gets a stand-in, so an agent can be seen before its keys are set.
    missing = {
        name: STAND_IN_SECRET if variables.is_secret(name) and not name.upper().endswith(("URL", "URI", "ENDPOINT")) else variables.stand_in(name)
        for name in agent.unfilled()
    }
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        worker = Worker(agent, servers)
        try:
            await worker.start(Path(scratch) / "checkpoints.sqlite3", state_dir, missing | (OFFLINE if left else {}), seconds, left, allow_gone_servers=True)
            info = worker.info
            return {
                "ok": True, "input": info["input"], "output": info["output"], "inputs": info["inputs"],
                "warnings": [*info.get("warnings", []), *worker.gone], "abilities": info["abilities"],
                **(await worker.describe() if {"picture", "offers"} & set(info["abilities"]) else {}),
                **waits(left),
            }
        except AgentError as error:
            found = {"ok": False, "problem": str(error), "where": error.where, **waits(left)}
            if missing and not error.broken and not isinstance(error, InstallError):  # its code ran with stand-ins: the values are what to see to first
                names = list(dict.fromkeys(agent.key_for(name) for name in missing))
                found = {"ok": False, "problem": f"Needs values: {', '.join(names)}", "needs": names, "detail": str(error), "where": None, **waits(left)}
            return found
        finally:
            await worker.stop()


def offered(state_dir: Path, agent: Agent) -> list[dict]:
    """The models one may choose for an agent whose program knows them: those of agent.yaml, else what the program told when it was last looked at."""
    if agent.problem or not agent.kind.own_models:
        return []
    if agent.models:
        return [{"id": one, "name": one} for one in dict.fromkeys(filter(None, (agent.model, *agent.models)))]
    try:
        found = json.loads((state_dir / f"{agent.id}.look.json").read_text(encoding="utf-8"))["found"]["models"]
        return [{"id": one["id"], "name": one["name"]} for one in found]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def made_by() -> int:
    """Changes when agent-dock may describe an agent in another way."""
    return max(path.stat().st_mtime_ns for path in WORKER.parent.glob("*.py"))


class Inspector:
    """What is in each agent, remembered until its files change.

    To look, a process loads the agent's framework, which takes seconds. So what was found is kept on disk too. After a start of the service
    that is shown at once, marked `checking`, while one look goes on behind it: packages or a program may have changed meanwhile.
    """

    def __init__(self, state_dir: Path, servers: Servers | None = None) -> None:
        self.state_dir, self.servers = state_dir, servers
        self.known: dict[str, tuple[str, dict]] = {}
        self.working: dict[str, asyncio.Task] = {}

    async def look(self, agent: Agent, fresh: bool = False, settled: bool = False, whole: bool = False) -> dict:
        """`fresh` looks again. `settled` waits for the look that goes on. `whole`: also what is big to download, for an agent that waits for that."""
        version = agent.fingerprint()
        known = self.known.get(agent.id)
        if not fresh and f"{agent.id} {version}" not in self.working and (held := waiting.held(self.state_dir, agent.id)) and held.get("version", version) == version:
            return held
        if known and known[0] == version and not fresh:
            return known[1]
        task = self.working.get(f"{agent.id} {version}")
        if task is not None and fresh:  # "Load again" while one look goes on, which may hang: that one ends
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            task = self.working.get(f"{agent.id} {version}")
        if task is None:
            task = asyncio.create_task(self._look(agent, version, whole))
            self.working[f"{agent.id} {version}"] = task
        if not fresh and not settled and (kept := await asyncio.to_thread(self._kept, agent, version)):
            return {**kept, "checking": True}
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.cancelled():
                return {"ok": False, "problem": "The agent was closed", "where": None}
            raise

    async def _look(self, agent: Agent, version: str, whole: bool) -> dict:
        try:
            light = not whole and waiting.held(self.state_dir, agent.id) is not None
            found = await inspect(agent, self.state_dir, self.servers, light, INSTALL_TIMEOUT if whole else INSPECT_TIMEOUT)
            if whole and not found["ok"] and not found.get("needs") and (seen := waiting.held(self.state_dir, agent.id)) and seen["ok"]:
                return found | {"new": True}  # its graph stays, as it was seen without what is big
            result = waiting.tried(self.state_dir, agent.id, found | ({"version": version} if "waits" in found else {}))
            self.known[agent.id] = (version, result)
            await asyncio.to_thread(self._keep, agent, version, result)
            return result
        except Exception:
            log.exception("Could not look into agent %s", agent.id)
            raise
        finally:
            if self.working.get(f"{agent.id} {version}") is asyncio.current_task():
                del self.working[f"{agent.id} {version}"]

    def _file(self, agent: Agent) -> Path:
        return self.state_dir / f"{agent.id}.look.json"

    def _kept(self, agent: Agent, version: str) -> dict | None:
        try:
            kept = json.loads(self._file(agent).read_text(encoding="utf-8"))
            return kept["found"] if kept["version"] == f"{version} {made_by()}" else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _keep(self, agent: Agent, version: str, found: dict) -> None:
        """Only what could be loaded: a problem may be gone the next time."""
        file = self._file(agent)
        partial = file.with_name(f"{file.name}.{secrets.token_hex(4)}")
        try:
            if not found["ok"]:
                file.unlink(missing_ok=True)
                return
            partial.write_text(json.dumps({"version": f"{version} {made_by()}", "found": found}), encoding="utf-8")
            system.retry(os.replace, partial, file)
        except OSError as error:
            log.warning("What is in agent %s could not be kept: %s", agent.id, error)
            partial.unlink(missing_ok=True)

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
        self._gates: dict[str, Gate] = {}

    async def acquire(self, agent: Agent) -> Worker:
        if agent.id in self.leaving:
            raise AgentError("This agent no longer exists")
        if held := waiting.held(self.state_dir, agent.id):
            raise AgentError(waiting.BIG if held.get("waits") else waiting.WORDS)
        gate, most = self._gates.setdefault(agent.id, Gate()), agent.limits.at_once
        if not agent.kind.shared:  # each takes a process of its own
            most = min(filter(None, (most, agent.kind.processes))) if agent.kind.processes else most or self.crew_processes
        try:
            await gate.enter(most, agent.limits.waiting)
        except Full:
            raise AgentError(too_much(agent.name, gate.working, gate.waiting)) from None
        return await (self._acquire_shared(agent, gate) if agent.kind.shared else self._acquire_own(agent, gate))

    async def _acquire_shared(self, agent: Agent, gate: Gate) -> Worker:
        try:
            async with self._locks.setdefault(agent.id, asyncio.Lock()):
                worker = self._living(agent)
                if worker is None:
                    version = agent.fingerprint()
                    started, task = self._shared_start.get(agent.id, ("", None))
                    version = f"{version} {agent.swap}"
                    if task is None or task.done() or started != version:
                        task = self._start(agent)
                        self._shared_start[agent.id] = (version, task)
                    worker = await asyncio.shield(task)  # a stopped message must not stop a start
                worker.users += 1
                return worker
        except BaseException:
            gate.leave()
            raise

    async def _acquire_own(self, agent: Agent, gate: Gate) -> Worker:
        worker = self._living(agent)
        if worker is None:
            task = self._start(agent)
            try:
                worker = await asyncio.shield(task)
            except BaseException:
                # Stopped while starting: the process is kept, idle, for the next message.
                task.add_done_callback(lambda _: gate.leave())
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
        return next((w for w in workers if not w.retired and w.agent.swap == agent.swap and (w.agent.kind.shared or w.users == 0)), None)

    def refresh(self, agent: Agent) -> None:
        """Ends idle processes that have older files of the agent, also when it was changed outside of the page."""
        self._living(agent)

    def retire(self, agent_id: str) -> None:
        """Files of the agent changed. Work in progress is left to finish."""
        for worker in self.workers.get(agent_id, []):
            worker.retired = True
        self._shared_start.pop(agent_id, None)
        self._sweep(agent_id)

    async def end(self, agent_id: str) -> None:
        """Ends its processes at once, with their runs."""
        self.retire(agent_id)
        for worker in list(self.workers.get(agent_id, [])):
            await worker.kill()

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
        self._gates[worker.agent.id].leave()
        if worker.retired:
            self._sweep(worker.agent.id)

    def at_work(self, agent_id: str) -> bool:
        """Whether a process of it is there, or starts."""
        return any(worker.alive for worker in self.workers.get(agent_id, ())) or any(task.get_name() == agent_id for task in self._starting)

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
