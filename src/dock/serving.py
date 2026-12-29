"""The web servers of agents. A person starts one on the page; it listens on this computer only and ends with agent-dock."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import socket
from collections import deque
from collections.abc import Callable
from pathlib import Path

from dock import fence, system, waiting
from dock.agents import Agent
from dock.config import words
from dock.connections import through
from dock.files import FileProblem
from dock.needs import Services, has_pages
from dock.process import AgentError, agent_env, connected, environment_of, interpreter
from dock.variables import may_be_secret, stand_in

log = logging.getLogger("dock")

SETUP_SECONDS = 600
LOAD_SECONDS = 3600  # for data: a model may be asked for each part of it
LINES = 200  # of its log that are kept
LINE = 2000  # characters of one
GUIDES = ("/docs", "/redoc", "/swagger", "/api/docs", "/api/")  # where APIs usually describe themselves


def free_port() -> int:
    with socket.socket() as one:
        one.bind(("127.0.0.1", 0))
        return one.getsockname()[1]


async def surroundings(agent: Agent, state_dir: Path, say: Callable[[str], None]) -> dict[str, str]:
    """The variables of a program from an agent's code, with its packages in place."""
    env = agent_env(agent, state_dir) | {"PYTHONUNBUFFERED": "1"}
    if agent.kind.code and (agent.directory / "pyproject.toml").is_file():
        say("Installing packages")
        python = Path(await interpreter(agent))
        env["VIRTUAL_ENV"] = str(environment_of(agent))
        env["PATH"] = os.pathsep.join(filter(None, (str(python.parent), env.get("PATH"))))
    return env


async def set_up(agent: Agent, state_dir: Path, say: Callable[[str], None]) -> None:
    """Runs `setup` of agent.yaml, for example to make the tables of a database."""
    if agent.setup:
        await run_command(agent, state_dir, say, agent.setup, SETUP_SECONDS)


