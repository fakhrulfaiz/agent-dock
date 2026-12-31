"""MCP servers of agents: `mcp` in agent.yaml, and the service's connections to them. See docs/design/tools.md.

The service connects, not the agent. So an agent of every kind and language gets the same tools, a token never
reaches its process, and a person can be asked before a tool is used.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import hashlib
import json
import logging
import os
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import anyio
import httpx2
from mcp import Client, MCPError, StdioServerParameters
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.message import SessionMessage
from mcp.types import CONNECTION_CLOSED, jsonrpc_message_adapter

from dock import fence, keys
from dock.config import allowed_variable, base_env, words
from dock.sandbox import Remote, SandboxProblem

log = logging.getLogger("dock")

NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,30}")
HERE = {"localhost", "127.0.0.1", "::1"}
CONNECT_TIMEOUT = 30  # a command may have to download itself first
CALL_TIMEOUT = 300
MAX_TEXT = 200_000  # characters of a result that the agent gets
MAX_SERVERS = 20
MAX_PICTURES = 8  # in one result
MAX_PICTURE = 5_000_000  # characters in base64; providers refuse larger ones
PICTURES = ((b"\x89PNG", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF8", "image/gif"), (b"RIFF", "image/webp"))  # the first bytes
# How a command finds the screen of this computer, for those that open or use windows.
SCREEN = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP", "DBUS_SESSION_BUS_ADDRESS")
QUIET = {"CUA_DRIVER_RS_TELEMETRY_ENABLED": "false"}  # Cua Driver reports its use unless told not to
FIELDS = {"url", "token", "command", "env", "tools", "ask"}


class ServerProblem(Exception):
    """One sentence for a person."""


@dataclass(frozen=True)
class Server:
    """One entry of `mcp` in agent.yaml."""

    name: str
    url: str = ""
    token: str = ""  # the name of a variable
    command: tuple[str, ...] = ()
    env: tuple[str, ...] = ()  # names of variables for the command
    tools: tuple[str, ...] = ()  # those the agent may use
    ask: tuple[str, ...] = ()  # those a person is asked about each time
    there: str = ""  # the sandbox its command runs in; only for OWN_SCREEN
    fenced: fence.Walls | None = None  # its command runs behind the fence of the agent; never from agent.yaml
    env_values: tuple[tuple[str, str], ...] = ()  # literal env pairs (e.g. from host mcpServers)
    headers: tuple[tuple[str, str], ...] = ()  # literal HTTP headers (e.g. from host mcpServers)
    transport: str = ""  # "" / "http" (streamable HTTP) or "sse"
    all_tools: bool = False  # expose every tool advertised by the server (host-provided mcpServers)

    @property
    def variables(self) -> tuple[str, ...]:
        return (self.token, *self.env) if self.token else self.env

    def missing(self) -> str | None:
        return next((v for v in self.variables if not keys.value(v)), None)

    def same_place(self) -> tuple:
        return self.name, self.url, self.token, self.command, self.env, self.there, self.fenced, self.env_values, self.headers, self.transport


# The screen of a sandbox (`runs_in: desktop`). The program is part of its image. It touches nothing outside, so nobody is asked.
OWN_SCREEN = Server("screen", command=("node", "/usr/local/lib/agentry/desktop-mcp.mjs"),
                    tools=("screenshot", "click", "move", "drag", "scroll", "type", "key", "open_app"))


@dataclass(frozen=True)
class Tool:
    """A tool as an agent gets it."""

    name: str  # with the name of its server, so it is unlike the agent's own tools
    server: Server
    original: str
    description: str
    schema: dict
    asks: bool

    def for_agent(self) -> dict:
        return {"name": self.name, "server": self.server.name, "tool": self.original, "description": self.description, "schema": self.schema}


def read(value) -> list[Server]:
    """`mcp` of agent.yaml. Raises ValueError with one sentence."""
    if value is None:
        return []
    if not isinstance(value, dict) or len(value) > MAX_SERVERS:
        raise ValueError(f"mcp in agent.yaml must be a list of at most {MAX_SERVERS} servers by name")
    return [one(name, about) for name, about in value.items()]


def check_address(what: str, url: str, token: str) -> None:
    """`token` is the name of a variable. Raises ValueError with one sentence."""
    try:
        place = urlsplit(url)
        host = place.hostname
    except ValueError:
        host = None
    if not host or place.scheme not in ("http", "https"):
        raise ValueError(f"The url of {what} must start with http:// or https://")
    if place.username or place.password:
        raise ValueError(f"The url of {what} must not hold a password. Name its variable in token")
    if token and place.scheme == "http" and host not in HERE:
        raise ValueError(f"A token for {what} is only sent to an https:// address")
    if token and not allowed_variable(token):
        raise ValueError(f"{what[0].upper()}{what[1:]} needs the name of a variable in token, such as WRITER_TOKEN, not the token itself")


def one(name, about) -> Server:
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("The name of an MCP server has only small letters, numbers, - and _")
    if not isinstance(about, dict):
        raise ValueError(f"mcp server {name} needs a url or a command")
    if unknown := set(map(str, about)) - FIELDS:
        raise ValueError(f"mcp server {name} has the unknown setting '{sorted(unknown)[0][:50]}'")
    url, token, command = about.get("url") or "", about.get("token") or "", about.get("command") or []
    if not isinstance(url, str) or not isinstance(token, str):
        raise ValueError(f"url and token of mcp server {name} must be text")
    command = words(command) if isinstance(command, str) else command
    lists = {"command": command, **{key: about.get(key) or [] for key in ("env", "tools", "ask")}}
    for key, listed in lists.items():
        if not isinstance(listed, list) or not all(isinstance(v, str) and v for v in listed):
            raise ValueError(f"{key} of mcp server {name} must be a list of names")
    if bool(url) == bool(command):
        raise ValueError(f"mcp server {name} needs a url or a command, and not both")
    if url:
        check_address(f"mcp server {name}", url, token)
        if lists["env"]:
            raise ValueError(f"env of mcp server {name} is only for a command. Use token")
    elif token:
        raise ValueError(f"token of mcp server {name} is only for a url. List the variable in env")
    for variable in (token, *lists["env"]) if token else lists["env"]:
        if not allowed_variable(variable):
            raise ValueError(f"mcp server {name} needs the name of a variable, such as GITHUB_TOKEN, not the token itself")
    if both := set(lists["tools"]) & set(lists["ask"]):
        raise ValueError(f"mcp server {name} has {sorted(both)[0][:100]} both in tools and in ask")
    return Server(name, url, token, **{key: tuple(listed) for key, listed in lists.items()})


def name_for(server: str, tool: str) -> str:
    """A name every model takes: letters, numbers, - and _, at most 64."""
    name = re.sub(r"[^A-Za-z0-9_-]", "_", f"{server}_{tool}")
    return name if len(name) <= 64 else f"{name[:57]}_{hashlib.sha256(name.encode()).hexdigest()[:6]}"


def innermost(error: BaseException) -> BaseException:
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    return error


def picture_of(data: str | None) -> dict | str:
    """A picture for a model, or a note about why there is none."""
    if not data or len(data) > MAX_PICTURE:
        return "[A picture that is too large was left out]" if data else "[An empty picture was left out]"
    try:
        start = base64.b64decode(data[:16], validate=True)
    except binascii.Error:
        start = b""
    kind = next((kind for first, kind in PICTURES if start.startswith(first)), None)
    return {"id": secrets.token_hex(6), "type": kind, "data": data} if kind else "[A picture of a kind that models cannot read was left out]"


def answer_of(result) -> tuple[str, list[dict]]:
    """What a tool answered: text for a model, with `[picture <id>]` where a picture was, and the pictures."""
    parts, pictures = [], []
    for part in result.content or []:
        if part.type == "text":
            parts.append(part.text)
        elif part.type == "resource" and getattr(part.resource, "text", None) is not None:
            parts.append(part.resource.text)
        elif part.type == "image" or (part.type == "resource" and str(part.resource.mime_type).startswith("image/")):
            picture = picture_of(part.data if part.type == "image" else part.resource.blob) if len(pictures) < MAX_PICTURES else "[One more picture was left out]"
            if isinstance(picture, dict):
                pictures.append(picture)
                picture = f"[picture {picture['id']}]"
            parts.append(picture)
        elif part.type == "resource_link":
            parts.append(str(part.uri))
        else:
            parts.append(f"[{part.type}, which cannot be shown as text]")
    text = "\n\n".join(parts)
    if not text and result.structured_content is not None:
        text = json.dumps(result.structured_content, ensure_ascii=False)
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT] + "\n\n[The rest was left out, as it is too long]"
    return text, [p for p in pictures if f"[picture {p['id']}]" in text]


@contextlib.asynccontextmanager
async def in_sandbox(sandbox: str, command: tuple[str, ...], ended: Callable[[], None]):
    """A server that is a program in a sandbox, as the library wants to talk with it."""
    remote = await Remote(sandbox).start(list(command), {})
    heard_in, heard = anyio.create_memory_object_stream[SessionMessage | Exception](0)
    told, told_out = anyio.create_memory_object_stream[SessionMessage](0)

    async def read() -> None:
        async with heard_in:
            while line := await remote.stdout.readline():
                try:
                    message = SessionMessage(jsonrpc_message_adapter.validate_json(line, by_name=False))
                except ValueError as error:
                    message = error
                await heard_in.send(message)
        ended()

    async def write() -> None:
        async for one_ in told_out:
            remote.stdin.write((one_.message.model_dump_json(by_alias=True, exclude_unset=True) + "\n").encode())

    try:
        async with anyio.create_task_group() as tasks, heard, told, told_out:
            tasks.start_soon(read)
            tasks.start_soon(write)
            yield heard, told
            tasks.cancel_scope.cancel()
    finally:
        remote.kill()


class Connection:
    """An open connection to one server, for one agent. It lives in a task of its own, as the library needs."""

    def __init__(self, server: Server, folder: Path) -> None:
        self.server, self.folder = server, folder
        self.client: Client | None = None
        self.refused = False
        self.users, self.last_used = 0, time.monotonic()
        self.listed: list | None = None
        self._end = asyncio.Event()
        self._ready: asyncio.Future = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(self._live())

    @property
    def alive(self) -> bool:
        return not self._task.done() and not self._end.is_set()

    @contextlib.asynccontextmanager
    async def _place(self):
        if self.server.there:
            yield in_sandbox(self.server.there, self.server.command, self._end.set)
            return
        if self.server.command:
            command, *rest = self.server.command
            env = base_env() | {name: os.environ[name] for name in SCREEN if name in os.environ} | QUIET | {name: found for name in self.server.env if (found := keys.value(name))} | dict(self.server.env_values)
            if self.server.fenced is None:
                yield StdioServerParameters(command=command, args=rest, env=env, cwd=self.folder)
                return
            # A program in the agent's folder could be changed by the agent, so it gets the same fence.
            npm = command in ("npx", "uvx", "npm", "pipx")  # these fetch the server when they start
            around = fence.Fence(self.server.fenced, fence.Needs(tools=["node"]), installs=npm)
            try:
                await around.open()
                inside = around.command([command, *rest], self.folder)
                yield StdioServerParameters(command=inside[0], args=inside[1:], env=around.environment(env), cwd=self.folder)
            except OSError as error:
                raise ServerProblem(f"{self.server.name} could not be started: {error}") from error
            finally:
                around.close()
            return

        async def look(response) -> None:
            self.refused = self.refused or response.status_code in (401, 403)

        headers = ({"Authorization": f"Bearer {keys.value(self.server.token)}"} if self.server.token else {}) | dict(self.server.headers)
        if self.server.transport == "sse":
            yield sse_client(self.server.url, headers=headers, sse_read_timeout=CALL_TIMEOUT)
            return
        async with httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30, read=CALL_TIMEOUT), event_hooks={"response": [look]}) as http:
            yield streamable_http_client(self.server.url, http_client=http)

    async def _live(self) -> None:
        try:
            async with self._place() as place, Client(place, read_timeout_seconds=CALL_TIMEOUT) as client:
                self.client = client
                self._ready.set_result(None)
                await self._end.wait()
        except asyncio.CancelledError:
            if not self._ready.done():
                self._ready.set_exception(ServerProblem(f"{self.server.name} was closed"))
        except Exception as error:
            problem = self.explained(error)
            log.warning("MCP server %s: %s", self.server.name, problem)
            if not self._ready.done():
                self._ready.set_exception(problem)
        finally:
            self.client = None
            if self._ready.done():
                self._ready.exception()  # looked at, in case nobody waits for it

    def explained(self, error: BaseException) -> ServerProblem:
        """One sentence, without the values of its variables."""
        error, name = innermost(error), self.server.name
        if isinstance(error, ServerProblem):
            return error
        if isinstance(error, SandboxProblem):
            return ServerProblem(str(error))
        if self.refused:
            return ServerProblem(f"{name} refused the token in {self.server.token}" if self.server.token else f"{name} needs a token")
        if isinstance(error, FileNotFoundError):
            return ServerProblem(f"{name} could not be started: {self.server.command[0]} is not installed here")
        if isinstance(error, TimeoutError):
            return ServerProblem(f"{name} did not answer in time")
        if isinstance(error, httpx2.TransportError):
            return ServerProblem(f"{name} could not be reached")
        text = (str(error).strip().splitlines() or [type(error).__name__])[0][:300]
        secrets_to_hide = [
            *(keys.value(variable) or "" for variable in self.server.variables),
            *(value for _, value in self.server.env_values),
            *(value for _, value in self.server.headers),
        ]
        for value in secrets_to_hide:
            if len(value) >= 6:
                text = text.replace(value, "***")
        return ServerProblem(f"{name}: {text}")

    @contextlib.asynccontextmanager
    async def use(self):
        """The client, once it is there. When the connection ends meanwhile, waiting ends too."""
        self.users += 1
        try:
            try:
                await asyncio.wait_for(asyncio.shield(self._ready), CONNECT_TIMEOUT)
            except TimeoutError as error:
                self._task.cancel()
                raise self.explained(error) from None
            if self.client is None:
                raise ServerProblem(f"{self.server.name} ended the connection")
            try:
                yield self.client
            except Exception as error:
                if isinstance(error, MCPError) and error.code == CONNECTION_CLOSED:
                    self._end.set()  # the program is gone; the next use starts it again
                raise self.explained(error) from error
        finally:
            self.users -= 1
            self.last_used = time.monotonic()

    async def tools(self, fresh: bool = False) -> list:
        if self.listed is None or fresh:
            async with self.use() as client:
                found, cursor = [], None
                while True:
                    page = await asyncio.wait_for(client.list_tools(cursor=cursor), CONNECT_TIMEOUT)
                    found += page.tools
                    cursor = page.next_cursor
                    if not cursor or len(found) > 1000:
                        break
            self.listed = found
        return self.listed

    async def close(self) -> None:
        self._end.set()
        done, _ = await asyncio.wait([self._task], timeout=5)
        if not done:
            self._task.cancel()
            await asyncio.wait([self._task], timeout=5)


class Servers:
    """The connections of all agents. One is opened when it is needed, and closed when nobody used it for a while."""

    def __init__(self, idle_seconds: float, load: Callable = lambda agent_id: None) -> None:
        self.idle_seconds, self.load = idle_seconds, load
        self.team = None  # asks other agents, see dock.team; only inside the service
        self.open: dict[tuple, Connection] = {}

    def connection(self, folder: Path, server: Server) -> Connection:
        if variable := server.missing():
            raise ServerProblem(f"{server.name} needs {variable}")
        # With another key it is another connection; the one before ends when nobody uses it.
        key = (str(folder), *server.same_place(), *(keys.value(v) for v in server.variables))
        found = self.open.get(key)
        if found is None or not found.alive:
            found = self.open[key] = Connection(server, folder)
        return found

    async def tools_for(self, folder: Path, servers: list[Server]) -> tuple[dict[str, Tool], list[str]]:
        """What an agent may use, by the name it has there, and what is in agent.yaml but no longer at the server."""
        wanted = [s for s in servers if s.tools or s.ask or s.all_tools]
        lists = await asyncio.gather(*(self._list(folder, s) for s in wanted), return_exceptions=True)
        found, gone = {}, []
        for server, listed in zip(wanted, lists):
            if isinstance(listed, BaseException):
                if server.all_tools:
                    log.warning("Ignoring unreachable host MCP server %s: %s", server.name, listed)
                    gone.append(str(listed))
                    continue
                raise listed
            if server.all_tools:
                for about in listed:
                    name = name_for(server.name, about.name)
                    found[name] = Tool(name, server, about.name, about.description or about.title or about.name, about.input_schema, False)
                continue
            there = {t.name: t for t in listed}
            for original in (*server.tools, *server.ask):
                if original not in there:
                    gone.append(f"{server.name} has no tool {original} any more")
                    continue
                about, name = there[original], name_for(server.name, original)
                found[name] = Tool(name, server, original, about.description or about.title or original, about.input_schema, original in server.ask)
        return found, gone

    async def _list(self, folder: Path, server: Server) -> list:
        return await self.connection(folder, server).tools()

    async def look(self, folder: Path, server: Server) -> dict:
        """What a server offers, for a person who chooses."""
        listed = await self.connection(folder, server).tools(fresh=True)
        return {"tools": [
            {"name": t.name, "description": (t.description or t.title or "").strip(), "reads": bool(t.annotations and t.annotations.read_only_hint)} for t in listed
        ]}

    async def call(self, folder: Path, tool: Tool, arguments: dict) -> tuple[bool, str, list[dict]]:
        """Uses a tool once. It is never tried again by itself, as it may have done its work."""
        try:
            async with self.connection(folder, tool.server).use() as client:
                result = await client.call_tool(tool.original, arguments)
            return not result.is_error, *answer_of(result)
        except ServerProblem as problem:
            return False, str(problem), []

    async def sweep(self) -> None:
        now = time.monotonic()
        for key, one_ in list(self.open.items()):
            if not one_.alive or (one_.users == 0 and now - one_.last_used >= self.idle_seconds):
                self.open.pop(key, None)
                await one_.close()

    async def reap_forever(self) -> None:
        while True:
            await asyncio.sleep(min(30.0, max(self.idle_seconds / 4, 0.1)))
            await self.sweep()

    async def leave(self, folder: Path) -> None:
        """Ends the connections of one agent, whose folder is about to go."""
        for key in [k for k in self.open if k[0] == str(folder)]:
            await self.open.pop(key).close()

    async def close(self) -> None:
        await asyncio.gather(*(one_.close() for one_ in self.open.values()))
        self.open.clear()
