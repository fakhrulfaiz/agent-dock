"""What an agent needs beside itself, such as a database: `needs` in agent.yaml. A person starts it; it runs in Docker, for this computer only.

There is no way to ask for a folder of this computer or more rights, so code from elsewhere cannot either. Design: docs/design/needs.md.
"""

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
import socket
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
import yaml

from dock import keys
from dock.config import VARIABLE_PATTERN, allowed_variable, words
from dock.files import FileProblem

if TYPE_CHECKING:
    from dock.agents import Agent

log = logging.getLogger("dock")

NAME = re.compile(r"[a-z][a-z0-9-]{0,30}")
IMAGE = re.compile(r"[a-z0-9][A-Za-z0-9._/:@-]{0,250}")
PLACE = re.compile(r"\{(host|port|secret)\}")
READY_SECONDS = 120
LINES, LINE = 60, 500
SETUP = ""  # in place of the name of a need


@dataclass(frozen=True)
class Need:
    name: str
    image: str
    port: int  # inside its container
    data: str | None = None  # the folder in it that is kept
    environment: dict[str, str] = field(default_factory=dict)
    command: tuple[str, ...] = ()
    ready: tuple[str, ...] = ()  # a command in the container that succeeds once it answers
    gives: dict[str, str] = field(default_factory=dict)  # variables of the agent, with {host}, {port} and {secret}
    title: str = ""
    page: tuple[int, str] | None = None  # as in Known
    sleep: bool = True  # stops while nobody uses its agent


@dataclass(frozen=True)
class Known:
    title: str
    images: tuple[str, ...]  # the first is used when nothing names one
    port: int
    data: str
    ready: tuple[str, ...]
    prefixes: str  # of the variables that lead to it
    url: str
    environment: dict[str, str] = field(default_factory=dict)
    user: str | None = None
    packages: tuple[str, ...] = ()  # which show that the code uses it
    page: tuple[int, str] | None = None  # its own page: the port in the container, and the path, with {direct} for the address of the service itself, when the page connects to it from the browser
    peek: tuple[str, ...] = ()  # a command in the container that says what is in it: a name, a comma and a number on each line


KNOWN = (
    Known("Postgres", ("postgres", "pgvector/pgvector", "postgis/postgis", "timescale/timescaledb"), 5432, "/var/lib/postgresql/data", ("pg_isready", "-h", "127.0.0.1", "-U", "app"),
          r"POSTGRES(?:QL)?|PG|DB|DATABASE|SQL", "postgresql://app:{secret}@{host}:{port}/app",
          {"POSTGRES_USER": "app", "POSTGRES_PASSWORD": "{secret}", "POSTGRES_DB": "app"}, "app", ("psycopg", "psycopg2", "psycopg2-binary", "psycopg-binary", "asyncpg", "pgvector"),
          peek=("psql", "-h", "127.0.0.1", "-U", "app", "-d", "app", "-Atc", "SELECT relname || ', ' || n_live_tup FROM pg_stat_user_tables ORDER BY n_live_tup DESC LIMIT 20")),
    Known("MySQL", ("mysql", "mariadb"), 3306, "/var/lib/mysql", ("sh", "-c", 'mysqladmin ping -h 127.0.0.1 -uapp -p"$MYSQL_PASSWORD" || mariadb-admin ping -h 127.0.0.1 -uapp -p"$MYSQL_PASSWORD"'),
          r"MYSQL|MARIADB|DB|DATABASE|SQL", "mysql://app:{secret}@{host}:{port}/app",
          {"MYSQL_USER": "app", "MYSQL_PASSWORD": "{secret}", "MYSQL_DATABASE": "app", "MYSQL_RANDOM_ROOT_PASSWORD": "yes"}, "app", ("mysqlclient", "pymysql", "aiomysql", "mysql-connector-python")),
    Known("Redis", ("redis", "valkey/valkey", "redis/redis-stack-server"), 6379, "/data", ("sh", "-c", "redis-cli ping | grep PONG || valkey-cli ping | grep PONG"),
          r"REDIS|VALKEY|CACHE|BROKER|CELERY_BROKER", "redis://{host}:{port}/0", packages=("redis", "langgraph-checkpoint-redis")),
    Known("MongoDB", ("mongo",), 27017, "/data/db", ("mongosh", "--quiet", "--eval", "db.runCommand({ping: 1})"),
          r"MONGO(?:DB)?", "mongodb://app:{secret}@{host}:{port}/?authSource=admin",
          {"MONGO_INITDB_ROOT_USERNAME": "app", "MONGO_INITDB_ROOT_PASSWORD": "{secret}"}, "app", ("pymongo", "motor")),
    Known("Qdrant", ("qdrant/qdrant",), 6333, "/qdrant/storage", (), r"QDRANT", "http://{host}:{port}", packages=("qdrant-client", "langchain-qdrant"), page=(6333, "/dashboard")),
    # LangChain reads the schema of a graph with APOC, which the image has and turns on when asked.
    Known("Neo4j", ("neo4j",), 7687, "/data", ("sh", "-c", 'cypher-shell -a bolt://127.0.0.1:7687 -u neo4j -p "${NEO4J_AUTH#neo4j/}" "RETURN 1"'),
          r"NEO4J", "bolt://{host}:{port}", {"NEO4J_AUTH": "neo4j/{secret}", "NEO4J_PLUGINS": '["apoc"]'}, "neo4j", ("neo4j", "langchain-neo4j"),
          (7474, "/browser/?connectURL={direct}"),
          ("sh", "-c", 'cypher-shell --format plain -a bolt://127.0.0.1:7687 -u neo4j -p "${NEO4J_AUTH#neo4j/}" "MATCH (n) UNWIND labels(n) AS kind RETURN kind, count(*) AS many ORDER BY many DESC LIMIT 20"')),
)
TAGS = {"postgres": "17-alpine", "pgvector/pgvector": "pg17", "mysql": "8.4", "redis": "7-alpine", "mongo": "8", "qdrant/qdrant": "v1.15.4", "neo4j": "5-community"}
FIELDS = {"page", "sleep", "image", "port", "data", "environment", "command", "ready", "gives"}


