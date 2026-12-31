"""Coding agents: programs on this computer that speak the Agent Client Protocol. See docs/design/coding-agents.md."""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dock import fence, starters, system
from dock.config import allowed_variable, state_dir
from dock.files import FileProblem
from dock.kinds import trimming
from dock.kinds.kind import Kind, Setting, Starter
from dock.limits import Limits

# Where these programs keep their settings and sign-ins, when it is not the usual place.
PLACES = ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "CLAUDE_CONFIG_DIR", "CODEX_HOME")


@dataclass(frozen=True)
class Program:
    name: str
    command: tuple[str, ...]
    needs: tuple[tuple[str, str], ...]  # (program, how to install it)
    login: str  # the command that signs in
    # Its mode that asks the person before it changes files or runs commands. None: it has no such thing.
    mode: str | None
    env: dict[str, str] = field(default_factory=dict)
    # The same, when it may change files in its folder without asking: another mode, or other variables.
    editing_mode: str | None = None
    editing: dict[str, str] | None = None
    one_model: dict[str, str] = field(default_factory=dict)  # keeps it to the model of agent.yaml, when it would ask a dearer one by itself
    always: dict[str, str] = field(default_factory=dict)  # its environment in every case
    trusting: tuple[str, ...] = ()  # and to do so in a folder it was never told to trust; only for a copy, which has no settings of the program
    trim: Callable[[Path, Path], trimming.Trimmed] | None = None  # starts it without what the person added to it
    judging: str | None = None  # its mode that judges each action itself and asks only about some, for Ask with "Decides itself"
    walls: Callable[[Path, list[Path]], dict] | None = None  # the same, but walls of its own around its commands, as `_meta` of a session
    packages: tuple[str, ...] = ()  # of npm, with their exact versions
    scripts: tuple[str, ...] = ()  # those that have to run something when they are installed
    key: str = ""  # the variable of its API key, when that is all it needs
    key_page: str = ""  # where one gets it
    account: str = ""  # the program one signs in to, when it has another name
    # Where its sign-in is, for people with several accounts: the variable that names the folder, the usual folder, and the file it has once signed in.
    place: tuple[str, str, str] | None = None
    then: str = ""  # what to do after `login` has started
    mcp: bool = True  # it uses the MCP servers it is told about
    login_with: tuple[str, ...] = ()  # the same as `login`, by a part of `packages`, for people without the program itself
    # Behind a fence it gets a home of its own, and of the person's only the file of its sign-in: (where it is, where it is in that home).
    signin: tuple[str, str] = ("", "")
    home_variables: tuple[tuple[str, str], ...] = ()  # that name folders in that home
    boxes: Callable[[object], list[str] | None] | None = None  # it cannot judge, so for Ask it goes behind a fence; the sites it needs, None when they are not known

    @property
    def asks(self) -> bool:
        return self.mode is not None


# OpenCode allows everything unless told otherwise. Set for its agent too, as rules in a project would come before ours.
RULES = [
    {"action": "*", "resource": "*", "effect": "ask"},
    *({"action": action, "resource": "*", "effect": "allow"} for action in ("read", "glob", "grep", "skill")),
    {"action": "read", "resource": "*.env", "effect": "ask"}, {"action": "read", "resource": "*.env.*", "effect": "ask"},
    {"action": "external_directory", "resource": "*", "effect": "ask"},
    # Tools that agent-dock gives it: agent-dock asks about those itself. OpenCode uses them through `execute`, where each tool keeps its own rule.
    {"action": "execute", "resource": "*", "effect": "allow"}, {"action": "agent-dock_*", "resource": "*", "effect": "allow"},
    {"action": "question", "resource": "*", "effect": "deny"},  # it asks in its reply instead
]


def opencode(rules: list[dict]) -> dict[str, str]:
    return {"OPENCODE_CONFIG_CONTENT": json.dumps({"permissions": rules, "agents": {"build": {"permissions": rules}}})}


