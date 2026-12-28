"""The web servers of agents. A person starts one on the page; it listens on this computer only and ends with agent-dock."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shutil
import socket
from collections import deque
from pathlib import Path

import httpx

from dock import fence, system
from dock.agents import Agent
from dock.files import FileProblem
from dock.process import AgentError, agent_env, environment_of, interpreter

log = logging.getLogger("dock")

LINES = 200  # of its log that are kept
LINE = 2000  # characters of one


def free_port() -> int:
    with socket.socket() as one:
        one.bind(("127.0.0.1", 0))
        return one.getsockname()[1]


async def has_pages(port: int) -> bool:
    """Whether its first address shows a page, or leads to one, such as a sign-in."""
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=10) as client:
            async with client.stream("GET", f"http://127.0.0.1:{port}/", headers={"Accept": "text/html"}) as answer:
                return 300 <= answer.status_code < 400 or (answer.is_success or answer.status_code == 401) and "html" in answer.headers.get("content-type", "")
    except httpx.HTTPError:
        return False


class Running:
    def __init__(self, port: int | None) -> None:
        self.folder: tuple[Path, str] | None = None  # the agent and the folder in it, of pages that are only files; then there is no process and no port
        self.port = port
        self.state = "starting"  # running, ended
        self.problem = ""
        self.pages = False  # whether it has pages to look at, or only an API
        self.lines: deque[str] = deque(maxlen=LINES)
        self.task: asyncio.Task | None = None


class WebServers:
    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.running: dict[str, Running] = {}

    def about(self, agent_id: str) -> dict:
        one = self.running.get(agent_id)
        if one is None:
            return {"state": "stopped", "port": None, "problem": "", "pages": False, "log": []}
        return {"state": one.state, "port": one.port, "problem": one.problem, "pages": one.pages, "log": list(one.lines)}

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
        if missing := [name for name in agent.env if not agent.value_of(agent.key_for(name))]:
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
        around = process = group = way = None
        try:
            env = agent_env(agent, self.state_dir)
            if agent.kind.code and (agent.directory / "pyproject.toml").is_file():
                one.lines.append("Installing packages")
                python = Path(await interpreter(agent))
                env["VIRTUAL_ENV"] = str(environment_of(agent))
                env["PATH"] = os.pathsep.join(filter(None, (str(python.parent), env.get("PATH"))))
            env[agent.serve.port_variable] = str(one.port)
            env["PYTHONUNBUFFERED"] = "1"
            command = [word.replace("{port}", str(one.port)) for word in agent.serve.command]
            if (found := shutil.which(command[0], path=env.get("PATH"))) is None:
                raise AgentError(f"There is no program {command[0]}")
            command[0] = found
            if agent.fenced:
                around = fence.Fence(agent.walls, agent.kind.needs(agent), inbound=one.port, note=one.lines.append)
                await around.open()
                command, env = around.command(command, agent.directory), around.environment(env)
                way = await asyncio.start_server(self._inwards(around), "127.0.0.1", one.port)
            process, group = await system.start(*system.tied(command), merged=True, env=env, cwd=agent.directory,
                                                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
            secrets = [value for name in agent.env if len(value := agent.value_of(agent.key_for(name)) or "") >= 6]
            reading = asyncio.create_task(self._read(process.stdout, one, secrets))
            watching = asyncio.create_task(self._watch(one, group, around))
            try:
                code = await process.wait()
                await asyncio.wait([reading], timeout=1)
                one.problem = one.problem or f"It ended with code {code}"
            finally:
                reading.cancel()
                watching.cancel()
        except (AgentError, OSError) as error:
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
