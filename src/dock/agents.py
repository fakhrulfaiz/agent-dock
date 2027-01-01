"""Agent folders: agent.yaml, and what can be said about an agent without starting it."""

from __future__ import annotations

import contextlib
import json
import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

import yaml

from dock import attachments, checks, connections, data as data_of, fence, forms, judge, keys, limits, needs, pages, sandbox, swaps, team, variables, waiting
from dock.config import allowed_variable, words
from dock import files as agent_files
from dock.files import TEST_FILES, TESTS, leads_out, made_by_tool
from dock.kinds import DEFAULT, KINDS, Kind
from dock.prices import prices
from dock.servers import OWN_SCREEN, Server, Tool, check_address as check_server_address
from dock.servers import read as read_servers
from dock.web import Serve
from dock.web import read as read_serve

ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
SKIPPED = {"__pycache__", "node_modules"}  # and those with a dot in front, and what a tool marks as its own
DEFAULT_MEMDOCK_URL = "http://127.0.0.1:8765"


@dataclass
class Agent:
    id: str
    directory: Path
    name: str
    description: str = ""
    framework: str = DEFAULT
    entry: str = ""
    input: str | None = None
    output: str | None = None
    model: str | None = None
    models: list[str] = field(default_factory=list)
    env: list[str] = field(default_factory=list)
    other_keys: dict[str, str] = field(default_factory=dict)  # the variables of env that get a key with another name
    connection: connections.Connection | None = None  # its model is asked through agent-dock
    swap: swaps.Swap | None = None  # other models answer than those in its code
    code_model: str | None = None  # with a swap: `model` of agent.yaml, which its code gets
    program: str | None = None
    folder: str | None = None
    account: str | None = None
    asks: str | None = None
    url: str | None = None  # where it runs, when that is somewhere else
    token: str | None = None  # the name of the variable with its token there
    command: str | None = None
    build: str | None = None
    mcp: list[Server] = field(default_factory=list)  # servers with tools for it
    agents: list[team.Mate] = field(default_factory=list)  # other agents it may ask
    runs_in: str | None = None  # dock.fence.PLACE, or one of dock.sandbox.PLACES; None is this computer
    network: list[str] | None = None  # the addresses it may reach; None is all of the internet in a sandbox, and nothing listed behind a fence
    there: str | None = None  # the folder of agent-dock in its sandbox, once that is ready; never from agent.yaml
    limits: limits.Limits = limits.Limits()
    judge: judge.Judge | None = None  # the model that judges replies for tests and for its check; None when it has none
    check: checks.Check | None = None  # of each answer before anybody gets it
    serve: Serve | None = None  # its web server, which only a person starts
    takes: dict | None = None  # JSON Schemas of what goes in and comes out, see dock.forms; None is text
    returns: dict | None = None
    accepts: list[str] = field(default_factory=list)  # types of files, see dock.attachments
    record: bool = False  # what goes in and out of its steps, models and tools is kept with its runs, unless agent.yaml says no
    memory: bool = False  # persistent cross-conversation memory store (Data -> Memory)
    memory_backend: str = ""  # "" | "sqlite" | "memdock"
    memory_url: str = ""  # memdock server URL when memory_backend == "memdock"
    memory_namespace: str = ""  # memdock namespace (defaults to agent.id)
    memory_token: str = ""  # optional env variable name holding memdock Bearer token
    shows: pages.Shows = pages.Shows()  # what a page may see beside the reply
    page_state: dict | None = None  # the fields of the state that a page may change, as a JSON Schema
    page_tools: dict[str, Tool] = field(default_factory=dict)  # tools that a page carries out
    problem: str | None = None  # agent.yaml itself is wrong
    # Only for a coding agent that changes a copy of another agent (dock.helper), never from agent.yaml.
    packages: Path | None = None  # the folder of the agent whose packages it uses, for a copy (dock.trials)
    counted_as: str = ""  # whose tokens it uses, when they are not those of the agent `id`
    keys_of: str = ""  # whose own values of variables it gets, when those are not of `counted_as` or `id`
    rules: str = ""  # said before the first message of a conversation
    edits: bool = False  # it may change files in its folder without asking, as nothing there counts until it is saved
    values: dict[str, str] = field(default_factory=dict)  # plain ones, used until a person gives another
    optional: list[str] = field(default_factory=list)  # names of env that it works without
    requires: dict[str, needs.Need] = field(default_factory=dict)  # what runs beside it, such as a database
    setup: str | None = None  # a command that makes its tables, each time before they are used
    data: data_of.Data | None = None  # what it answers from
    trimmed: bool = False  # it starts without the person's own skills, plugins and connected tools
    decides: bool = False  # it goes on without asking for ordinary work
    boxed: bool = False  # and behind a fence, where every command may run, as it changes only the copy
    agents_dir: Path | None = None  # where the agents are, which its commands need not read

    @property
    def code(self) -> Path:
        """The folder with its code: `directory`, or the one it is linked to, see dock.linked."""
        return agent_files.code_of(self.directory)

    @property
    def linked(self) -> bool:
        return self.code != self.directory

    @property
    def fenced(self) -> bool:
        """It runs on this computer, behind dock.fence."""
        return self.runs_in == fence.PLACE

    @property
    def in_sandbox(self) -> bool:
        return self.runs_in in sandbox.PLACES

    @property
    def walls(self) -> fence.Walls:
        walls = fence.Walls.of(self.code, self.id, self.network)
        return replace(walls, data=walls.directory / "box") if self.boxed or self.edits else walls  # not that of the agent it changes

    @property
    def kind(self) -> Kind:
        return KINDS[self.framework]

    @property
    def icon(self) -> str:
        if self.program or self.framework not in KINDS:
            return self.program or ""
        return self.kind.logo(self) if self.kind.logo else self.kind.icon

    @property
    def budget(self) -> limits.Budget:
        return limits.book.budget(self.counted_as or self.id, self.limits.effective(), self.name)

    @property
    def warning(self) -> str | None:
        """A limit that is reached, or nearly, or that cannot be checked."""
        said = self.budget.warning()
        if said is None and self.limits.effective().money and self.model and self.kind.code and prices.of(self.model) is None:
            said = limits.NO_PRICE.format(model=self.model, name=self.name, so="cannot be checked" if self.connection else "has no effect")
        return said

    @property
    def memory_setting(self) -> bool | str | dict[str, str]:
        """The `memory` value as written in agent.yaml and returned to Settings."""
        if not self.memory:
            return False
        if self.memory_backend != "memdock":
            return True
        url = self.memory_url or DEFAULT_MEMDOCK_URL
        ns = self.memory_namespace or self.id
        if url == DEFAULT_MEMDOCK_URL and ns == self.id and not self.memory_token:
            return "memdock"
        out: dict[str, str] = {"backend": "memdock", "url": url}
        if ns != self.id:
            out["namespace"] = ns
        if self.memory_token:
            out["token"] = self.memory_token
        return out

    @property
    def servers(self) -> list[Server]:
        """Its MCP servers, plus screen and memdock when enabled. A server of that name in agent.yaml takes its place."""
        extra: list[Server] = []
        if self.runs_in == "desktop" and all(s.name != OWN_SCREEN.name for s in self.mcp):
            extra.append(OWN_SCREEN)
        if self.memory_backend == "memdock" and all(s.name != "memdock" for s in self.mcp):
            base = (self.memory_url or DEFAULT_MEMDOCK_URL).rstrip("/")
            extra.append(Server("memdock", url=f"{base}/mcp", token=self.memory_token, all_tools=True))
        return [*self.mcp, *extra]

    def value_of(self, key: str) -> str | None:
        """What it gets for a variable of env: the value that is for it only, else the shared one."""
        owner = self.keys_of or self.counted_as or self.id
        for variable in self.variables_for(key) if self.requires else ():
            if (value := needs.book.value(owner, self.requires, variable)) is not None:
                return value
        given = next((self.values[v] for v in self.variables_for(key) if v in self.values), None) if self.values else None
        return keys.keys.own(owner, key) or keys.value(key) or given

    def without(self) -> dict[str, str]:
        """The variables that need no value: those of `optional`, and plain ones for which the code has something itself."""
        given = {name for need in self.requires.values() for name in need.gives}  # such as a database at localhost, which is not there
        code = variables.defaults(self.code, self.fingerprint()) if self.framework in KINDS and self.kind.code else {}
        return {name: value for name, value in (dict.fromkeys(self.optional, "") | code).items() if name not in given}

    def unfilled(self) -> list[str]:
        """The variables of env that still need a value."""
        empty = [name for name in self.env if not self.value_of(self.key_for(name))]
        return [name for name in empty if name not in free] if empty and (free := self.without()) else empty

    def missing(self) -> list[str]:
        """The keys it needs and does not have, by their names in dock.keys."""
        theirs = {name for server in self.mcp for name in server.variables}  # MCP servers get shared values only
        if self.memory_token:
            theirs.add(self.memory_token)
        own, wanted = set(map(self.key_for, self.env)) - theirs, set(map(self.key_for, self.unfilled()))
        return [v for v in self.variables if (v in wanted if v in own else not (self.value_of(v) if self.swap and v in self.swap.keys else keys.value(v)))]

    def missing_variable(self) -> str | None:
        return next(iter(self.missing()), None)

    def needs(self) -> str | None:
        """One sentence for a person, when it cannot start for want of values."""
        missing = self.missing()
        return f"{self.name} needs {', '.join(missing)}" if missing else None

    def key_for(self, variable: str) -> str:
        return self.other_keys.get(variable, variable)

    @property
    def variables(self) -> list[str]:
        """The keys it needs, by their names in dock.keys, those of its MCP servers too."""
        return list(dict.fromkeys((*map(self.key_for, self.env), *([self.connection.key] if self.connection else []), *(self.swap.keys if self.swap else []), *(v for s in self.mcp for v in s.variables), *([sandbox.KEY] if self.in_sandbox else []))))

    def variables_for(self, key: str) -> list[str]:
        """Where its libraries find this key, or what stands in for it."""
        return [v for v in self.env if self.key_for(v) == key] + ([self.connection.variable] if self.connection and self.connection.key == key else [])

    @property
    def given(self) -> list[str]:
        """The variables with something secret that its process gets."""
        return [*self.env, *([self.connection.variable] if self.connection else self.swap.held if self.swap else [])]

    def choosing(self, model: str | None) -> Agent:
        """As it is for a conversation in which a person chose this model. Its processes are others when it has a swap."""
        if model is None or self.swap is None or model == self.model:
            return self
        return replace(self, swap=self.swap.only(model), model=model)

    def offers(self, model: str) -> bool:
        """Whether a caller may choose it. When the agent's program knows its models, that says no to a wrong one itself."""
        return model == self.model or model in self.models or (self.kind.own_models and not self.models)

    def fingerprint(self) -> str:
        """Changes when the agent's code changes."""
        newest, count = 0, 0
        if self.framework in KINDS and not self.kind.code:  # what changes in its folder is its work
            try:
                return f"{os.stat(self.directory / 'agent.yaml').st_mtime_ns}:1"
            except OSError:
                return "0:0"
        code = self.kind.sources if self.framework in KINDS else (".yaml",)
        apart = (TEST_FILES, *(self.kind.apart if self.framework in KINDS else ()))
        top = self.code
        if top != self.directory:
            with contextlib.suppress(OSError):
                newest, count = os.stat(self.directory / "agent.yaml").st_mtime_ns, 1
        for root, directories, files in os.walk(top):
            directories[:] = [d for d in directories if (d not in apart or root != str(top)) and d not in SKIPPED and d[0] != "." and not made_by_tool(os.path.join(root, d)) and not leads_out(os.path.join(root, d))]
            for name in files:
                if not name.endswith(code) or (name == TESTS or name == "agent.yaml" and top != self.directory) and root == str(top):
                    continue
                try:
                    newest = max(newest, os.stat(os.path.join(root, name)).st_mtime_ns)
                    count += 1
                except OSError:
                    pass
        return f"{newest}:{count}"