# Where OpenCode finds the providers it calls by these names.
PROVIDERS = {
    "anthropic": ("api.anthropic.com",), "deepseek": ("api.deepseek.com",), "google": ("generativelanguage.googleapis.com",), "groq": ("api.groq.com",),
    "mistral": ("api.mistral.ai",), "moonshotai": ("api.moonshot.ai",), "openai": ("api.openai.com", "auth.openai.com", "chatgpt.com"), "opencode": ("opencode.ai",),
    "openrouter": ("openrouter.ai",), "xai": ("api.x.ai",), "zai": ("api.z.ai",),
}
READS = ("github.com", "api.github.com", "raw.githubusercontent.com", "codeload.github.com")  # the repository an agent came from


def opencode_sites(own) -> list[str] | None:
    """The sites OpenCode needs to change an agent: its models, packages, and pages to read. None when a provider of the person is not known here."""
    from dock import knowledge

    home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "opencode/auth.json"
    try:
        names = set(json.loads(trimming.text_of(home) or "{}"))
    except ValueError:
        return None
    if own is not None:
        names |= {one.split("=", 1)[0].removesuffix("_API_KEY").lower() for one in own.env}
    # An address in its settings is that of a provider, as it starts with nothing else of them.
    settings = [trimming.text_of(trimming.opencode_home() / name) for name in ("config.json", "opencode.json", "opencode.jsonc")]
    written = [urlsplit(one) for text in settings for one in re.findall(r'"(?:baseURL|url)"\s*:\s*"(https?://[^"\s]+)"', text)]
    if not written and not names <= PROVIDERS.keys():
        return None
    sites = ["opencode.ai", "*.opencode.ai", "models.dev", *READS, *fence.REGISTRIES, *(urlsplit(one).hostname for one in knowledge.sources().values())]
    sites += [site for name in sorted(names & PROVIDERS.keys()) for site in PROVIDERS[name]]
    sites += [f"{one.hostname}:{one.port}" if one.port else one.hostname for one in written if one.hostname]
    return list(dict.fromkeys(sites))


OPENCODE = opencode(RULES)
EDITING = opencode([RULES[0], {"action": "edit", "resource": "*", "effect": "allow"}, *RULES[1:]])  # outside its folder it still asks
PI = "npm install -g @earendil-works/pi-coding-agent"
# What Claude still asks about in a mode that decides much by itself.
CLAUDE_ASKS = ["Bash(sudo:*)", "Bash(git push:*)", "Bash(npm publish:*)", "Bash(uv publish:*)", "Bash(docker push:*)", "Bash(gh:*)",
               "Read(~/.ssh/**)", "Read(~/.aws/**)", "Read(~/.gnupg/**)", "Read(**/.env)", "Read(**/.env.local)"]
# Where keys and sign-ins are, below the home folder. Its commands must not read them.
SECRET_PLACES = (".ssh", ".aws", ".azure", ".gnupg", ".netrc", ".npmrc", ".pypirc", ".git-credentials", ".docker", ".kube", ".config/agent-dock",
                 ".config/gh", ".claude/.credentials.json", ".codex/auth.json", ".gemini/oauth_creds.json", ".gemini/antigravity-cli/antigravity-oauth-token-unified", ".pi/agent/auth.json")


def claude_walls(scratch: Path, hidden: list[Path]) -> dict:
    """The sandbox of Claude Code itself: a command in it writes only the copy and `scratch`, and needs no question. Where this computer cannot
    make one (Windows, or without bubblewrap and socat), it goes on without, and asks as before."""
    return {"claudeCode": {"options": {
        "settings": {"permissions": {"ask": CLAUDE_ASKS}},
        "sandbox": {
            "enabled": True, "failIfUnavailable": False, "autoAllowBashIfSandboxed": True,
            "filesystem": {"allowWrite": [str(scratch)], "denyRead": [*(str(Path.home() / one) for one in SECRET_PLACES), *map(str, hidden)]},
            "network": {"allowedDomains": list(fence.REGISTRIES)},
        },
    }}}


def merged(one: dict | None, other: dict) -> dict:
    """Both, level by level."""
    found = dict(one or {})
    for name, value in other.items():
        found[name] = merged(found.get(name), value) if isinstance(value, dict) else value
    return found
