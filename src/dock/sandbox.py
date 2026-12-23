"""Runs agents inside a sandbox of Agentry Sandbox, on this computer or another one. See docs/design/sandbox.md.

A process there looks like one here: `Remote` has what dock.process uses of a process and of its group.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import io
import json
import logging
import os
import posixpath
import re
import struct
import tarfile
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import httpx

from dock import attachments, keys, system
from dock.config import state_dir
from dock.files import made_by_tool
from dock.system.heard import to_log

log = logging.getLogger("dock")

KEY = "AGENTRY_SANDBOX_KEY"
# What `runs_in` in agent.yaml may be: the words for people, and the image when it is not the usual one.
PLACES: dict[str, tuple[str, str | None]] = {
    "sandbox": ("A sandbox", None),
    "desktop": ("A sandbox with a screen", "ghcr.io/fakhrulfaiz/agentry-sandbox-desktop:1"),
}
WORKER = Path(__file__).parent / "worker"
MAKE_TIMEOUT = 1800  # the first one downloads an image
LIMIT = 64 * 1024 * 1024  # one line of an agent
PIECE = 256 * 1024
MAX_FILES = 200 * 1024 * 1024
SITE = re.compile(r"(?:\*\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*(?::\d{1,5})?", re.IGNORECASE)
MOST_SITES = 200  # that the service takes
SKIPPED = {"__pycache__", "node_modules", "target"}


class SandboxProblem(Exception):
    """One sentence for a person."""

    def __init__(self, text: str, said: str = "") -> None:
        super().__init__(text)
        self.said = said


def read_network(value) -> list[str] | None:
    """`network` of agent.yaml: none, or the addresses that may be reached. Raises ValueError with one sentence."""
    if value is None:
        return None
    if value is False or value == "none":  # YAML reads `off` and `no` as false
        return []
    if not isinstance(value, list) or not value or len(value) > MOST_SITES or not all(isinstance(one, str) for one in value):
        raise ValueError(f"network in agent.yaml must be none, or a list of at most {MOST_SITES} addresses such as api.deepseek.com")
    if wrong := next((one for one in value if not SITE.fullmatch(one)), None):
        raise ValueError(f"{wrong[:80]} is no address for network. Write only the name, such as github.com, *.github.com or example.com:8443")
    return list(dict.fromkeys(one.lower() for one in value))


def address() -> str:
    return os.environ.get("DOCK_SANDBOX_URL", "http://127.0.0.1:3090").rstrip("/")


class Service:
    """The sandbox service. One for the program, as its keys are."""

    def __init__(self) -> None:
        self.client: httpx.AsyncClient | None = None
        self.seen: set[str] = set()  # folders in sandboxes this program has prepared
        self.reach: dict[str, dict] = {}  # what each sandbox was last told about its network
        self.installed: dict[str, str] = {}  # what was last installed in a folder of a sandbox

    def request(self, method: str, path: str, *, headers: dict | None = None, **more) -> httpx.Request:
        if (key := keys.value(KEY)) is None:
            raise SandboxProblem(f"Set {KEY} under Keys. It is the key of the sandbox service at {address()}")
        if self.client is None:
            logging.getLogger("httpx").setLevel(logging.WARNING)
            self.client = httpx.AsyncClient(limits=httpx.Limits(max_connections=None))
        owner = {"X-Agentry-Owner": name} if (name := os.environ.get("DOCK_SANDBOX_OWNER")) else {}
        try:
            return self.client.build_request(method, f"{address()}/v1/sandboxes{path}", headers={"Authorization": f"Bearer {key}", **owner, **(headers or {})}, **more)
        except (httpx.InvalidURL, ValueError) as error:  # ValueError: a key that cannot be sent
            raise SandboxProblem("DOCK_SANDBOX_URL or the key of the sandbox service is not right") from error

    async def send(self, request: httpx.Request, stream: bool = False) -> httpx.Response:
        try:
            answer = await self.client.send(request, stream=stream)
        except httpx.HTTPError as error:
            log.warning("The sandbox service at %s: %s", address(), type(error).__name__)
            raise SandboxProblem(f"The sandbox service at {address()} does not answer") from error
        if answer.status_code == 401:
            await answer.aclose()
            raise SandboxProblem(f"The sandbox service does not accept {KEY}")
        return answer

    async def ask(self, method: str, path: str, body: dict | None = None, timeout: float = 60) -> dict | None:
        """None: there is no such sandbox."""
        answer = await self.send(self.request(method, path, json=body, timeout=httpx.Timeout(timeout, connect=10)))
        if answer.status_code == 404 and path:
            return None
        if answer.status_code >= 300:
            raise SandboxProblem(f"The sandbox service said: {why(answer)}")
        try:
            return answer.json()
        except ValueError as error:
            raise SandboxProblem(f"{address()} is not a sandbox service") from error

    async def close(self) -> None:
        if self.client is not None:
            await self.client.aclose()
            self.client = None


def why(answer: httpx.Response) -> str:
    try:
        about = answer.json()
        text = about["error"]["message"] if isinstance(about.get("error"), dict) else about["message"]
        return str(text)[:300]
    except (ValueError, KeyError, TypeError, AttributeError):
        return f"error {answer.status_code}"


service = Service()


async def messages(answer: httpx.Response) -> AsyncIterator[tuple[int, dict]]:
    """The messages of a Connect stream: a byte of flags, the length, then JSON."""
    rest = bytearray()
    async for data in answer.aiter_bytes():
        rest += data
        while len(rest) >= 5:
            flags, size = struct.unpack(">BI", rest[:5])
            if len(rest) < 5 + size:
                break
            yield flags, json.loads(bytes(rest[5:5 + size]) or b"{}")
            del rest[:5 + size]


class Input:
    def __init__(self, remote: Remote) -> None:
        self._remote = remote

    def write(self, data: bytes) -> None:
        self._remote.typed += data
        self._remote.wake.set()

    def close(self) -> None:
        self._remote.no_more = True
        self._remote.wake.set()


class Remote:
    """A program in a sandbox, with the parts of asyncio's Process and of system.Group that dock.process uses."""

    def __init__(self, sandbox: str) -> None:
        self.sandbox = sandbox
        self.pid: int | None = None
        self.returncode: int | None = None
        self.stdin, self.stdout, self.errors = Input(self), asyncio.StreamReader(LIMIT), asyncio.StreamReader()
        self.typed, self.no_more, self.wake = bytearray(), False, asyncio.Event()
        self._ended = asyncio.Event()
        self._tasks: list[asyncio.Task] = []
        self._killing: asyncio.Task | None = None

    async def start(self, command: list[str], env: dict[str, str], heard: Callable[[str], None] | None = None) -> Remote:
        body = json.dumps({"process": {"cmd": command[0], "args": command[1:], "envs": env}, "stdin": True}).encode()
        answer = await service.send(self._call("Start", struct.pack(">BI", 0, len(body)) + body, httpx.Timeout(60, read=None)), stream=True)
        if answer.status_code >= 300:
            await answer.aread()
            raise SandboxProblem(f"The sandbox could not start a program: {why(answer)}")
        started = asyncio.get_running_loop().create_future()
        self._tasks = [asyncio.create_task(self._read(answer, started)), asyncio.create_task(self._write()), asyncio.create_task(to_log(self.errors, heard))]
        try:
            async with asyncio.timeout(60):
                await asyncio.shield(started)
        except TimeoutError:
            self._tasks[0].cancel()
            raise SandboxProblem("The sandbox did not start a program in time") from None
        except asyncio.CancelledError:  # nobody would end it any more
            started.add_done_callback(lambda done: done.exception() or self.kill())
            raise
        return self

    def _call(self, method: str, content: bytes | dict, timeout) -> httpx.Request:
        streams = isinstance(content, bytes)
        return service.request(
            "POST", f"/{self.sandbox}/envd/process.Process/{method}", timeout=timeout, content=content if streams else json.dumps(content).encode(),
            headers={"Content-Type": "application/connect+json" if streams else "application/json", "Connect-Protocol-Version": "1", "X-Envd-User": "agent"},
        )

    async def _tell(self, method: str, **about) -> None:
        answer = await service.send(self._call(method, {"process": {"pid": self.pid}, **about}, 30))
        if answer.status_code >= 300:
            raise SandboxProblem(why(answer))

    async def _read(self, answer: httpx.Response, started: asyncio.Future) -> None:
        code, problem = -1, "The sandbox ended the connection"
        try:
            async for flags, message in messages(answer):
                if flags & 2:  # the last one, with a reason when something went wrong
                    problem = (message.get("error") or {}).get("message") or problem
                    break
                event = message.get("event") or {}
                if "start" in event:
                    self.pid = event["start"]["pid"]
                    if not started.done():
                        started.set_result(None)
                    self.wake.set()
                elif "data" in event:
                    for name, stream in (("stdout", self.stdout), ("stderr", self.errors)):
                        if text := event["data"].get(name):
                            stream.feed_data(base64.b64decode(text))
                elif "end" in event:
                    code = event["end"].get("exitCode", 0)
        except (httpx.HTTPError, ValueError, KeyError) as error:
            log.warning("Lost contact with a sandbox: %s", type(error).__name__)
        finally:
            self.returncode = code
            self.stdout.feed_eof()
            self.errors.feed_eof()
            if not started.done():
                started.set_exception(SandboxProblem(f"The sandbox could not start a program: {problem}"))
            self._tasks[1].cancel()
            self._ended.set()
            with contextlib.suppress(httpx.HTTPError):
                await answer.aclose()

    async def _write(self) -> None:
        """One request after the other, so that everything arrives in its order."""
        try:
            while True:
                await self.wake.wait()
                if self.pid is None:
                    self.wake.clear()
                    continue
                while self.typed:
                    piece = bytes(self.typed[:PIECE])
                    del self.typed[:PIECE]
                    await self._tell("SendInput", input={"stdin": base64.b64encode(piece).decode()})
                if self.no_more:
                    return await self._tell("CloseStdin")
                self.wake.clear()
        except SandboxProblem as problem:
            if self.returncode is None:
                log.warning("A program in a sandbox cannot be reached: %s", problem)
                self.kill()

    async def wait(self) -> int:
        await self._ended.wait()
        return self.returncode

    def kill(self) -> None:
        """Our helper there ends the whole group. See worker/_dock_there.py."""
        if self.returncode is None and self._killing is None:
            self._killing = asyncio.create_task(self._kill())

    async def _kill(self) -> None:
        with contextlib.suppress(SandboxProblem):
            await self._tell("SendSignal", signal="SIGNAL_SIGTERM")
        try:
            async with asyncio.timeout(3):
                await self._ended.wait()
        except TimeoutError:
            log.warning("A program in a sandbox did not end")
            self._tasks[0].cancel()

    async def gone(self) -> None:
        if len(self._tasks) == 3:
            await asyncio.wait([self._tasks[2]], timeout=1)


