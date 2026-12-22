"""Coding agents: programs on this computer that speak the Agent Client Protocol. See docs/design/coding-agents.md."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from dock import starters
from dock.config import state_dir
from dock.files import FileProblem
from dock.kinds.kind import Kind, Setting, Starter

# Where these programs keep their settings and sign-ins, when it is not the usual place.
PLACES = ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "CLAUDE_CONFIG_DIR", "CODEX_HOME")


@dataclass(frozen=True)
class Program:
    name: str
    command: tuple[str, ...]
    needs: tuple[tuple[str, str], ...]  # (program, how to install it)
    sign_in: str
    # Its mode that asks the person before it changes files or runs commands. None: it has no such thing.
    mode: str | None
    env: dict[str, str] = field(default_factory=dict)

    @property
    def asks(self) -> bool:
        return self.mode is not None


# OpenCode allows everything unless told otherwise. Set for its agent too, as rules in a project would come before ours.
RULES = [
    {"action": "*", "resource": "*", "effect": "ask"},
    *({"action": action, "resource": "*", "effect": "allow"} for action in ("read", "glob", "grep", "skill")),
    {"action": "read", "resource": "*.env", "effect": "ask"}, {"action": "read", "resource": "*.env.*", "effect": "ask"},
    {"action": "external_directory", "resource": "*", "effect": "ask"},
    {"action": "question", "resource": "*", "effect": "deny"},  # it asks in its reply instead
]
OPENCODE = {"OPENCODE_CONFIG_CONTENT": json.dumps({"permissions": RULES, "agents": {"build": {"permissions": RULES}}})}
PI = "npm install -g @earendil-works/pi-coding-agent"
PROGRAMS = {
    "opencode": Program("OpenCode", ("opencode", "acp"), (("opencode", "curl -fsSL https://opencode.ai/install | bash"),), "run opencode auth login in a terminal", "build", OPENCODE),
    "codex": Program("Codex", ("codex-acp",), (("codex-acp", "npm install -g @agentclientprotocol/codex-acp"),), "run codex login in a terminal", "read-only"),
    "claude": Program("Claude Agent", ("claude-agent-acp",), (("claude-agent-acp", "npm install -g @agentclientprotocol/claude-agent-acp"),),
                      "set ANTHROPIC_API_KEY and list it in env, or see the guide", "default"),
    "gemini": Program("Gemini CLI", ("gemini", "--acp"), (("gemini", "npm install -g @google/gemini-cli"),), "run gemini in a terminal", "default"),
    "pi": Program("Pi", ("pi-acp",), (("pi", PI), ("pi-acp", "npm install -g pi-acp")), "run pi in a terminal and type /login", None),
}


def folder_of(agent) -> Path:
    if agent.folder is None:
        return agent.directory / "work"
    return (agent.directory / Path(agent.folder).expanduser()).resolve()


def check(agent) -> None:
    program = PROGRAMS.get(agent.program or "")
    if program is None:
        raise ValueError(f"program in agent.yaml must be one of {', '.join(PROGRAMS)}")
    for name in ("entry", "input", "output"):
        if getattr(agent, name):
            raise ValueError(f"A coding agent does not use {name} in agent.yaml. Remove it")
    if program.asks and agent.asks is not None:
        raise ValueError(f"{program.name} asks before it acts, and asks in agent.yaml cannot change that. Remove it")
    if not program.asks and agent.asks != "never":
        raise ValueError(f"{program.name} changes files and runs commands without asking. To accept that, write asks: never in agent.yaml")
    folder, own, agents, state = folder_of(agent), agent.directory.resolve(), agent.directory.parent.resolve(), state_dir()
    if agent.folder is not None:
        if not folder.is_dir():
            raise ValueError(f"There is no folder {folder}")
        inside_own = folder != own and folder.is_relative_to(own)
        if any(one.is_relative_to(folder) for one in (agents, state)) or folder.is_relative_to(state) or (
            folder.is_relative_to(agents) and not inside_own
        ):
            raise ValueError("folder in agent.yaml holds agents or saved conversations of agent-dock. Choose another one")
    for needed, install in program.needs:
        if shutil.which(needed) is None:
            raise ValueError(f"{needed} is not installed. Install it with: {install}")


def options(agent) -> dict:
    """What the adapter needs beside the usual."""
    from dock.agents import list_agents

    program, folder = PROGRAMS[agent.program], folder_of(agent)
    folder.mkdir(exist_ok=True)
    acts = f"{program.name} starts in {folder}, but there is no sandbox: it can change whatever you can"
    warnings = [acts if program.asks else f"Does not ask before it acts. {acts}"]
    others = [a.name for a in list_agents(agent.directory.parent) if a.id != agent.id and not a.problem and a.kind is KIND and folder_of(a) == folder]
    if others:
        warnings.append(f"{', '.join(others)} works in the same folder, and may change files at the same time")
    return {
        "name": program.name, "sign_in": program.sign_in, "folder": str(folder), "warnings": warnings,
        "mode": program.mode, "env": program.env,
        "command": [shutil.which(program.command[0]), *program.command[1:]],
    }


def environment(agent, state: Path) -> dict[str, str]:
    return {name: os.environ[name] for name in PLACES if name in os.environ}


def coding(agent_id: str, data: dict) -> dict[str, str]:
    program = PROGRAMS.get(str(data.get("program")))
    if program is None:
        raise FileProblem("Choose a program")
    if not program.asks and data.get("accept") is not True:
        raise FileProblem(f"{program.name} acts without asking. Confirm that first")
    return {"agent.yaml": starters.about(
        data, framework="acp", program=str(data["program"]), folder=starters.text_field(data, "folder", "Folder", False, True),
        asks=None if program.asks else "never",
    )}


KIND = Kind(
    name="Coding agent", icon="terminal", adapter="_dock_acp", file="agent.yaml", check=check, options=options, environment=environment,
    processes=1, waits=True, stops=True, own_models=True, code=False,
    settings=(Setting("program", "Program", choices=[{"id": key, "name": p.name} for key, p in PROGRAMS.items()]), Setting("folder", "Folder it works in", "work"), Setting("asks", "Asks before it acts", "never, only for Pi")),
    starters=(Starter("coding", "Coding agent", coding, form="coding", choices=[{"id": key, "name": p.name, "asks": p.asks} for key, p in PROGRAMS.items()],
                      about="A program such as OpenCode that changes files and runs commands in a folder. It has to be installed on this computer."),),
)