PROGRAMS = {
    "opencode": Program("OpenCode", ("opencode", "acp"), (("opencode", "curl -fsSL https://opencode.ai/install | bash"),), "opencode auth login", "build", OPENCODE, editing=EDITING, trim=trimming.opencode, boxes=opencode_sites,
                        packages=("@opencode/cli@2.2.6",), scripts=("@opencode/cli",),
                        signin=("opencode/auth.json", ".local/share/opencode/auth.json")),
    "codex": Program("Codex", ("codex-acp",), (("codex-acp", "npm install -g @agentclientprotocol/codex-acp"),), "codex login", "read-only", editing_mode="workspace-write", judging="agent", trim=trimming.codex, place=("CODEX_HOME", ".codex", "auth.json"),
                     packages=("@agentclientprotocol/codex-acp@2.16.1",), signin=("auth.json", ".codex/auth.json"), home_variables=(("CODEX_HOME", ".codex"),)),
    "claude": Program("Claude Agent", ("claude-agent-acp",), (("claude-agent-acp", "npm install -g @agentclientprotocol/claude-agent-acp"),), "claude auth login", "default", editing_mode="acceptEdits", judging="auto", walls=claude_walls, trim=trimming.claude, place=("CLAUDE_CONFIG_DIR", ".claude", ".credentials.json"),
                      packages=("@agentclientprotocol/claude-agent-acp@0.119.1",), key="ANTHROPIC_API_KEY", key_page="https://platform.claude.com/settings/keys", account="Claude Code", login_with=("claude-agent-acp", "--cli", "auth", "login"),
                      one_model={"CLAUDE_CODE_DISABLE_ADVISOR_TOOL": "1"},
                      # A run ends with the reply. What a subagent did in the background after it would reach nobody.
                      always={"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"},
                      signin=(".credentials.json", ".claude/.credentials.json"), home_variables=(("CLAUDE_CONFIG_DIR", ".claude"),)),
    "antigravity": Program("Antigravity CLI", ("agy", "acp"), (("agy", "curl -fsSL https://antigravity.google/cli/install.sh | bash"),), "agy login", "default",
                           editing_mode="accept-edits", judging="auto", trim=trimming.antigravity,
                           key="GEMINI_API_KEY", key_page="https://aistudio.google.com/apikey",
                           signin=("antigravity-oauth-token-unified", ".gemini/antigravity-cli/antigravity-oauth-token-unified")),
    "pi": Program("Pi", ("pi-acp",), (("pi", PI), ("pi-acp", "npm install -g pi-acp")), "pi", None,
                  packages=("@earendil-works/pi-coding-agent@1.11.0", "pi-acp@0.0.36"), mcp=False, then="and type /login",
                  signin=("auth.json", ".pi/agent/auth.json")),
}


def home(key: str) -> Path:
    """Where dock.programs puts it when a person installs it on the page."""
    place = os.environ.get("DOCK_PROGRAMS_DIR")  # an image has them outside the state folder
    return (Path(place) if place else state_dir() / "programs") / key


def bin_of(key: str) -> Path:
    return home(key) / "node_modules" / ".bin"


def found(name: str, key: str) -> str | None:
    """A program the person installed comes before the one of agent-dock."""
    return shutil.which(name) or shutil.which(name, path=str(bin_of(key)))


def missing(program: Program) -> list[str]:
    key = next(k for k, p in PROGRAMS.items() if p is program)
    return [name for name, _ in program.needs if found(name, key) is None]


def sign_in(key: str) -> str:
    """The command that signs in, as it works in a terminal. Empty when only a key does."""
    program = PROGRAMS[key]
    if not program.login:
        return ""
    name, *rest = program.login.split()
    if program.login_with and found(name, key) is None and found(program.login_with[0], key):
        name, *rest = program.login_with
    where = found(name, key)
    here = where if where and shutil.which(name) is None else name
    return " ".join([f'"{here}"' if " " in here else here, *rest, *([program.then] if program.then else [])])