def known(image: str) -> Known | None:
    name = image.split("@")[0]
    name = name.rsplit(":", 1)[0] if ":" in name.rsplit("/", 1)[-1] else name
    name = name.removeprefix("docker.io/").removeprefix("library/")
    return next((one for one in KNOWN if name in one.images), None)


def read(value) -> dict[str, Need]:
    """`needs` of agent.yaml."""
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > 10:
        raise ValueError("needs in agent.yaml must be names, each with an image, such as: db: {image: postgres:17-alpine}")
    found = {}
    for name, said in value.items():
        said = {"image": said} if isinstance(said, str) else said
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise ValueError("A name under needs in agent.yaml has only small letters, digits and -")
        if not isinstance(said, dict) or set(said) - FIELDS:
            raise ValueError(f"needs {name} in agent.yaml takes {', '.join(sorted(FIELDS))}")
        image = said.get("image")
        if not isinstance(image, str) or not IMAGE.fullmatch(image):
            raise ValueError(f"needs {name} in agent.yaml must have the image of a container")
        usual = known(image)
        port, data = said.get("port", usual and usual.port), said.get("data", usual and usual.data)
        if not isinstance(port, int) or isinstance(port, bool) or not 0 < port < 65536:
            raise ValueError(f"needs {name} in agent.yaml must say the port inside its container")
        if data is not None and not (isinstance(data, str) and re.fullmatch(r"/[\w.-]+(/[\w.-]+)*", data) and ".." not in data):
            raise ValueError(f"data of needs {name} in agent.yaml is the folder inside its container that is kept, such as /data")
        if not isinstance(said.get("sleep", True), bool):
            raise ValueError(f"sleep of needs {name} in agent.yaml must be true or false")
        environment = _texts(said.get("environment", usual.environment if usual else {}), name, "environment", VARIABLE_PATTERN.fullmatch)
        gives = _texts(said.get("gives", {}), name, "gives", allowed_variable)
        found[name] = Need(name, image, port, data, environment, _command(said.get("command"), name, "command"),
                           _command(said["ready"], name, "ready") if "ready" in said else usual.ready if usual else (), gives, usual.title if usual else image, _page(said.get("page"), name), said.get("sleep", True))
    return found


def _page(value, name: str) -> tuple[int, str] | None:
    if value is None:
        return None
    if isinstance(value, bool) or not (match := re.fullmatch(r"(\d{1,5})(/[^\s{}]*)?", str(value))) or not 0 < int(match[1]) < 65536:
        raise ValueError(f"page of needs {name} in agent.yaml is a port inside its container, with a path if it has one, such as 9001 or 8080/ui")
    return int(match[1]), match[2] or "/"