# ---------- an agent there ----------


def files_of(directory: Path) -> list[Path]:
    """What belongs to the agent: not what a tool made or installed, no links that lead out, and no files with keys."""
    found = []
    for root, folders, names in os.walk(directory):
        folders[:] = [f for f in folders if f not in SKIPPED and f[0] != "." and not made_by_tool(os.path.join(root, f)) and not Path(root, f).is_symlink() and not left_out(os.path.join(root, f))]
        for name in names:
            path = Path(root, name)
            if not name.startswith((".env", ".dock-")) and not path.is_symlink() and path.is_file():
                found.append(path)
    return sorted(found)


def left_out(folder: str) -> bool:
    try:
        return system.left_out(folder)
    except OSError:
        return True


def packed(agent) -> tuple[bytes, str]:
    """The agent's files and our worker, and what tells one state of them from another."""
    code = [p for p in files_of(agent.directory)] if agent.kind.code else [agent.directory / "agent.yaml"]
    mine = [(p, f"agent/{p.relative_to(agent.directory).as_posix()}") for p in code]
    if sum(p.stat().st_size for p, _ in mine) > MAX_FILES:
        raise SandboxProblem(f"The folder of {agent.name} is too large for a sandbox: more than {MAX_FILES // 1024 // 1024} MB")
    listed = json.dumps([name.removeprefix("agent/") for _, name in mine]).encode()
    made, digest = io.BytesIO(), hashlib.sha256()
    with tarfile.open(fileobj=made, mode="w:gz", compresslevel=1) as archive:
        for name, data, mode in [
            *((name, path.read_bytes(), 0o755 if os.access(path, os.X_OK) else 0o644) for path, name in [*mine, *((p, f"worker/{p.name}") for p in sorted(WORKER.glob("*.py")))]),
            ("files.json", listed, 0o644),
        ]:
            about = tarfile.TarInfo(name)
            about.size, about.mode = len(data), mode
            archive.addfile(about, io.BytesIO(data))
            digest.update(json.dumps([name, mode, len(data)]).encode() + data)
    return made.getvalue(), digest.hexdigest()