def login_command(key: str) -> list[str] | None:
    """What signs in, to start it from here. None: it is not on this computer."""
    program = PROGRAMS[key]
    for name, *rest in filter(None, (program.login.split(), program.login_with)):
        if where := found(name, key):
            return [where, *rest]
    return None


ACCOUNT = re.compile(r"[a-z0-9][a-z0-9-]{0,30}")


def account_folder(program: Program, account: str | None) -> Path:
    """Each account but the usual one has a folder next to the usual one. The program itself fills it; we only look whether it is there."""
    variable, usual, _ = program.place
    if account:
        return Path.home() / f"{usual}-{account}"
    return Path(os.environ.get(variable) or Path.home() / usual)


def signed_in(program: Program, account: str | None = None) -> bool:
    return (account_folder(program, account) / program.place[2]).is_file()


def accounts(program: Program) -> list[str]:
    """Those a person signed in to, besides the usual one."""
    if program.place is None:
        return []
    start = f"{program.place[1]}-"
    names = [path.name.removeprefix(start) for path in Path.home().glob(f"{start}*")]
    return sorted(name for name in names if ACCOUNT.fullmatch(name) and signed_in(program, name))


def sign_in_as(key: str, account: str) -> str:
    """The command that signs in to another account, for a terminal."""
    program = PROGRAMS[key]
    return system.with_folder(program.place[0], str(account_folder(program, account)), sign_in(key))


def how_to_sign_in(key: str, account: str | None = None) -> str:
    program = PROGRAMS[key]
    if account:
        return f"press Sign in on the page of agent-dock, or run {sign_in_as(key, account)} in a terminal"
    by_key = f"set {program.key} under Keys and list it in Key variables" if program.key else ""
    by_page = "press Sign in on the page of agent-dock" if program.place else ""
    by_command = f"run {sign_in(key)} in a terminal" if program.login else ""
    return ", or ".join(filter(None, (by_page, by_key, by_command)))


def own_account(agent) -> dict | None:
    """The account of the person it uses, and whether somebody signed in to it. An agent with a key, or with variables of its own, may not need one."""
    program = PROGRAMS.get(agent.program or "")
    if agent.in_sandbox or program is None or program.place is None or (agent.env and not agent.account) or (agent.account and not ACCOUNT.fullmatch(agent.account)):
        return None
    return {"program": agent.program, "account": agent.account or "", "signed_in": signed_in(program, agent.account)}


def folder_of(agent) -> Path:
    if agent.folder is None:
        return agent.directory / "work"
    return (agent.directory / Path(agent.folder).expanduser()).resolve()


def check_folder(agent) -> None:
    """Whether it may work there."""
    folder, own, agents, state = folder_of(agent), agent.directory.resolve(), agent.directory.parent.resolve(), state_dir()
    if agent.folder is not None:
        if not folder.is_dir():
            raise ValueError(f"There is no folder {folder}")
        inside_own = folder != own and folder.is_relative_to(own)
        if any(one.is_relative_to(folder) for one in (agents, state)) or folder.is_relative_to(state) or (
            folder.is_relative_to(agents) and not inside_own
        ):
            raise ValueError("folder in agent.yaml holds agents or saved conversations of agent-dock. Choose another one")
    if agent.fenced:
        # The agent can write its own folder, so a link there must not say what else it gets.
        if Path(os.path.abspath(own / (agent.folder or "work"))).is_relative_to(own) and not folder.is_relative_to(own):
            raise ValueError("The folder it works in is a link that leads out of the agent's folder, which a fenced agent does not follow")
        if Path.home().resolve().is_relative_to(folder):
            raise ValueError("folder in agent.yaml holds your home folder, so a fence would protect nothing. Choose another one")


COMMANDS = "commands"  # it changes files in its folder without asking