def _texts(value, name: str, what: str, good) -> dict[str, str]:
    if not isinstance(value, dict) or not all(isinstance(k, str) and good(k) and isinstance(v, str | int) and not isinstance(v, bool) and "\0" not in str(v) for k, v in value.items()):
        raise ValueError(f"{what} of needs {name} in agent.yaml must be names of variables, each with a text")
    return {k: str(v) for k, v in value.items()}


def _command(value, name: str, what: str) -> tuple[str, ...]:
    if value is None:
        return ()
    value = words(value) if isinstance(value, str) else value
    if not isinstance(value, list) or not all(isinstance(one, str) and "\0" not in one for one in value):
        raise ValueError(f"{what} of needs {name} in agent.yaml must be a command")
    return tuple(value)


def filled(text: str, host: str, port: int | str, secret: str) -> str:
    return PLACE.sub(lambda one: {"host": host, "port": str(port), "secret": secret}[one[1]], text)


# ---------- what the code seems to need ----------

def suggest(directory: Path, names: list[str]) -> dict:
    """`needs` and `setup` for agent.yaml, from the compose file or the packages of a project, and the services of the compose file that nobody knows here.
    `names`: the variables that the code reads."""
    services, others = _composed(directory), []
    found: dict[str, dict] = {}
    left = list(names)
    for name, image in services:
        one = known(image)
        if one is None:
            others.append(f"{name} ({image})")
            continue
        gives = _gives(one, left)
        left = [variable for variable in left if variable not in gives]
        found[name] = {"image": image, **({"gives": gives} if gives else {})}
    if not services:
        uses = _packages(directory)
        for one in KNOWN:
            if not uses.intersection(one.packages) or not (gives := _gives(one, left)):
                continue
            image = "pgvector/pgvector" if "pgvector" in uses and one.title == "Postgres" else one.images[0]
            left = [variable for variable in left if variable not in gives]
            found["db" if one.title in ("Postgres", "MySQL") else one.title.lower()] = {"image": f"{image}:{TAGS[image]}", "gives": gives}
    setup = "python manage.py migrate --noinput" if (directory / "manage.py").is_file() else None
    return {"needs": found, "setup": setup if found else None, "others": others}


def _gives(one: Known, names: list[str]) -> dict[str, str]:
    said = re.compile(rf"(?:{one.prefixes})_?(?:(HOST|HOSTNAME|SERVER)|(PORT)|(USER|USERNAME)|(PASSWORD|PASS|PWD)|(DB|NAME|DATABASE|DB_NAME|DATABASE_NAME)|(URL|URI|DSN|CONNECTION_STRING))")
    found = {}
    for name in names:
        if match := said.fullmatch(name):
            value = ("{host}", "{port}", one.user, "{secret}" if one.user else None, one.user, one.url)[match.lastindex - 1]
            if value:
                found[name] = value
    return found


def _composed(directory: Path) -> list[tuple[str, str]]:
    """The services of a compose file that come as an image. One that is built is the program itself."""
    for name in ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml"):
        try:
            data = yaml.safe_load((directory / name).read_text(encoding="utf-8"))
            found = []
            for service, about in data["services"].items():
                if "build" in about or not isinstance(about.get("image"), str):
                    continue
                image = re.sub(r"\$\{\w+:?-([^}]*)\}", r"\1", about["image"])
                own = re.sub(r"[^a-z0-9-]", "-", str(service).lower()).strip("-")
                if NAME.fullmatch(own) and IMAGE.fullmatch(image):
                    found.append((own, image))
            return found
        except (OSError, yaml.YAMLError, KeyError, TypeError, AttributeError, UnicodeDecodeError):
            continue
    return []


def _packages(directory: Path) -> set[str]:
    found = set()
    for name in ("pyproject.toml", "requirements.txt"):
        with contextlib.suppress(OSError, UnicodeDecodeError):
            found |= {one.lower().replace("_", "-") for one in re.findall(r"^[\s\"']*([A-Za-z][\w.-]*)", (directory / name).read_text(encoding="utf-8"), re.MULTILINE)}
            found |= {one.lower().replace("_", "-") for one in re.findall(r"[\"']([A-Za-z][\w.-]*)", (directory / name).read_text(encoding="utf-8"))}
    return found


# ---------- running it ----------

