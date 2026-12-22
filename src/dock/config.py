"""Settings from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    agents_dir: Path
    state_dir: Path
    host: str
    port: int
    idle_seconds: float
    crew_processes: int = 4

    @classmethod
    def from_env(cls) -> "Settings":
        crew_processes = int(os.environ.get("DOCK_CREW_PROCESSES", "4"))
        if crew_processes < 1:
            raise SystemExit("DOCK_CREW_PROCESSES must be 1 or more")
        return cls(
            agents_dir=Path(os.environ.get("DOCK_AGENTS_DIR", "agents")).resolve(),
            state_dir=Path(os.environ.get("DOCK_STATE_DIR", "state")).resolve(),
            host=os.environ.get("DOCK_HOST", "127.0.0.1"),
            port=int(os.environ.get("DOCK_PORT", "8790")),
            idle_seconds=float(os.environ.get("DOCK_IDLE_MINUTES", "15")) * 60,
            crew_processes=crew_processes,
        )

    def prepare_state(self) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