def check(agent) -> None:
    program = PROGRAMS.get(agent.program or "")
    if program is None:
        raise ValueError(f"program in agent.yaml must be one of {', '.join(PROGRAMS)}")
    for name in ("entry", "input", "output"):
        if getattr(agent, name):
            raise ValueError(f"A coding agent does not use {name} in agent.yaml. Remove it")
    if program.asks and agent.asks not in (None, "commands"):
        raise ValueError(f"{program.name} always asks before it runs commands. asks in agent.yaml can only be {COMMANDS}, or left out")
    if not program.asks and agent.asks != "never":
        raise ValueError(f"{program.name} changes files and runs commands without asking. To accept that, write asks: never in agent.yaml")
    if agent.in_sandbox:
        for name in ("folder", "account"):
            if getattr(agent, name):
                raise ValueError(f"A coding agent in a sandbox has its own folder and sign-in there. Remove {name} from agent.yaml")
        return
    if agent.account is not None:
        if program.place is None:
            raise ValueError(f"{program.name} has one sign-in here. Remove account from agent.yaml")
        if not ACCOUNT.fullmatch(agent.account):
            raise ValueError("account in agent.yaml takes small letters, digits and hyphens, such as work")
        if program.key and any(one.split("=", 1)[0] == program.key for one in agent.env):
            raise ValueError(f"The agent has both an account and {program.key}. Remove one of them in agent.yaml")
        if not signed_in(program, agent.account):
            raise ValueError(f"Nobody is signed in to {program.account or program.name} as {agent.account} yet: {how_to_sign_in(agent.program, agent.account)}")
    check_folder(agent)
    for needed, install in program.needs:
        if found(needed, agent.program) is None:
            raise ValueError(f"{needed} is not installed. Install it with: {install}. Or choose {program.name} under New agent, Coding agent, which can install it")


def options(agent) -> dict:
    """What the adapter needs beside the usual."""
    from dock.agents import list_agents

    if agent.there:
        return options_there(agent)
    program, folder = PROGRAMS[agent.program], folder_of(agent)
    folder.mkdir(exist_ok=True)
    acts = f"{program.name} starts in {folder}, but there is no sandbox: it can change whatever you can"
    if agent.fenced:
        warnings = [] if program.asks else [f"{program.name} does not ask before it acts in {folder}"]
    else:
        warnings = [acts if program.asks else f"Does not ask before it acts. {acts}"]
    others = [a.name for a in list_agents(agent.directory.parent) if a.id != agent.id and not a.problem and a.kind is KIND and folder_of(a) == folder]
    if others:
        warnings.append(f"{', '.join(others)} works in the same folder, and may change files at the same time")
    edits = agent.edits or agent.asks == COMMANDS
    env, args, meta = (program.editing or program.env if edits else program.env) | program.always, program.command[1:], None
    if agent.model:
        env = env | program.one_model
    if agent.edits:
        args = (*args, *program.trusting)
    if agent.trimmed and program.trim:
        home = account_folder(program, agent.account) if program.place else trimming.opencode_home()
        less = program.trim(home, agent.walls.home / ".without-setup" if agent.boxed else state_dir() / "ask-state" / "without-setup")
        env, args, meta = trimming.together(env, less.env), (*args, *less.args), less.meta
        if ((less.meta or {}).get("claudeCode") or {}).get("options", {}).get("model"):  # the model of the person's own settings
            env = env | program.one_model
    if agent.fenced and agent.program == "claude":  # its reports about its use would each ask to leave the fence
        env = env | {"DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1"}
    more = {}
    if agent.decides:
        scratch = agent.directory / "scratch"  # beside the copy
        scratch.mkdir(exist_ok=True)
        env = env | {"DOCK_SCRATCH": str(scratch), "UV_CACHE_DIR": str(scratch / "uv-cache"), "UV_PROJECT_ENVIRONMENT": str(scratch / "venv")}
        more = {"judging": program.judging, "allow": {"all": True} if agent.fenced else {"places": [str(folder), str(scratch)]}}
        if program.walls and not agent.fenced:
            hidden = [state_dir() / ".keys.json", *([agent.agents_dir] if agent.agents_dir else [])]
            meta = merged(meta, program.walls(scratch, hidden))
    return {
        "name": program.name, "sign_in": how_to_sign_in(agent.program, agent.account), "folder": str(folder), "warnings": warnings,
        "mode": program.editing_mode or program.mode if edits else program.mode, "env": env, "rules": agent.rules, "meta": meta, "edits": edits, "gives": program.mcp,
        "command": [found(program.command[0], agent.program), *args], **more,
    }


