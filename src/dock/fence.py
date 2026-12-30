"""A fence around a process of an agent on this computer (`runs_in: fence`). See docs/design/fence.md.

The process starts in `bwrap` with an empty root, to which only what it needs is added, and with a network of its own that has nothing
but loopback. What it wants from outside goes over Unix sockets to a proxy here, which lets the listed sites through.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import os
import re
import shutil
import socket
import sys
import tempfile
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dock import system
from dock.config import number, port, state_dir

log = logging.getLogger("dock")

PLACE = "fence"  # what `runs_in` says
NAME = "This computer, fenced"
WORKER = Path(__file__).parent / "worker"
LAUNCHER = WORKER / "_dock_fenced.py"
SOCKETS = "/run/dock-fence"
INBOUND = "/run/dock-in"  # where the socket of a server inside is made
PROXY_PORT = 3129  # inside, where nothing else listens
SYSTEM = ("/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32", "/etc", "/opt", "/nix")
# Where installs may go beside the list of the agent. An install is inside the fence, as it can run code of the agent.
REGISTRIES = (
    "pypi.org", "files.pythonhosted.org", "registry.npmjs.org", "registry.yarnpkg.com", "jsr.io", "proxy.golang.org", "sum.golang.org",
    "crates.io", "index.crates.io", "static.crates.io", "repo.maven.apache.org", "repo1.maven.org", "plugins.gradle.org", "plugins-artifacts.gradle.org", "api.nuget.org",
)
INDEXES = ("UV_INDEX_URL", "UV_DEFAULT_INDEX", "npm_config_registry", "NPM_CONFIG_REGISTRY", "GOPROXY")
# Where toolchains are installed, when not in the usual place. All other such variables would point to what is not there.
TOOLCHAINS = ("GOROOT", "JAVA_HOME", "DOTNET_ROOT", "RUSTUP_HOME", "GOTOOLCHAIN")
# In a folder that the agent may write: what something outside the fence reads or runs.
KEPT = (".claude", ".vscode", ".idea", ".mcp.json", ".envrc")
HARMLESS = (".example", ".sample", ".template", ".dist")
NOT_LOOKED = {"node_modules", ".venv", "__pycache__"}
HOST = re.compile(r"[a-z0-9_.:-]{1,255}")
MOST_HEAD = 64 * 1024


def unavailable() -> str | None:
    """Why no fence can be made here, in one sentence. None when it can."""
    return system.fence_missing()


@dataclass(frozen=True)
class Walls:
    """What the fence of one agent is made from."""

    directory: Path  # its folder
    data: Path  # in the state folder: its home, conversations and packages there
    network: tuple[str, ...] | None  # None: nothing is listed, and a person is asked. Empty: `none`, and nobody is asked

    @classmethod
    def of(cls, directory: Path, agent_id: str, network: list[str] | None) -> Walls:
        directory, state = directory.resolve(), state_dir()
        # The copies that coding agents change (state/ask/<agent>/work) all have the same name. Each has a home and packages of its own, beside it.
        copy = directory.parent.parent == (state / "ask").resolve()
        return cls(directory, directory.parent / "loaded" if copy else state / f"{agent_id}.fence", None if network is None else tuple(network))

    @property
    def home(self) -> Path:
        return self.data / "home"

    @property
    def packages(self) -> Path:
        return self.data / ".venv"  # backups leave a .venv out


@dataclass
class Needs:
    """What a kind of agent needs beside its folder."""

    write: list[Path] = field(default_factory=list)
    read: list[Path] = field(default_factory=list)
    files: list[tuple[Path, Path]] = field(default_factory=list)  # a file of this computer, and where it is inside, to write
    tools: list[str] = field(default_factory=list)  # programs that it starts
    kept: bool = False  # its own folder is only to read while it runs, but for `write`: its rules are in there


def sentence(host: str, port_: int, why: str = "which is not on its list of sites") -> str:
    return f"The fence blocked {host}:{port_}, {why}"


def listed(entries: Iterable[str], host: str, port_: int) -> bool:
    for entry in entries:
        name, _, wanted = entry.partition(":")
        if wanted and int(wanted) != port_:
            continue
        if host == name or name.startswith("*.") and host.endswith(name[1:]):
            return True
    return False


def this_computer(address: str) -> bool:
    found = ipaddress.ip_address(address.partition("%")[0])
    if mapped := getattr(found, "ipv4_mapped", None):
        found = mapped
    if found.is_loopback or found.is_unspecified or found.is_link_local or found.is_multicast:
        return True
    with socket.socket(socket.AF_INET6 if found.version == 6 else socket.AF_INET) as probe:
        try:
            probe.bind((str(found), 0))  # only an address of this computer can be bound
        except OSError:
            return False
    return True


def literal(host: str) -> bool:
    """Whether it says by itself which computer is meant, so that a person saw it."""
    if host == "localhost":
        return True
    try:
        return str(ipaddress.ip_address(host)) == host
    except ValueError:
        return False


class Fence:
    """For one process. `open` it, start `command(...)`, and `close` it when the process is gone."""

    def __init__(self, walls: Walls, needs: Needs | None = None, *, nests: bool = False, installs: bool = False, ports: Iterable[int] = (),
                 ask: Callable[[str, int], Awaitable[bool]] | None = None, note: Callable[[str], None] | None = None, inbound: int | None = None) -> None:
        self.walls, self.needs, self.nests = walls, needs or Needs(), nests
        self.inbound = inbound  # a port that a server inside listens on; `way_in` leads to it
        self.ask, self.note = ask, note
        self.sites = tuple(walls.network or ())
        self.installs = installs
        if installs:
            named = [urlsplit(os.environ.get(name, "").split(",")[0]).hostname for name in INDEXES]
            self.sites += (*REGISTRIES, *filter(None, named))
        # Listed ports of this computer are reached directly, as a program does not use a proxy for them.
        local = [int(p) for name, _, p in (entry.partition(":") for entry in self.sites) if p and name in ("localhost", "127.0.0.1")]
        self.ports = list(dict.fromkeys((*ports, *(p for p in local if p != port()))))
        self.allowed: set[tuple[str, int]] = set()  # by a person, while the process lives
        self.refused: set[tuple[str, int]] = set()  # during this run
        self.noted: set[str] = set()
        self.asking: dict[tuple[str, int], asyncio.Task] = {}
        self.place = Path()
        self.servers: list[asyncio.Server] = []
        self.links: set[asyncio.Task] = set()

    @property
    def tmp(self) -> Path:
        return self.place / "tmp"

    def begin(self) -> None:
        """A run begins: it can be asked again about what was refused before, and is told again."""
        self.refused.clear()
        self.noted.clear()

    async def open(self) -> Fence:
        if problem := unavailable():
            raise OSError(problem)
        self.walls.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.place = Path(tempfile.mkdtemp(prefix="dock-fence-")).resolve()
        (self.place / "tmp").mkdir()
        (self.place / "sockets").mkdir()
        (self.place / "in").mkdir()
        (self.place / "empty").touch()
        self.servers.append(await asyncio.start_unix_server(self._proxy, self.place / "sockets/proxy", limit=MOST_HEAD))
        for one in self.ports:
            self.servers.append(await asyncio.start_unix_server(self._forward(one), self.place / f"sockets/{one}"))
        return self

    @property
    def way_in(self) -> Path:
        """The socket that leads to the port `inbound` inside, once the process has started."""
        return self.place / "in/serve.sock"

    def close(self) -> None:
        for server in self.servers:
            server.close()
        for task in (*self.links, *self.asking.values()):
            task.cancel()
        self.servers = []
        if self.place != Path():
            shutil.rmtree(self.place, ignore_errors=True)

    # ---------- the command ----------

    def environment(self, env: dict[str, str]) -> dict[str, str]:
        """The variables of the process, with those that the fence changes."""
        proxy = f"http://127.0.0.1:{PROXY_PORT}"
        ours = {name: value for name, value in env.items() if not name.startswith("XDG_") and name != "UV_CACHE_DIR"}
        uv_python = env.get("UV_PYTHON_INSTALL_DIR") or str(Path.home() / ".local/share/uv/python")
        return ours | {
            "HOME": str(self.walls.home), "TMPDIR": "/tmp", "UV_PYTHON_INSTALL_DIR": uv_python, "UV_PYTHON_DOWNLOADS": "never", "UV_LINK_MODE": "copy",
            "HTTP_PROXY": proxy, "HTTPS_PROXY": proxy, "http_proxy": proxy, "https_proxy": proxy, "NODE_USE_ENV_PROXY": "1", "DOCK_FENCED": "1",
            "NO_PROXY": "127.0.0.1,localhost,::1", "no_proxy": "127.0.0.1,localhost,::1",
        } | {name: os.environ[name] for name in TOOLCHAINS if name in os.environ}

    def command(self, command: list[str], cwd: Path) -> list[str]:
        """What to start, with `environment(env)`, so that `command` runs inside."""
        program = command[0]
        found = shutil.which(program) or (shutil.which(Path(program).name, path=str(cwd / Path(program).parent)) if os.sep in program else None)
        if found is None:
            raise FileNotFoundError(f"There is no program {program}")
        links = [f"{one}={SOCKETS}/{one}" for one in self.ports]
        if self.inbound:
            links.append(f"in:{self.inbound}={INBOUND}/serve.sock")
        return [
            *system.fence_command(nests=self.nests), *self.mounts(command), "--remount-ro", "/", "--chdir", str(cwd), "--",
            sys.executable, "-I", str(LAUNCHER), f"{PROXY_PORT}={SOCKETS}/proxy", *links, "--", *command,
        ]

    def mounts(self, command: list[str]) -> list[str]:
        made: dict[str, tuple[str, str]] = {}  # by the place inside: how, and from what. A later one counts
        links: dict[str, str] = {}

        def add(how: str, place: Path | str, source: Path | str | None = None) -> None:
            made[str(place)] = (how, str(source or place))

        for one in SYSTEM:
            if os.path.islink(one):
                links[one] = os.readlink(one)
            elif os.path.isdir(one):
                add("--ro-bind", one)
        if (named := _python_link()) and named.is_symlink():
            links[str(named)] = os.readlink(named)
        home = Path.home()
        for one in (WORKER, sys.prefix, sys.base_prefix, os.environ.get("UV_PYTHON_INSTALL_DIR") or home / ".local/share/uv/python", home / ".pyenv/versions",
                    os.environ.get("RUSTUP_HOME") or home / ".rustup", home / ".cargo/bin", *(os.environ.get(name) for name in TOOLCHAINS if name != "GOTOOLCHAIN"), *self.needs.read):
            if one and os.path.exists(one) and not _holds(Path(one)):
                add("--ro-bind", one)
        for word in ("uv", command[0], *self.needs.tools):
            self._tool(word, add, links)
        if self.walls.packages.is_dir() and not self.walls.packages.is_symlink():  # to read; an install is given them to write
            add("--ro-bind", self.walls.packages)
        add("--bind", self.walls.home)
        writable = [self.walls.directory, *self.needs.write]
        for folder in writable:
            add("--bind", folder)
        kept = self.needs.kept and not self.installs
        if kept:
            (self.walls.directory / ".venv").mkdir(exist_ok=True)  # covered below, which needs a place to be
            add("--ro-bind", self.walls.directory)
        # What is secret and lies in one of the system folders.
        for secret in (state_dir(), self.walls.directory.parent):
            if any(secret.is_relative_to(place) for place, (how, _) in made.items() if how == "--ro-bind"):
                add("--tmpfs", secret)
                for folder in (self.walls.home, *writable):
                    if folder.is_relative_to(secret):
                        add("--ro-bind" if kept and folder == self.walls.directory else "--bind", folder)
        for folder in writable:
            self._protect(folder, add)
        own = self.walls.directory
        for name in ("agent.yaml", "tests.yaml"):
            if (own / name).is_file():
                add("--ro-bind", own / name, (own / name).resolve())
        if (own / "pyproject.toml").is_file() and not (own / ".venv").is_symlink():
            add("--empty", own / ".venv")
        for real, inside in self.needs.files:
            if real.is_file():
                _plain_way(inside, self.walls.home)
                add("--bind", inside, real)

        add("--bind", "/tmp", self.tmp)
        add("--ro-bind", SOCKETS, self.place / "sockets")
        if self.inbound:
            add("--bind", INBOUND, self.place / "in")
        args = ["--proc", "/proc", "--dev", "/dev"]
        for place, target in links.items():
            if not any(Path(place).is_relative_to(one) for one in made):
                args += ["--symlink", target, place]
        for place in sorted(made, key=lambda place: (len(Path(place).parts), place)):
            how, source = made[place]
            args += ["--tmpfs", place, "--remount-ro", place] if how == "--empty" else ["--tmpfs", place] if how == "--tmpfs" else [how, source, place]
        return args

    def _tool(self, word: str, add, links: dict[str, str]) -> None:
        """A program on this computer that is not in a system folder: it, and no more around it than it needs."""
        if not (found := shutil.which(word)):
            return
        path = Path(os.path.abspath(found))
        for _ in range(10):
            if not path.is_symlink() or _in_system(path):
                break
            target = os.path.normpath(os.path.join(path.parent, os.readlink(path)))
            links[str(path)] = target
            path = Path(target)
        real = path.resolve()
        if _in_system(real):
            return
        parts = real.parts
        if "node_modules" in parts:
            add("--ro-bind", Path(*parts[:parts.index("node_modules") + 1]))
            return
        prefix = real.parent.parent
        whole = real.parent.name == "bin" and not _holds(prefix) and prefix.name not in (".local", ".cargo") and any((prefix / one).is_dir() for one in ("lib", "libexec", "pkg"))
        add("--ro-bind", prefix if whole else real)
        if not whole and path != real:
            add("--ro-bind", path, real)

    def _protect(self, folder: Path, add) -> None:
        seen = 0
        for root, folders, names in os.walk(folder):
            here = Path(root)
            if ".git" in folders and not (here / ".git").is_symlink():
                git = here / ".git"
                with contextlib.suppress(OSError):
                    (git / "hooks").mkdir(exist_ok=True)
                for one in (git / "hooks", git / "config"):
                    if one.exists() and not one.is_symlink():
                        add("--ro-bind", one)
            for name in (*folders, *names):
                if name in KEPT and not (here / name).is_symlink():
                    add("--ro-bind", here / name)
            for name in names:
                if (name == ".env" or name.startswith(".env.") or name.endswith(".env")) and not name.endswith(HARMLESS):
                    one = here / name
                    if one.is_symlink():  # what it leads to, when that can be seen inside
                        one = one.resolve()
                        if not one.is_relative_to(folder):
                            continue
                    if one.is_file():
                        add("--ro-bind", one, self.place / "empty")
            folders[:] = [f for f in folders if f not in NOT_LOOKED and f not in KEPT and f != ".git"]
            if (seen := seen + 1) > 20_000:
                log.warning("%s has more folders than are looked through for .env files", folder)
                break

    # ---------- the network ----------

    async def decide(self, host: str, port_: int) -> str | None:
        """None when it may be reached, or else the sentence that says why not."""
        key = (host, port_)
        if key in self.allowed or listed(self.sites, host, port_):
            return None
        if key not in self.refused and self.ask is not None and self.walls.network != ():
            task = self.asking.get(key)
            if task is None:  # one question for all that wait for it
                task = self.asking[key] = asyncio.create_task(self.ask(host, port_))
                task.add_done_callback(lambda _: self.asking.pop(key, None))
            try:
                async with asyncio.timeout(number("DOCK_ANSWER_MINUTES", "30", float) * 60):
                    if await asyncio.shield(task):
                        self.allowed.add(key)
                        return None
            except TimeoutError:
                pass
        self.refused.add(key)
        return sentence(host, port_)

    def _say(self, text: str) -> None:
        if text not in self.noted:
            self.noted.add(text)
            log.info("%s: %s", self.walls.directory.name, text)
            if self.note is not None:
                self.note(text)

    async def _connect(self, host: str, port_: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter] | str:
        """A connection to an allowed site, or why not."""
        if problem := await self.decide(host, port_):
            return problem
        found = await asyncio.get_running_loop().getaddrinfo(host, port_, type=socket.SOCK_STREAM)
        problem = None
        for *_, address in found:
            if this_computer(address[0]):
                if port_ == port():
                    problem = sentence(host, port_, "which is agent-dock itself")
                    continue
                if not literal(host):
                    problem = sentence(host, port_, "which leads to this computer")
                    continue
            try:
                async with asyncio.timeout(30):
                    return await asyncio.open_connection(address[0], port_)
            except (OSError, TimeoutError):
                continue
        if problem:
            return problem
        raise OSError("not reached")

    async def _proxy(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.links.add(task := asyncio.current_task())
        other = None
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            first, *headers = head[:-4].decode("latin-1").split("\r\n")
            method, target, version = first.split(" ")
            if method == "CONNECT":
                host, _, wanted = target.rpartition(":")
                path = ""
            else:
                address = urlsplit(target)
                if address.scheme != "http":
                    return await answer(writer, 400, "Only http:// and CONNECT are passed on")
                host, wanted = address.hostname or "", str(address.port or 80)
                path = (address.path or "/") + (f"?{address.query}" if address.query else "")
            host = host.strip("[]").lower().rstrip(".")
            if not HOST.fullmatch(host) or not wanted.isdigit() or not 0 < int(wanted) < 65536:
                return await answer(writer, 400, "This address is not passed on")
            connected = await self._connect(host, int(wanted))
            if isinstance(connected, str):
                self._say(connected)  # before the agent hears of it, so that the run has it
                return await answer(writer, 403, connected)
            from_there, other = connected
            if method == "CONNECT":
                writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
                await both(pipe(reader, other), pipe(from_there, writer))
                return
            # Plain HTTP: one request for each connection, so that no second one goes past the list.
            kept, length = [], 0
            for line in headers:
                name, _, value = line.partition(":")
                if name.strip().lower() == "transfer-encoding":
                    return await answer(writer, 411, "Send the length of the body")
                if name.strip().lower() == "content-length":
                    length = int(value.strip())
                if name.strip().lower() not in ("host", "connection", "proxy-connection", "proxy-authorization"):
                    kept.append(line)
            where = host if int(wanted) == 80 else f"{host}:{wanted}"
            other.write("\r\n".join([f"{method} {path} {version}", f"Host: {where}", *kept, "Connection: close", "", ""]).encode("latin-1"))

            async def body() -> None:
                left = length
                while left > 0 and (data := await reader.read(min(left, 65536))):
                    left -= len(data)
                    other.write(data)
                    await other.drain()

            sending = asyncio.create_task(body())
            try:
                await pipe(from_there, writer)
            finally:
                sending.cancel()
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            with contextlib.suppress(OSError):
                await answer(writer, 502, "The site could not be reached")
        except asyncio.CancelledError:
            pass
        finally:
            self.links.discard(task)
            for one in (writer, other):
                if one is not None:
                    one.close()

    def _forward(self, port_: int):
        """A port of this computer that the process may reach: the model connection, and listed ones."""
        async def one(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            self.links.add(task := asyncio.current_task())
            other = None
            try:
                from_there, other = await asyncio.open_connection("127.0.0.1", port_)
                await both(pipe(reader, other), pipe(from_there, writer))
            except (OSError, asyncio.CancelledError):
                pass
            finally:
                self.links.discard(task)
                for end in (writer, other):
                    if end is not None:
                        end.close()

        return one


def _in_system(path: Path) -> bool:
    return any(path.is_relative_to(one) for one in SYSTEM)


def _python_link() -> Path | None:
    """The folder of Python as our environment names it. uv names it by a link such as cpython-3.14, which `sys.base_prefix` does not show."""
    link = Path(sys.executable)
    while link.is_symlink():
        link = link.parent / os.readlink(link)
        if link.parent != Path(sys.executable).parent:
            return link.parent.parent
    return None


def _holds(path: Path) -> bool:
    """Whether giving this folder would give the home folder or the state folder with it."""
    real = path.resolve()
    return Path.home().resolve().is_relative_to(real) or state_dir().is_relative_to(real)


def _plain_way(inside: Path, home: Path) -> None:
    """The agent can write its home. A link that it left there must not say where the next mount goes."""
    here = home
    for part in inside.relative_to(home).parts:
        here /= part
        if here.is_symlink():
            here.unlink()
    inside.parent.mkdir(parents=True, exist_ok=True)


async def pipe(source: asyncio.StreamReader, target: asyncio.StreamWriter) -> None:
    with contextlib.suppress(OSError):
        while data := await source.read(65536):
            target.write(data)
            await target.drain()
        if target.can_write_eof():
            target.write_eof()


async def both(*directions) -> None:
    await asyncio.gather(*directions, return_exceptions=True)


async def answer(writer: asyncio.StreamWriter, status: int, text: str) -> None:
    body = f"{text}\n".encode()
    writer.write(f"HTTP/1.1 {status} {'Blocked by the fence' if status == 403 else 'Not passed on'}\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
    await writer.drain()