async def run_command(agent: Agent, state_dir: Path, say: Callable[[str], None], line: str, seconds: float, more: dict[str, str] | None = None) -> None:
    """Runs a command of agent.yaml in the folder of the agent, with its packages and variables. `say` gets each line of its output."""
    # A key of a model is not needed for tables, but the code may ask for it as it loads.
    names = [*agent.unfilled(), *([agent.connection.provider.variable] if agent.connection else [])]
    env = {name: stand_in(name) for name in names} | await surroundings(agent, state_dir, say) | (more or {})
    command = words(line)
    if (found := shutil.which(command[0], path=env.get("PATH"))) is None:
        raise AgentError(f"There is no program {command[0]}")
    say(line)
    process, group = await system.start(*system.tied([found, *command[1:]]), merged=True, env=env, cwd=agent.directory, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    try:
        secrets = [value for name in agent.env if may_be_secret(name) and name not in agent.values and len(value := agent.value_of(agent.key_for(name)) or "") >= 6]
        tail: deque[str] = deque(maxlen=5)
        async with asyncio.timeout(seconds):
            rest = b""
            while data := await process.stdout.read(65536):
                *lines, rest = (rest + data).split(b"\n")
                for one in lines + ([rest] if process.stdout.at_eof() and rest else []):
                    text = one.decode("utf-8", "replace").rstrip("\r")[:LINE]
                    for value in secrets:
                        text = text.replace(value, "***")
                    tail.append(text)
                    say(text)
            code = await process.wait()
        if code:
            raise AgentError(f"{line} ended with code {code}" + (f": {tail[-1]}" if tail else ""))
    except TimeoutError:
        raise AgentError(f"{line} took longer than {seconds // 60:.0f} minutes") from None
    finally:
        group.kill()
        await group.gone()
        process.stdin.close()
        await process.wait()


class Running:
    def __init__(self, port: int | None) -> None:
        self.folder: tuple[Path, str] | None = None  # the agent and the folder in it, of pages that are only files; then there is no process and no port
        self.port = port
        self.state = "starting"  # running, ended
        self.problem = ""
        self.pages = False  # whether it has pages to look at, or only an API
        self.guide = ""  # of an API without pages: where it describes itself
        self.lines: deque[str] = deque(maxlen=LINES)
        self.task: asyncio.Task | None = None


class WebServers:
    def __init__(self, state_dir: Path, services: Services) -> None:
        self.state_dir, self.services = state_dir, services
        self.running: dict[str, Running] = {}

    def about(self, agent_id: str) -> dict:
        one = self.running.get(agent_id)
        if one is None:
            return {"state": "stopped", "port": None, "problem": "", "pages": False, "guide": "", "log": []}
        return {"state": one.state, "port": one.port, "problem": one.problem, "pages": one.pages, "guide": one.guide, "log": list(one.lines)}

    async def start(self, agent: Agent) -> None:
        if (one := self.running.get(agent.id)) and one.state != "ended":
            raise FileProblem("Its server is running already", 409)
        if agent.serve is None:
            raise FileProblem("agent.yaml says nothing about a server. Give a command first")
        if agent.serve.folder:
            folder = agent.directory / agent.serve.folder
            if not (folder / "index.html").is_file():
                raise FileProblem(f"There is no {agent.serve.folder}/index.html", 404)
            one = self.running[agent.id] = Running(None)
            one.folder, one.pages, one.state = (agent.directory, agent.serve.folder), True, "running"
            return
        if waiting.held(self.state_dir, agent.id):
            raise FileProblem(waiting.WORDS)
        if missing := agent.unfilled():
            raise FileProblem(f"Needs values: {', '.join(missing)}")
        if agent.fenced and (problem := fence.unavailable()):
            raise FileProblem(f"{agent.name} cannot start: {problem}")
        one = self.running[agent.id] = Running(free_port())
        one.task = asyncio.create_task(self._run(agent, one))

    def port_of(self, agent_id: str) -> int | None:
        one = self.running.get(agent_id)
        return one.port if one is not None and one.state == "running" else None

    def folder_of(self, agent_id: str) -> tuple[Path, str] | None:
        one = self.running.get(agent_id)
        return one.folder if one is not None else None

    async def stop(self, agent_id: str) -> None:
        one = self.running.pop(agent_id, None)
        if one is not None and one.task is not None:
            one.task.cancel()
            await asyncio.gather(one.task, return_exceptions=True)

    async def close(self) -> None:
        await asyncio.gather(*(self.stop(agent_id) for agent_id in list(self.running)))

    async def _run(self, agent: Agent, one: Running) -> None:
        around = process = group = way = access = None
        try:
            if not (agent.requires and await self.services.ready(agent, one.lines.append)):
                await set_up(agent, self.state_dir, one.lines.append)
            env = await surroundings(agent, self.state_dir, one.lines.append)
            if agent.connection:  # the same as its agent: a token for its model, and its limits
                access = await through.open(agent.connection, agent.budget)
                access.asked = deque(maxlen=1)  # there are no runs to count for
                env = connected(access, env)
            env[agent.serve.port_variable] = str(one.port)
            command = [word.replace("{port}", str(one.port)) for word in agent.serve.command]
            if (found := shutil.which(command[0], path=env.get("PATH"))) is None:
                raise AgentError(f"There is no program {command[0]}")
            command[0] = found
            if agent.fenced:
                around = fence.Fence(agent.walls, agent.kind.needs(agent), inbound=one.port, ports=[access.port] if access else [], note=one.lines.append)
                await around.open()
                command, env = around.command(command, agent.directory), around.environment(env)
                way = await asyncio.start_server(self._inwards(around), "127.0.0.1", one.port)
            process, group = await system.start(*system.tied(command), merged=True, env=env, cwd=agent.directory,
                                                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
            secrets = [value for name in agent.env if may_be_secret(name) and name not in agent.values and len(value := agent.value_of(agent.key_for(name)) or "") >= 6]
            secrets += [value for value in (access.key, access.token) if value] if access else []
            reading = asyncio.create_task(self._read(process.stdout, one, secrets))
            watching = asyncio.create_task(self._watch(one, group, around))
            try:
                code = await process.wait()
                await asyncio.wait([reading], timeout=1)
                one.problem = one.problem or f"It ended with code {code}"
            finally:
                reading.cancel()
                watching.cancel()
        except (AgentError, FileProblem, OSError) as error:
            log.error("The server of agent %s could not start: %s", agent.id, error)
            one.problem = str(error)
        finally:
            if way is not None:
                way.close()
            if group is not None:
                group.kill()
                await group.gone()
            if process is not None:
                process.stdin.close()
                await process.wait()
            if around is not None:
                around.close()
            if access is not None:
                through.shut(access)
            one.state = "ended"

    @staticmethod
    async def _read(source: asyncio.StreamReader, one: Running, secrets: list[str]) -> None:
        rest = b""
        while data := await source.read(65536):
            *lines, rest = (rest + data).split(b"\n")
            rest = rest[-LINE:]
            for line in lines:
                text = line.decode("utf-8", "replace").rstrip("\r")[:LINE]
                for value in secrets:
                    text = text.replace(value, "***")
                one.lines.append(text)
        if rest:
            one.lines.append(rest.decode("utf-8", "replace"))

    async def _watch(self, one: Running, group, around: fence.Fence | None) -> None:
        """Says when it answers, and ends it when it listens for other computers."""
        while True:
            await asyncio.sleep(0.3)
            if not await self._answers(one, around):
                continue
            if around is None and await asyncio.to_thread(system.listens_widely, one.port):
                one.problem = "It listened for other computers, so it was stopped. Give it 127.0.0.1 in its command"
                group.kill()
                return
            one.pages = await has_pages(one.port)
            if not one.pages:
                for path in GUIDES:
                    if await has_pages(one.port, path):
                        one.guide = path
                        break
            one.state = "running"
            return

    @staticmethod
    async def _answers(one: Running, around: fence.Fence | None) -> bool:
        writer = None
        try:
            if around is None:
                _, writer = await asyncio.open_connection("127.0.0.1", one.port)
                return True
            reader, writer = await asyncio.open_unix_connection(around.way_in)
            try:  # closed at once: nothing listens inside yet
                return await asyncio.wait_for(reader.read(1), 0.3) != b""
            except TimeoutError:
                return True
        except OSError:
            return False
        finally:
            if writer is not None:
                writer.close()

    @staticmethod
    def _inwards(around: fence.Fence):
        async def pass_on(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            other = None
            try:
                from_there, other = await asyncio.open_unix_connection(around.way_in)
                await fence.both(fence.pipe(reader, other), fence.pipe(from_there, writer))
            except (OSError, asyncio.CancelledError):
                pass
            finally:
                for end in (writer, other):
                    if end is not None:
                        end.close()

        return pass_on