def installs(agent) -> dict:
    program = PROGRAMS[agent.program]
    return {"packages": program.packages, "scripts": program.scripts}


def options_there(agent) -> dict:
    """The same in a sandbox, where the program was installed for it alone and has none of the person's setup."""
    program, programs = PROGRAMS[agent.program], f"{agent.there}/programs/node_modules/.bin/"
    edits, folder = agent.asks == COMMANDS, f"{agent.there}/work"
    login = " ".join(program.login_with or program.login.split())
    by_key = f"set {program.key} under Keys and list it in Key variables, or " if program.key else ""
    return {
        "name": program.name, "sign_in": f"{by_key}open its sandbox on the page of the sandbox service, and run {programs}{login} in the terminal there{f' {program.then}' if program.then else ''}",
        "folder": folder, "warnings": [f"{program.name} works in {folder} of its sandbox" + ("" if program.asks else " and does not ask before it acts")],
        "mode": program.editing_mode or program.mode if edits else program.mode, "env": (program.editing or program.env if edits else program.env) | program.always | (program.one_model if agent.model else {}), "rules": agent.rules, "meta": None, "edits": edits, "gives": program.mcp,
        "command": [programs + program.command[0], *program.command[1:], *program.trusting],
    }


def environment(agent, state: Path) -> dict[str, str]:
    if agent.there:
        return {}
    if agent.fenced:
        program, home = PROGRAMS[agent.program], agent.walls.home
        places = {name: str(home / inside) for name, inside in program.home_variables}
        if bin_of(agent.program).is_dir():
            places["PATH"] = os.pathsep.join(filter(None, (os.environ.get("PATH"), str(bin_of(agent.program)))))
        return places
    places = {name: os.environ[name] for name in PLACES if name in os.environ}
    if agent.account:
        places[PROGRAMS[agent.program].place[0]] = str(account_folder(PROGRAMS[agent.program], agent.account))
    if bin_of(agent.program).is_dir():  # one part of it may start another
        places["PATH"] = os.pathsep.join(filter(None, (os.environ.get("PATH"), str(bin_of(agent.program)))))
    return places


def signin_file(agent) -> Path:
    """The file of the person that has the sign-in."""
    program = PROGRAMS[agent.program]
    if program.place:
        return account_folder(program, agent.account) / program.signin[0]
    if agent.program == "opencode":
        return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / program.signin[0]
    return Path.home() / {"antigravity": ".gemini/antigravity-cli", "pi": ".pi/agent"}[agent.program] / program.signin[0]


def needs(agent) -> fence.Needs:
    """Its program, the folder it works in, and its sign-in unless it has a key."""
    program, folder = PROGRAMS[agent.program], folder_of(agent)
    folder.mkdir(exist_ok=True)
    return fence.Needs(
        write=[folder], read=[*([home(agent.program)] if bin_of(agent.program).is_dir() else []), *([agent.packages] if agent.packages else [])],
        files=[] if agent.env else [(signin_file(agent), agent.walls.home / program.signin[1])],
        tools=["node", "git", *(found(name, agent.program) or name for name, _ in program.needs)],
    )


def helpers(agents: list) -> list[dict]:
    """Coding agents that can change another agent: the person's own, then programs on this computer. Only those that ask before they act."""
    own = [a for a in agents if a.framework == "acp" and not a.problem and PROGRAMS[a.program].asks]
    found = [{"id": f"agent:{a.id}", "name": a.name, "icon": a.program, "program": PROGRAMS[a.program].name, "needs": a.missing_variable()} for a in own]
    return found + [
        {"id": f"program:{key}", "name": p.name, "icon": key, "program": p.name, "needs": None} for key, p in PROGRAMS.items()
        if p.asks and key not in {a.program for a in own} and not missing(p)
    ]


def chosen(choice: str, agents: list) -> tuple:
    """The agent of the person it is, if any, and its program."""
    kind, _, name = choice.partition(":")
    own = next((a for a in agents if kind == "agent" and a.id == name), None)
    return own, own.program if own else name