@dataclass
class There:
    """An agent's place in its sandbox, ready to start."""

    sandbox: str
    root: PurePosixPath
    python: str | None = None

    @property
    def folder(self) -> str:
        return str(self.root / "agent")

    @property
    def helper(self) -> list[str]:
        return ["python3", str(self.root / "worker/_dock_there.py")]

    async def start(self, command: list[str], env: dict[str, str], heard: Callable[[str], None] | None = None) -> Remote:
        return await Remote(self.sandbox).start([*self.helper, "run", self.folder, *command], env, heard)

    async def finish(self, command: list[str], timeout: float) -> tuple[int, str]:
        """Runs a program to its end: its code and what it answered."""
        remote = await Remote(self.sandbox).start(command, {})
        try:
            async with asyncio.timeout(timeout):
                said = await remote.stdout.read()
                return await remote.wait(), said.decode("utf-8", "replace")
        except TimeoutError:
            raise SandboxProblem(f"Preparing the sandbox took longer than {int(timeout) // 60} minutes") from None
        finally:
            remote.kill()


    async def put(self, name: str, data: bytes) -> str:
        """Writes a file beside the agent's folder; returns its path there."""
        path = str(self.root / name)
        request = service.request("POST", f"/{self.sandbox}/envd/files", params={"path": path}, files={"file": (PurePosixPath(name).name, data)}, headers={"X-Envd-User": "agent"}, timeout=300)
        answer = await service.send(request)
        if answer.status_code >= 300:
            raise SandboxProblem(f"The files could not be sent to the sandbox: {why(answer)}")
        return path

    async def get(self, path: str, largest: int) -> bytes:
        """What is in a file of the agent there. Raises attachments.Refused."""
        code, said = await self.finish([*self.helper, "give", self.folder, path, str(largest)], 300)
        try:
            found = json.loads(said)
        except ValueError:
            raise attachments.Refused(f"{attachments.clean(path)} could not be read in the sandbox") from None
        if "problem" in found:
            raise attachments.Refused(f"{attachments.clean(path)} {found['problem']}")
        attachments.inside(found["path"], self.folder, found["roots"], posixpath)
        return base64.b64decode(found["data"])