class Book:
    """What is on, and where. One for the process, as the keys are: an agent asks here for its values."""

    def __init__(self) -> None:
        self.path: Path | None = None
        self.on: dict[str, dict[str, int]] = {}  # agent: need: port
        self.wake: Callable[[str], Awaitable[None]] | None = None  # see Services.wake; each process of an agent calls it before it starts

    def open(self, state_dir: Path) -> None:
        self.path, self.on = state_dir / "needs.json", {}
        with contextlib.suppress(OSError, ValueError, AttributeError):
            found = json.loads(self.path.read_text(encoding="utf-8"))
            self.on = {agent: {need: port for need, port in ports.items() if isinstance(port, int)} for agent, ports in found.items()}

    def set(self, agent_id: str, need: str, port: int | None) -> None:
        ports = {name: one for name, one in self.on.get(agent_id, {}).items() if name != need} | ({need: port} if port else {})
        found = {name: one for name, one in self.on.items() if name != agent_id} | ({agent_id: ports} if ports else {})
        partial = self.path.with_suffix(".tmp")
        partial.write_text(json.dumps(found), encoding="utf-8")
        partial.replace(self.path)
        self.on = found

    def giver(self, agent_id: str, needs: dict[str, Need], variable: str) -> str | None:
        """The need that fills in a variable now."""
        on = self.on.get(agent_id, {})
        return next((name for name, need in needs.items() if name in on and variable in need.gives), None)

    def value(self, agent_id: str, needs: dict[str, Need], variable: str) -> str | None:
        name = self.giver(agent_id, needs, variable)
        if name is None:
            return None
        return filled(needs[name].gives[variable], "127.0.0.1", self.on[agent_id][name], keys.keys.hidden(agent_id, name) or "")


book = Book()


@dataclass
class Going:
    state: str = "starting"  # running, ended
    problem: str = ""
    lines: deque[str] = field(default_factory=lambda: deque(maxlen=LINES))
    task: asyncio.Task | None = None
    again: bool = False  # it is woken up, with what it has