def boxes(choice: str, agents: list, trimmed: bool, decides: bool) -> bool:
    """Whether it gets a fence, so that it need not ask. Not with the person's own setup, which is not there behind one."""
    own, program = chosen(choice, agents)
    return bool(decides and trimmed and PROGRAMS[program].boxes) and not (own and own.fenced) and fence.unavailable() is None


def helper(choice: str, agents: list, agent_id: str, directory: Path, rules: str, trimmed: bool, decides: bool, agents_dir: Path, packages: Path | None = None):
    """The coding agent `choice`, set to work in `directory`/work. `packages` are those of the agent it changes, to read."""
    from dock.agents import Agent

    if choice not in [one["id"] for one in helpers(agents)]:
        raise FileProblem("Choose a coding agent")
    own, program = chosen(choice, agents)
    box = boxes(choice, agents, trimmed, decides)
    fenced = own is not None and own.fenced
    return Agent(
        id=agent_id, directory=directory, name=own.name if own else PROGRAMS[program].name, framework="acp", program=program,
        model=own.model if own else None, models=own.models if own else [], keys_of=own.id if own else "-", env=own.env if own else [], other_keys=own.other_keys if own else {}, account=own.account if own else None, rules=rules, edits=True, trimmed=trimmed,
        decides=decides, agents_dir=agents_dir,
        boxed=box, packages=packages if box or fenced else None, runs_in=fence.PLACE if box or fenced else None, network=own.network if fenced else PROGRAMS[program].boxes(own) if box else None,
        limits=Limits(own.limits.minutes if own else None, own.limits.tokens if own else None), counted_as=f"{agent_id}/ask",
    )


def helper_kind(agent_id: str, directory: Path):
    """Any coding agent, for what is the same for all of them."""
    from dock.agents import Agent

    return Agent(id=agent_id, directory=directory, name="Coding agent", framework="acp", program="opencode")


def coding(agent_id: str, data: dict) -> dict[str, str]:
    program = PROGRAMS.get(str(data.get("program")))
    if program is None:
        raise FileProblem("Choose a program")
    if not program.asks and data.get("accept") is not True:
        raise FileProblem(f"{program.name} acts without asking. Confirm that first")
    env = []
    if program.key and data.get("with_key") is True:
        name = data.get("key_name") or program.key
        if not isinstance(name, str) or not allowed_variable(name):
            raise FileProblem("Give the key another name")
        env = [program.key if name == program.key else f"{program.key}={name}"]
    account = starters.text_field(data, "account", "Account", False, True) if program.place and not env else ""
    if account and not ACCOUNT.fullmatch(account):
        raise FileProblem("The name of an account takes small letters, digits and hyphens")
    return {"agent.yaml": starters.about(
        data, framework="acp", program=str(data["program"]), env=env, account=account, folder=starters.text_field(data, "folder", "Folder", False, True),
        asks="never" if not program.asks else COMMANDS if data.get("edits") is True else None,
    )}


KIND = Kind(
    name="Coding agent", icon="terminal", files="path", adapter="_dock_acp", file="agent.yaml", check=check, options=options, needs=needs, nests=True, installs=installs, bundled=lambda agent: agent.program, environment=environment, own_account=own_account,
    processes=1, waits=True, stops=True, own_models=True, code=False, connects=False,
    settings=(Setting("program", "Program", choices=[{"id": key, "name": p.name} for key, p in PROGRAMS.items()]), Setting("folder", "Folder it works in", "work", folder=True), Setting("account", "Account", "the usual one, or a name such as work"), Setting("asks", "Asks you", choices=[{"id": "", "name": "Before each change and command"}, {"id": COMMANDS, "name": "Only before commands"}, {"id": "never", "name": "Never (only Pi)"}])),
    starters=(Starter("coding", "Coding agent", coding, form="coding", choices=[{"id": key, "name": p.name, "asks": p.asks} for key, p in PROGRAMS.items()],
                      about="Changes files and runs commands in a folder."),),
)