def leaves_its_place(agent: Agent, copy: Agent) -> str | None:
    """A fence or a sandbox is there for code that nobody knows. So only a person takes an agent out of it, never a coding agent that repairs its code."""
    if not agent.runs_in or copy.runs_in == agent.runs_in:
        return None
    return f"The change takes the agent out of its {agent.runs_in}. Put `runs_in: {agent.runs_in}` back into agent.yaml: only the person may remove it, under Settings"


def load_agent(agents_dir: Path, agent_id: str) -> Agent | None:
    if not ID_PATTERN.fullmatch(agent_id):
        return None
    directory = agents_dir / agent_id
    if not (directory / "agent.yaml").is_file():
        return None
    agent = Agent(id=agent_id, directory=directory, name=agent_id)
    try:
        data = yaml.safe_load((directory / "agent.yaml").read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("agent.yaml must be a list of settings")
        if agent.linked and not agent.code.is_dir():
            raise ValueError(agent_files.GONE.format(agent.code))
        for key in ("name", "description", "framework", "entry", "input", "output", "model", "program", "folder", "account", "asks", "command", "build", "runs_in", "url", "token", "setup"):
            if data.get(key) is not None:
                if not isinstance(data[key], str):
                    raise ValueError(f"{key} in agent.yaml must be text")
                setattr(agent, key, data[key])
        for key in ("models", "env", "optional"):
            value = data.get(key) or []
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError(f"{key} in agent.yaml must be a list of names")
            setattr(agent, key, value)
        if agent.framework not in KINDS:
            raise ValueError(f"Framework '{agent.framework}' is not supported (use {' or '.join(KINDS)})")
        if agent.runs_in and agent.runs_in != fence.PLACE and not agent.in_sandbox:
            raise ValueError(f"runs_in in agent.yaml must be {', '.join((fence.PLACE, *sandbox.PLACES))}, or left out for this computer")
        if agent.linked and (agent.runs_in or not agent.kind.code):
            raise ValueError("An agent whose code stays in its folder runs on this computer, without a fence. Copy its files into agent-dock first")
        agent.network = sandbox.read_network(data.get("network"))
        if agent.network is not None and not agent.runs_in:
            raise ValueError("network in agent.yaml needs runs_in: on this computer an agent can reach whatever you can")
        agent.mcp = read_servers(data.get("mcp"))
        if agent.fenced:  # a program of the agent's folder could be changed by the agent
            agent.mcp = [replace(server, fenced=agent.walls) if server.command else server for server in agent.mcp]
        agent.agents = team.read(data.get("agents"), agent_id)
        if agent.agents and any(server.name == team.TEAM.name for server in agent.mcp):
            raise ValueError("An MCP server cannot be called agents beside other agents. Give it another name")
        agent.limits = limits.read(data.get("limits"))
        agent.takes, agent.returns = forms.read(data.get("takes"), "takes"), forms.read(data.get("returns"), "returns")
        if (agent.takes or agent.returns) and not agent.kind.code:
            raise ValueError(f"{agent.kind.name}: this kind of agent takes and returns text. Remove takes and returns")
        agent.accepts = attachments.read(data.get("accepts"))
        if not isinstance(data.get("record"), bool | None):
            raise ValueError("record in agent.yaml must be true or false")
        agent.record = agent.kind.code and data.get("record") is not False
        mem_raw = data.get("memory")
        if mem_raw is None or mem_raw is False:
            agent.memory = False
            agent.memory_backend = ""
        elif mem_raw is True or mem_raw == "sqlite":
            agent.memory = True
            agent.memory_backend = "sqlite"
        elif mem_raw == "memdock":
            agent.memory = True
            agent.memory_backend = "memdock"
            agent.memory_url = DEFAULT_MEMDOCK_URL
            agent.memory_namespace = agent_id
        elif isinstance(mem_raw, dict):
            backend = str(mem_raw.get("backend") or "memdock").strip().lower()
            if backend == "sqlite":
                agent.memory = True
                agent.memory_backend = "sqlite"
            elif backend == "memdock":
                unknown = set(map(str, mem_raw)) - {"backend", "url", "namespace", "token"}
                if unknown:
                    raise ValueError(f"memory in agent.yaml has the unknown setting '{sorted(unknown)[0][:50]}'")
                url = str(mem_raw.get("url") or DEFAULT_MEMDOCK_URL).strip()
                token = str(mem_raw.get("token") or "").strip()
                ns = str(mem_raw.get("namespace") or agent_id).strip() or agent_id
                check_server_address("memory (memdock)", url, token)
                agent.memory = True
                agent.memory_backend = "memdock"
                agent.memory_url = url.rstrip("/")
                agent.memory_namespace = ns
                agent.memory_token = token
            else:
                raise ValueError("memory backend in agent.yaml must be sqlite or memdock")
        else:
            raise ValueError("memory in agent.yaml must be true, false, 'memdock', or a memdock config")
        if data.get("record") and not agent.kind.code:
            raise ValueError("What this kind of agent tells of its steps is always kept. Remove record")
        agent.shows, agent.page_tools = pages.read(data.get("shows")), pages.read_tools(data.get("page_tools"))
        if agent.shows.state and not agent.kind.state:
            raise ValueError(f"{agent.kind.name} has no state with fields to show. Remove state under shows in agent.yaml")
        agent.page_state = forms.read(data.get("page_state"), "page_state")
        if agent.page_state:
            if not agent.kind.state:
                raise ValueError(f"{agent.kind.name} has no state that a page could change. Remove page_state in agent.yaml")
            agent.shows = replace(agent.shows, state=tuple(dict.fromkeys((*agent.shows.state, *forms.names(agent.page_state)))))  # a page keeps only what it is shown
        if data.get("connection") is not None and not agent.kind.connects:  # before it asks to install or sign in
            raise ValueError("This kind of agent cannot have a connection. It uses its own sign-in, or a key in env")
        agent.serve = read_serve(data.get("serve"))
        if agent.serve and agent.serve.command and (not agent.kind.code or agent.in_sandbox):
            raise ValueError("a command under serve in agent.yaml works for an agent with code that runs on this computer")
        if agent.serve and agent.serve.pages:
            if agent.runs_in:
                raise ValueError("pages under serve in agent.yaml work for an agent that runs on this computer, without a fence")
            agent.optional = [*agent.optional, *(name for name in agent.serve.pages.env if name not in agent.env)]  # the agent itself works without them
        agent.requires = needs.read(data.get("needs"))
        if (agent.requires or agent.setup) and (not agent.kind.code or agent.runs_in):
            raise ValueError("needs and setup in agent.yaml work for an agent with code that runs on this computer, without a fence")
        if agent.setup and not words(agent.setup):
            raise ValueError("setup in agent.yaml must be a command")
        agent.data = data_of.read(data.get("data"))
        if agent.data and agent.data.load and (not agent.kind.code or agent.runs_in):
            raise ValueError("load under data in agent.yaml works for an agent with code that runs on this computer, without a fence")
        agent.kind.check(agent)
        if agent.token and not any(one.split("=", 1)[0] == agent.token for one in agent.env):
            agent.env = [*agent.env, agent.token]
        agent.values = variables.read_values(data.get("values"))
        listed = {one.split("=", 1)[0] for one in agent.env}
        agent.env = [*agent.env, *(name for name in dict.fromkeys((*agent.values, *agent.optional)) if name not in listed)]
        listed = {one.split("=", 1)[0] for one in agent.env}
        agent.env = [*agent.env, *dict.fromkeys(name for need in agent.requires.values() for name in need.gives if name not in listed)]
        for one in agent.env:
            if not all(map(allowed_variable, one.split("=", 1))):
                raise ValueError(f"'{one}' cannot be listed in env")
        agent.other_keys = dict(one.split("=", 1) for one in agent.env if "=" in one)
        agent.env = list(dict.fromkeys(one.split("=", 1)[0] for one in agent.env))
        if (wanted := data.get("connection")) is not None:
            if not isinstance(wanted, str):
                raise ValueError("connection in agent.yaml must be text")
            connection = connections.read(wanted)
            if connection.variable in agent.env:
                raise ValueError(f"{connection.variable} comes from the connection. Remove it from env")
            agent.connection = connection
        if (swap := swaps.read(data.get("swap"))) is not None:
            if not agent.kind.connects:
                raise ValueError("This kind of agent cannot have another model by swap. It chooses its models itself")
            if agent.connection:
                raise ValueError("swap in agent.yaml keeps the keys here too. Remove connection")
            for one in agent.models:
                swaps.target(one)
            held = tuple(name for name in agent.env if swaps.is_key(name))
            agent.env = [name for name in agent.env if name not in held]
            agent.swap, agent.code_model = replace(swap, held=held), agent.model
            agent.model = str(swap.every) if swap.every else agent.model
            if swap.every and (usual := swaps.IN_CODE.get(agent.framework)):  # whatever the code names, the swap answers
                agent.values = {name: usual for name in agent.env if swaps.names_model(name)} | agent.values
        agent.check = checks.read(data.get("check"))
        if data.get("judge") is not None and not agent.kind.code and not agent.check:
            raise ValueError("This kind of agent has no tests, and no check. Remove judge")
        agent.judge = judge.read(data.get("judge"), agent.connection, agent.model)
        checks.fits(agent)
    except (OSError, ValueError, yaml.YAMLError) as error:
        agent.problem = str(error).splitlines()[0]
    return agent


def list_agents(agents_dir: Path) -> list[Agent]:
    if not agents_dir.is_dir():
        return []
    found = (load_agent(agents_dir, p.name) for p in sorted(agents_dir.iterdir()) if p.is_dir())
    return [a for a in found if a is not None]


def remember_load(state_dir: Path, agent: Agent, problem: str | None) -> None:
    """Keeps the result of loading the agent, so the list can show it without starting the agent."""
    record = {"fingerprint": agent.fingerprint(), "problem": problem}
    (state_dir / f"{agent.id}.load.json").write_text(json.dumps(record), encoding="utf-8")


def known_problem(state_dir: Path, agent: Agent) -> str | None:
    try:
        record = json.loads((state_dir / f"{agent.id}.load.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record["problem"] if record.get("fingerprint") == agent.fingerprint() else None


def status_of(state_dir: Path, agent: Agent) -> tuple[str, str | None]:
    if agent.problem:
        return "failed", agent.problem
    if held := waiting.held(state_dir, agent.id):
        return "new", held["problem"] or None
    if needs := agent.needs():
        return "needs_key", needs
    if agent.fenced and (problem := fence.unavailable()):
        return "failed", f"{agent.name} cannot start: {problem}"
    if problem := known_problem(state_dir, agent):
        return "failed", problem
    return "ready", None