preparing: dict[str, asyncio.Lock] = {}


async def prepare(agent, state: Path) -> There:
    """Makes or starts the agent's sandbox, and puts its files and packages there. One at a time for each agent."""
    async with preparing.setdefault(agent.id, asyncio.Lock()):
        about = await sandbox_of(agent)
        # A copy that somebody is changing (dock.helper) is tried beside the agent, not in its place.
        there = There(about["id"], PurePosixPath(about["workspace_path"]) / ("agent-dock" if state.resolve() == state_dir() else "agent-dock-copy"))
        try:
            data, version = await asyncio.to_thread(packed, agent)
        except OSError as error:
            raise SandboxProblem(f"The files of {agent.name} could not be read: {error.strerror or error}") from error
        place = f"{there.sandbox} {there.root}"
        first = place not in service.seen
        code, sent = (1, "") if first else await there.finish(["cat", str(there.root / "sent")], 60)
        if code != 0 or sent != version:
            await there.put("files.tgz", data)
            unpack = 'cd "$0" && tar xzf files.tgz && rm files.tgz && printf %s "$1" > sent'
            code, _ = await there.finish(["/bin/sh", "-c", unpack, str(there.root), version], 300)
            if code != 0:
                raise SandboxProblem(f"The files of {agent.name} could not be put into the sandbox; see the service log")
        kind = agent.kind
        order = {
            "name": agent.name, "first": first, "version": agent.fingerprint() + str(agent.build), "python": kind.command is None, "packages": list(kind.packages),
            "programs": kind.installs(agent), "build": kind.build(agent) if kind.build else [],
        }
        wanted = json.dumps([version, {**order, "first": False}])
        if service.installed.get(place) != wanted:
            await set_network(agent, there.sandbox, None)  # packages come from the internet
        try:
            code, said = await there.finish([*there.helper, "setup", json.dumps(order)], MAKE_TIMEOUT)
        finally:
            await set_network(agent, there.sandbox, agent.network)
        try:
            answer = json.loads(said.splitlines()[-1])
        except (ValueError, IndexError):
            raise SandboxProblem(f"The sandbox of {agent.name} could not be prepared; see the service log") from None
        if not answer["ok"]:
            raise SandboxProblem(answer["problem"], answer["said"].replace(there.folder, str(agent.directory)))
        service.seen.add(place)
        service.installed[place] = wanted
        there.python = answer["python"]
        return there


