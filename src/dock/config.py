"""Settings from the environment."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path


VARIABLE_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def allowed_variable(name: str) -> bool:
    """Whether agent.yaml may ask for it. Windows does not tell upper from lower case."""
    return bool(VARIABLE_PATTERN.fullmatch(name)) and not name.upper().startswith("DOCK_")


def number(name: str, default: str, kind: type = int):
    value = os.environ.get(name, default)
    try:
        return kind(value)
    except ValueError:
        raise SystemExit(f"{name} must be a number, not '{value}'") from None


def state_dir() -> Path:
    return Path(os.environ.get("DOCK_STATE_DIR", "state")).resolve()


@dataclass(frozen=True)
class Settings:
    agents_dir: Path
    state_dir: Path
    host: str
    port: int
    idle_seconds: float
    crew_processes: int = 4
    answer_seconds: float = 1800  # how long a question may hold a process
    edit: bool = False  # the page may write agents, which is running code as this user

    @classmethod
    def from_env(cls) -> "Settings":
        crew_processes = number("DOCK_CREW_PROCESSES", "4")
        if crew_processes < 1:
            raise SystemExit("DOCK_CREW_PROCESSES must be 1 or more")
        return cls(
            agents_dir=Path(os.environ.get("DOCK_AGENTS_DIR", "agents")).resolve(),
            state_dir=state_dir(),
            host=os.environ.get("DOCK_HOST", "127.0.0.1"),
            port=number("DOCK_PORT", "8790"),
            idle_seconds=number("DOCK_IDLE_MINUTES", "15", float) * 60,
            crew_processes=crew_processes,
            answer_seconds=number("DOCK_ANSWER_MINUTES", "30", float) * 60,
            edit=os.environ.get("DOCK_EDIT") == "1",
        )

    def prepare_state(self) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
