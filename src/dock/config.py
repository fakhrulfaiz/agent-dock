"""Settings from the environment."""

from __future__ import annotations

import os
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from dock import limits, system

PASSED_ON = (*system.ENVIRONMENT, "UV_CACHE_DIR", "UV_PYTHON", "UV_PYTHON_INSTALL_DIR")


def base_env() -> dict[str, str]:
    """The variables that every program the service starts may have. None of them is a key."""
    return {k: v for k, v in os.environ.items() if k in PASSED_ON or k.startswith("LC_")} | system.EXTRA


def words(command: str) -> list[str]:
    """The parts of a command. Quotes keep words together, and a backslash is only a backslash, as in the paths of Windows."""
    return [a or b or c for a, b, c in re.findall(r'"([^"]*)"|\'([^\']*)\'|(\S+)', command)]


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


def port() -> int:
    """Hosts such as Cloud Run choose it, and say so in PORT."""
    return number("DOCK_PORT", os.environ.get("PORT") or "8790")


def state_dir() -> Path:
    return Path(os.environ.get("DOCK_STATE_DIR", "state")).resolve()


def web_url() -> str:
    """Only an origin: it also goes into a header that says what the page may show in a frame."""
    value = os.environ.get("DOCK_WEB_URL", "").strip().rstrip("/")
    if value and not re.fullmatch(r"https?://(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::\d{1,5})?", value):
        raise SystemExit(f"DOCK_WEB_URL must be like https://apps.example.com, not '{value}'")
    return value


def file_bytes() -> int:
    """The largest file of a message."""
    return max(1, int(number("DOCK_FILE_MB", "10", float) * 1024 * 1024))


@dataclass(frozen=True)
class Settings:
    agents_dir: Path
    state_dir: Path
    host: str
    port: int
    idle_seconds: float
    crew_processes: int = 4
    answer_seconds: float = 1800  # how long a question may hold a process
    record_days: float = 14  # how long what went in and out of steps is kept; 0 is as long as the run
    keep_days: float = 0  # conversations not used for this long are deleted; 0 keeps them
    trash_days: float = 0  # how long the trash and the copies from before updates are kept; 0 is for ever
    file_bytes: int = 10 * 1024 * 1024  # the largest file; a message may have twice as much
    tell_hosts: tuple[str, ...] = ()  # that may be told when a message is done
    web_port: int = 0  # for the web apps of agents; 0 is any free one
    web_url: str = ""  # where people reach that port, when a web server with HTTPS stands in front
    edit: bool = False  # the page may write agents, which is running code as this user

    @classmethod
    def from_env(cls) -> "Settings":
        crew_processes = number("DOCK_CREW_PROCESSES", "4")
        if crew_processes < 1:
            raise SystemExit("DOCK_CREW_PROCESSES must be 1 or more")
        limits.usual()  # so that a wrong one is said now
        return cls(
            agents_dir=Path(os.environ.get("DOCK_AGENTS_DIR", "agents")).resolve(),
            state_dir=state_dir(),
            host=os.environ.get("DOCK_HOST", "127.0.0.1"),
            port=port(),
            idle_seconds=number("DOCK_IDLE_MINUTES", "15", float) * 60,
            crew_processes=crew_processes,
            answer_seconds=number("DOCK_ANSWER_MINUTES", "30", float) * 60,
            record_days=number("DOCK_RECORD_DAYS", "14", float),
            keep_days=number("DOCK_KEEP_DAYS", "0", float),
            trash_days=number("DOCK_TRASH_DAYS", "0", float),
            file_bytes=file_bytes(),
            tell_hosts=tuple(host.strip().lower() for host in os.environ.get("DOCK_TELL_HOSTS", "").split(",") if host.strip()),
            web_port=number("DOCK_WEB_PORT", str(port() + 1)),
            web_url=web_url(),
            edit=os.environ.get("DOCK_EDIT") == "1",
        )

    def prepare_state(self) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    def claim_state(self) -> sqlite3.Connection:
        """Two services with one state folder would each take the other's runs for those of a crash. The lock goes with the process, however it ends."""
        lock = sqlite3.connect(self.state_dir / "in-use.sqlite3", timeout=10, isolation_level=None)  # one that is being replaced may take a moment
        try:
            lock.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            lock.close()
            raise SystemExit(f"Another agent-dock already uses {self.state_dir}. Stop it first, or set DOCK_STATE_DIR to another folder") from None
        return lock