async def set_network(agent, sandbox: str, sites: list[str] | None) -> None:
    """Raises when the service does not do it, so that no agent starts with more than it may have."""
    wanted = {"network": "open"} if sites is None else {"network": "sites", "allowed_sites": sites} if sites else {"network": "off"}
    ours = state_dir() / f"{agent.id}.network"  # we closed it once. Without that, what a person set in the service itself stays
    if agent.network is None and not ours.exists():
        return
    ours.touch()
    if service.reach.get(sandbox) != wanted:
        service.reach.pop(sandbox, None)
        if await service.ask("PUT", f"/{sandbox}/network", wanted) is None:
            raise SandboxProblem("The sandbox is gone. Send the message again")
        service.reach[sandbox] = wanted


async def sandbox_of(agent) -> dict:
    """The running sandbox of an agent. Which one it is stays in the state folder."""
    note, name = state_dir() / f"{agent.id}.sandbox.json", f"{address()} {agent.runs_in}"
    try:
        known = json.loads(note.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    about = await service.ask("GET", f"/{known[name]}") if name in known else None
    if about is None:
        image = PLACES[agent.runs_in][1]
        log.info("Making a sandbox for agent %s", agent.id)
        template = {"network": "open", **({"image": image, "env": {"DISPLAY": ":99"}} if image else {})}
        about = await service.ask("POST", "", {"name": agent.name[:200], "template": template}, MAKE_TIMEOUT)
        note.write_text(json.dumps({**known, name: about["id"]}), encoding="utf-8")
    elif about["state"] == "stopped":
        about = await service.ask("POST", f"/{about['id']}/start", {}, MAKE_TIMEOUT)
    if about is None or about["state"] != "running":
        reason = (about or {}).get("error") or f"it is {(about or {}).get('state', 'gone')}"
        raise SandboxProblem(f"The sandbox of {agent.name} cannot be used: {reason}")
    return about


# ---------- model requests ----------


class Relay:
    """A port in the sandbox that leads to one here, so that keys stay here (dock.connections)."""

    def __init__(self, port: int) -> None:
        self.here, self.port = port, 0
        self.remote: Remote | None = None
        self._open: dict[int, tuple[asyncio.Queue, asyncio.Task]] = {}
        self._reading: asyncio.Task | None = None

    async def start(self, there: There) -> Relay:
        self.remote = await Remote(there.sandbox).start([*there.helper, "relay"], {})
        try:
            async with asyncio.timeout(30):
                self.port = json.loads(await self.remote.stdout.readline())["port"]
        except (TimeoutError, ValueError, KeyError):
            self.remote.kill()
            raise SandboxProblem("The connection to the model could not be opened in the sandbox") from None
        self._reading = asyncio.create_task(self._read())
        return self

    def close(self) -> None:
        self.remote.kill()

    async def _read(self) -> None:
        try:
            while line := await self.remote.stdout.readline():
                message = json.loads(line)
                number = message["id"]
                if "data" in message:
                    if number in self._open:
                        self._open[number][0].put_nowait(base64.b64decode(message["data"]))
                elif "end" in message:
                    if number in self._open:
                        self._open.pop(number)[1].cancel()
                else:
                    arrived: asyncio.Queue = asyncio.Queue()
                    self._open[number] = (arrived, asyncio.create_task(self._carry(number, arrived)))
        finally:
            for _, task in self._open.values():
                task.cancel()

    async def _carry(self, number: int, arrived: asyncio.Queue) -> None:
        def say(**message) -> None:
            self.remote.stdin.write((json.dumps({"id": number, **message}) + "\n").encode())

        writer = None
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", self.here)

            async def on() -> None:
                while True:
                    writer.write(await arrived.get())
                    await writer.drain()

            sending = asyncio.create_task(on())
            try:
                while data := await reader.read(65536):
                    say(data=base64.b64encode(data).decode())
            finally:
                sending.cancel()
        except OSError:
            pass
        finally:
            say(end=True)
            if writer is not None:
                writer.close()