class Services:
    """The containers. Each is made anew when it starts; what it keeps is in a volume."""

    def __init__(self, state_dir: Path, setup: Callable, on_ready: Callable, find: Callable[[str], Agent | None] = lambda agent_id: None) -> None:
        """`setup`: runs the command that makes the tables of an agent. `on_ready`: told the id of an agent when all it needs answers. `find`: the agent with an id."""
        self.setup, self.on_ready, self.find = setup, on_ready, find
        self.asleep: set[str] = set()  # agents whose containers are stopped until somebody uses them
        self.used: dict[str, float] = {}  # when
        self.locks: dict[str, asyncio.Lock] = {}
        self.mark = hashlib.sha256(str(state_dir).encode()).hexdigest()[:8]  # two agent-docks on one computer have their own
        self.going: dict[tuple[str, str], Going] = {}
        self.places: dict[str, tuple[str, str, int, int | None]] = {}  # of the pages, for `Front`: the agent, the name, their port and that of the service, if they connect to it

    def container(self, agent_id: str, need: str) -> str:
        return f"dock-{self.mark}-{agent_id}-{need}"

    async def about(self, agent: Agent) -> list[dict]:
        found = []
        for need in agent.requires.values():
            one, on = self.going.get((agent.id, need.name)), need.name in book.on.get(agent.id, {})
            state = one.state if one else "stopped"
            if on and agent.id in self.asleep and state != "ended":
                state = "asleep"
            elif on and state != "starting":  # it may have ended since, or run from before agent-dock started
                state = "running" if await self._runs(self.container(agent.id, need.name)) else "ended"
            found.append({"name": need.name, "title": need.title, "image": need.image, "state": state if on or one else "stopped", "gives": list(need.gives), "on": on,
                          "problem": one.problem if one else "", "log": list(one.lines) if one and one.state != "running" else []})
        return found

    async def inside(self, agent: Agent) -> list[dict]:
        """What is in those that run, as far as that is known here: how many of each kind."""
        found = []
        for need in agent.requires.values():
            usual = known(need.image)
            if usual is None or not usual.peek or need.name not in book.on.get(agent.id, {}):
                continue
            if agent.id in self.asleep:
                found.append({"name": need.name, "title": need.title, "answers": False, "asleep": True, "has": []})
                continue
            code, said = await _docker("exec", self.container(agent.id, need.name), *usual.peek, seconds=15)
            rows = [match for line in said.splitlines() if (match := re.fullmatch(r'"?([^"]+)"?, (\d+)', line.strip()))] if code == 0 else []
            found.append({"name": need.name, "title": need.title, "answers": code == 0, "has": [{"name": row[1], "many": int(row[2])} for row in rows]})
        return found

    async def pages(self, agent: Agent) -> list[dict]:
        """Those that run and answer with a page: on any port that the image names, or on the one that agent.yaml says."""
        found = []
        for need in agent.requires.values() if agent.id not in self.asleep else ():
            port, usual = book.on.get(agent.id, {}).get(need.name), known(need.image)
            if port is None or usual and not usual.page and not need.page:
                continue
            code, said = await _docker("port", self.container(agent.id, need.name), seconds=15)
            for inside, outside in dict(re.findall(r"^(\d+)/tcp -> 127\.0\.0\.1:(\d+)$", said, re.MULTILINE) if code == 0 else ()).items():
                path = next((path for page in (need.page, usual and usual.page) if page and page[0] == int(inside) for path in [page[1]]), "/")
                if await has_pages(int(outside), path.split("?")[0]):
                    found.append({"name": need.name, "title": need.title, "port": int(inside), "path": path})
                    self.places[f"{agent.id}.{need.name}.{inside}"] = agent.id, need.name, int(outside), port if "{direct}" in path else None
        return found

    def _place(self, place: str) -> tuple[str, str, int, int | None] | None:
        found = self.places.get(place)
        if not found or found[1] not in book.on.get(found[0], {}) or found[0] in self.asleep:
            return None
        self.used[found[0]] = time.monotonic()
        return found

    def port_of(self, place: str) -> int | None:
        return found[2] if (found := self._place(place)) else None

    def direct_of(self, place: str) -> int | None:
        return found[3] if (found := self._place(place)) else None

    def sign_in(self, agent: Agent, name) -> dict:
        """What the page of one asks for: the password was made up here, so nobody knows it."""
        need = agent.requires.get(name) if isinstance(name, str) else None
        if need is None or need.name not in book.on.get(agent.id, {}):
            raise FileProblem("It does not run", 404)
        uses = any("{secret}" in text for text in (*need.environment.values(), *need.command))
        return {"user": usual.user if (usual := known(need.image)) else None, "password": keys.keys.hidden(agent.id, name) if uses else None}

    def begin(self, agent: Agent) -> None:
        """Starts all of them. Its values are there at once, though it takes a while until something answers."""
        if shutil.which("docker") is None:
            raise FileProblem(f"{', '.join(one.title for one in agent.requires.values())} needs Docker, which is not installed here. See https://docs.docker.com/engine/install/", 409)
        self.asleep.discard(agent.id)
        self.used[agent.id] = time.monotonic()
        for need in agent.requires.values():
            place = (agent.id, need.name)
            if (one := self.going.get(place)) and one.state == "starting":
                continue
            if keys.keys.hidden(agent.id, need.name) is None:
                keys.keys.hide(agent.id, need.name, secrets.token_hex(24))
            if need.name not in book.on.get(agent.id, {}):
                book.set(agent.id, need.name, _free_port())
            one = self.going[place] = Going()
            one.task = asyncio.create_task(self._start(agent, need, one))
        if (one := self.going.get((agent.id, SETUP))) is None or one.state != "starting":
            one = self.going[(agent.id, SETUP)] = Going()
            one.task = asyncio.create_task(self._set_up(agent, one))

    async def ready(self, agent: Agent, say=lambda line: None) -> bool:
        """Waits until all that were started answer. Whether its tables were made just now."""
        await self.wake(agent.id, say)
        one = self.going.get((agent.id, SETUP))
        if one is None or one.state == "running":
            return False
        if one.state == "starting":
            say(f"Waiting for {', '.join(need.title for need in agent.requires.values())}")
            await asyncio.wait([one.task])
        if one.state == "ended":
            raise FileProblem(one.problem, 409)
        return True

    # ---------- asleep while nobody uses it ----------

    async def rouse(self, agent_id: str) -> None:
        """Starts what sleeps, and does not wait for it."""
        self.used[agent_id] = time.monotonic()
        if agent_id not in self.asleep:
            return
        async with self.locks.setdefault(agent_id, asyncio.Lock()):  # it may be going to sleep right now
            agent = self.find(agent_id) if agent_id in self.asleep else None
            if agent is None:
                return
            self.asleep.discard(agent_id)
            log.info("Waking up what agent %s needs", agent_id)
            on = book.on.get(agent_id, {})
            for need in [one for one in agent.requires.values() if one.name in on]:
                await self._cancel((agent_id, need.name))
                one = self.going[(agent_id, need.name)] = Going(again=True)
                one.task = asyncio.create_task(self._wake(agent, need, one))

    async def wake(self, agent_id: str, say=lambda line: None) -> None:
        """Before anything of an agent runs: what it needs answers again."""
        await self.rouse(agent_id)
        woken = [one for (owner, _), one in list(self.going.items()) if owner == agent_id and one.again]
        if waiting := [one.task for one in woken if one.state == "starting"]:
            say("Waking up what it needs")
            await asyncio.wait(waiting)
        if problem := next((one.problem for one in woken if one.state == "ended"), None):
            raise FileProblem(problem, 409)

    async def _wake(self, agent: Agent, need: Need, one: Going) -> None:
        container = self.container(agent.id, need.name)
        code, _ = await _docker("start", container)
        if code:  # it is gone, or something else has its port now: a new one, with the same data
            await self._start(agent, need, one)
        else:
            try:
                await self._answers(container, need, book.on[agent.id][need.name], keys.keys.hidden(agent.id, need.name) or "", one)
                one.state = "running"
            except (FileProblem, OSError) as problem:
                one.problem, one.state = str(problem), "ended"
                log.error("%s of agent %s could not wake up: %s", need.name, agent.id, problem)
        if one.state == "ended":
            self.asleep.add(agent.id)  # the next message tries again

    async def rest(self, idle_seconds: float, busy: Callable[[str], bool]) -> None:
        """Stops what was not used for a while. The containers stay, so waking up is quick."""
        now = time.monotonic()
        for agent_id in [one for one in book.on if one not in self.asleep]:
            if busy(agent_id) or any(owner == agent_id and one.state == "starting" for (owner, _), one in self.going.items()):
                self.used[agent_id] = now
            if now - self.used.setdefault(agent_id, now) < idle_seconds or (agent := self.find(agent_id)) is None:
                continue
            names = [name for name in book.on[agent_id] if name in agent.requires]
            if not names or not all(agent.requires[name].sleep for name in names):
                continue
            self.asleep.add(agent_id)  # from here on a message waits for the lock, and then wakes it up
            async with self.locks.setdefault(agent_id, asyncio.Lock()):
                log.info("Stopping what agent %s needs, as nobody uses it", agent_id)
                for name in names:
                    await _docker("stop", "--time", "20", self.container(agent_id, name))

    async def rest_forever(self, idle_seconds: float, busy: Callable[[str], bool]) -> None:
        while True:
            await asyncio.sleep(min(30.0, max(idle_seconds / 4, 0.1)))
            try:
                await self.rest(idle_seconds, busy)
            except Exception:  # it must go on for the others
                log.exception("What agents need could not be stopped")

    async def _set_up(self, agent: Agent, one: Going) -> None:
        try:
            for need in agent.requires.values():
                other = self.going[(agent.id, need.name)]
                await asyncio.wait([other.task])
                if other.state != "running":
                    raise FileProblem(f"{need.title} did not start: {other.problem}")
            await self.setup(agent, one.lines.append)
            one.state = "running"
        except Exception as problem:  # whatever it is, a person has to see it
            one.problem, one.state = str(problem), "ended"
            log.error("Agent %s could not be set up: %s", agent.id, problem)
        self.on_ready(agent.id)

    def setting_up(self, agent_id: str) -> dict:
        """How the command that makes its tables went."""
        one = self.going.get((agent_id, SETUP))
        return {"state": one.state, "problem": one.problem, "log": list(one.lines)} if one else {"state": "stopped", "problem": "", "log": []}

    async def stop(self, agent: Agent) -> None:
        """What it has saved stays."""
        self.asleep.discard(agent.id)
        await self._cancel((agent.id, SETUP))
        for name in {*agent.requires, *book.on.get(agent.id, {})}:
            await self._halt(agent.id, name)
            book.set(agent.id, name, None)

    async def _halt(self, agent_id: str, need: str) -> None:
        await self._cancel((agent_id, need))
        container = self.container(agent_id, need)
        if shutil.which("docker"):
            await _docker("stop", "--time", "20", container)  # so that a database can finish writing
            await _docker("rm", "--force", container)

    async def _cancel(self, place: tuple[str, str]) -> None:
        one = self.going.pop(place, None)
        if one is not None and one.task is not None:
            one.task.cancel()
            await asyncio.gather(one.task, return_exceptions=True)

    async def erase(self, agent: Agent) -> None:
        """The data too, and the password it was made with."""
        await self.stop(agent)
        for name in agent.requires:
            code, said = await _docker("volume", "rm", "--force", self.container(agent.id, name))
            if code:
                raise FileProblem(said or "The data could not be deleted", 409)
            keys.keys.unhide(agent.id, name)

    async def resume(self, agents: list[Agent]) -> None:
        """Those that were on and are not there, for instance after Docker was started again. They sleep until somebody uses them."""
        for agent in agents:
            on = book.on.get(agent.id, {})
            if on and agent.requires and not agent.problem and not all([await self._runs(self.container(agent.id, name)) for name in on]):
                if all(need.sleep for need in agent.requires.values()):
                    self.asleep.add(agent.id)
                    continue
                try:
                    self.begin(agent)
                except FileProblem as problem:
                    log.error("What agent %s needs could not start: %s", agent.id, problem)

    async def close(self) -> None:
        """The containers stay, as they were when agent-dock ended."""
        tasks = [one.task for one in self.going.values() if one.task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _runs(self, container: str) -> bool:
        code, said = await _docker("inspect", "--format", "{{.State.Running}}", container)
        return code == 0 and said == "true"

    async def _start(self, agent: Agent, need: Need, one: Going) -> None:
        container = self.container(agent.id, need.name)
        try:
            if (await _docker("image", "inspect", "--format", "ok", need.image))[0]:
                one.lines.append(f"Downloading {need.image}")
                code, said = await _docker("pull", "--quiet", need.image, seconds=1800)
                if code:
                    raise FileProblem(said or f"{need.image} could not be downloaded")
            await _docker("stop", "--time", "20", container)
            await _docker("rm", "--force", container)
            port = book.on[agent.id][need.name]
            if not _is_free(port):
                port = _free_port()
                book.set(agent.id, need.name, port)
            secret = keys.keys.hidden(agent.id, need.name) or ""
            inside = {name: filled(value, "127.0.0.1", need.port, secret) for name, value in need.environment.items()}
            one.lines.append(f"Starting {need.image}")
            code, said = await _docker(
                "run", "--detach", "--name", container, "--label", f"agent-dock={self.mark}", "--restart", "unless-stopped", "--security-opt", "no-new-privileges",
                "--publish", f"127.0.0.1:{port}:{need.port}", *(part for other in await _ports(need) for part in ("--publish", f"127.0.0.1::{other}")), *(("--volume", f"{container}:{need.data}") if need.data else ()),
                *(part for name in inside for part in ("--env", name)),  # the values are not in the list of programs of this computer
                need.image, *(filled(word, "127.0.0.1", need.port, secret) for word in need.command), env=inside, seconds=120)
            if code:
                raise FileProblem(said or "Docker could not start it")
            await self._answers(container, need, port, secret, one)
            one.state = "running"
        except (FileProblem, OSError) as problem:
            one.problem, one.state = str(problem), "ended"
            log.error("%s of agent %s could not start: %s", need.name, agent.id, problem)

    async def _answers(self, container: str, need: Need, port: int, secret: str, one: Going) -> None:
        until = asyncio.get_running_loop().time() + READY_SECONDS
        while asyncio.get_running_loop().time() < until:
            if need.ready:
                fine = (await _docker("exec", container, *need.ready))[0] == 0
            else:
                fine = await _speaks(port)
            if fine:
                return
            if not await self._runs(container):
                break
            await asyncio.sleep(0.5)
        _, said = await _docker("logs", "--tail", "15", container)
        one.lines.extend(line[:LINE].replace(secret, "***") for line in said.splitlines())
        raise FileProblem("It ended by itself" if not await self._runs(container) else f"It did not answer within {READY_SECONDS} seconds")


async def has_pages(port: int, path: str = "/") -> bool:
    """Whether this address shows a page, or leads to one, such as a sign-in."""
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=10) as client:
            async with client.stream("GET", f"http://127.0.0.1:{port}{path}", headers={"Accept": "text/html"}) as answer:
                return 300 <= answer.status_code < 400 or (answer.is_success or answer.status_code == 401) and "html" in answer.headers.get("content-type", "")
    except (httpx.HTTPError, httpx.InvalidURL):
        return False


