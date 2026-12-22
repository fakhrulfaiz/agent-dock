"""Agent folders: agent.yaml, and what can be said about an agent without starting it."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
VARIABLE_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
FRAMEWORKS = ("langgraph", "crewai")
SKIPPED = {".venv", "__pycache__", ".git"}
CODE = (".py", ".yaml", ".yml", ".toml")  # an agent may write other files into its own folder


def allowed_variable(name: str) -> bool:
    """Whether agent.yaml may ask for it. Windows does not tell upper from lower case."""
    return bool(VARIABLE_PATTERN.fullmatch(name)) and not name.upper().startswith("DOCK_")


@dataclass
class Agent:
    id: str
    directory: Path
    name: str
    description: str = ""
    framework: str = "langgraph"
    entry: str = ""
    input: str | None = None
    output: str | None = None
    model: str | None = None
    models: list[str] = field(default_factory=list)
    env: list[str] = field(default_factory=list)
    problem: str | None = None  # agent.yaml itself is wrong

    @property
    def own_process(self) -> bool:
        """Each run needs a process to itself."""
        return self.framework == "crewai"

    def missing_variable(self) -> str | None:
        return next((v for v in self.env if not os.environ.get(v)), None)

    def fingerprint(self) -> str:
        """Changes when the agent's code changes."""
        newest, count = 0, 0
        for root, directories, files in os.walk(self.directory):
            directories[:] = [d for d in directories if d not in SKIPPED]
            for name in files:
                if not name.endswith(CODE):
                    continue
                try:
                    newest = max(newest, os.stat(os.path.join(root, name)).st_mtime_ns)
                    count += 1
                except OSError:
                    pass
        return f"{newest}:{count}"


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
        for key in ("name", "description", "framework", "entry", "input", "output", "model"):
            if data.get(key) is not None:
                if not isinstance(data[key], str):
                    raise ValueError(f"{key} in agent.yaml must be text")
                setattr(agent, key, data[key])
        for key in ("models", "env"):
            value = data.get(key) or []
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError(f"{key} in agent.yaml must be a list of names")
            setattr(agent, key, value)
        if agent.framework not in FRAMEWORKS:
            raise ValueError(f"Framework '{agent.framework}' is not supported (use {' or '.join(FRAMEWORKS)})")
        if not re.fullmatch(r"[\w.]+:\w+", agent.entry):
            raise ValueError("entry in agent.yaml must look like module:object")
        for variable in agent.env:
            if not allowed_variable(variable):
                raise ValueError(f"'{variable}' cannot be listed in env")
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
    if variable := agent.missing_variable():
        return "needs_key", f"{agent.name} needs {variable}"
    if problem := known_problem(state_dir, agent):
        return "failed", problem
    return "ready", None