async def _ports(need: Need) -> list[int]:
    """The other ports that it listens on, as its image says: its own page may be at one of them."""
    _, said = await _docker("image", "inspect", "--format", "{{range $port, $_ := .Config.ExposedPorts}}{{$port}} {{end}}", need.image)
    named = [int(one.removesuffix("/tcp")) for one in said.split() if re.fullmatch(r"\d{1,5}(/tcp)?", one)]
    usual = known(need.image)
    if usual and not usual.page:
        named = []
    more = [page[0] for page in (need.page, usual and usual.page) if page]
    return [one for one in dict.fromkeys([*more, *named]) if one != need.port][:10]


async def _speaks(port: int) -> bool:
    try:
        _, writer = await asyncio.open_connection("127.0.0.1", port)
    except OSError:
        return False
    writer.close()
    return True


async def _docker(*command: str, env: dict[str, str] | None = None, seconds: float = 60) -> tuple[int, str]:
    process = await asyncio.create_subprocess_exec("docker", *command, env=os.environ | (env or {}), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        said, _ = await asyncio.wait_for(process.communicate(), seconds)
    except (TimeoutError, asyncio.CancelledError) as ended:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()
        if isinstance(ended, asyncio.CancelledError):
            raise
        return 1, "Docker did not answer in time"
    return process.returncode, said.decode("utf-8", "replace").strip()[-2000:]


def _free_port() -> int:
    with socket.socket() as one:
        one.bind(("127.0.0.1", 0))
        return one.getsockname()[1]


def _is_free(port: int) -> bool:
    with socket.socket() as one:
        try:
            one.bind(("127.0.0.1", port))
        except OSError:
            return False
        return True


# ---------- elsewhere ----------

def compose(tag: str, agents: list[Agent], names: list[str], volume: str, port: int) -> tuple[str, list[str], list[str]]:
    """A compose file with the agents and what they need, the names a person fills in, and the names of the secrets that are made up there."""
    given, services, made, volumes = {}, {}, [], {volume: {}}
    many = len([1 for agent in agents for _ in agent.requires]) != len({name for agent in agents for name in agent.requires})
    for agent in agents:
        for need in agent.requires.values():
            name = f"{agent.id}-{need.name}" if many or need.name == "agent" else need.name
            secret = f"{name.upper().replace('-', '_')}_SECRET"
            made.append(secret)
            escaped = replace(need, environment={k: v.replace("$", "$$") for k, v in need.environment.items()}, gives={k: v.replace("$", "$$") for k, v in need.gives.items()})
            given |= {agent.key_for(k): filled(v, name, need.port, f"${{{secret}:?}}") for k, v in escaped.gives.items()}
            services[name] = {
                "image": need.image, "restart": "unless-stopped",
                **({"command": [filled(word.replace("$", "$$"), "127.0.0.1", need.port, f"${{{secret}:?}}") for word in need.command]} if need.command else {}),
                "environment": {k: filled(v, "127.0.0.1", need.port, f"${{{secret}:?}}") for k, v in escaped.environment.items()},
                **({"volumes": [f"{name}:{need.data}"]} if need.data else {}),
                **({"healthcheck": {"test": ["CMD", *(word.replace("$", "$$") for word in need.ready)], "interval": "3s", "timeout": "5s", "retries": 40}} if need.ready else {}),
            }
            volumes |= {name: {}} if need.data else {}
    typed = [name for name in names if name not in given]
    ours = {
        "image": tag, "restart": "unless-stopped", "ports": [f"127.0.0.1:{port}:8790"], "volumes": [f"{volume}:/data"],
        "environment": {"DOCK_TOKEN": "${DOCK_TOKEN:?}", "DOCK_SETUP": "1", **{name: f"${{{name}:?}}" for name in typed}, **given},
        "depends_on": {name: {"condition": "service_healthy" if "healthcheck" in one else "service_started"} for name, one in services.items()},
    }
    text = yaml.safe_dump({"name": volume, "services": {"agent": ours, **services}, "volumes": {name: None for name in volumes}}, sort_keys=False, width=1000)
    return text.replace(": null\n", ":\n"), typed, made
