"""Agents whose code came from elsewhere wait until a person sets them up. Before that nothing of them is installed or run."""

from __future__ import annotations

import json
from pathlib import Path

WORDS = "It is not set up yet. Press Set up on its page"
BIG = "Its big packages or models are not installed yet. Press Install on its page"


def _file(state_dir: Path, agent_id: str) -> Path:
    return state_dir / f"{agent_id}.new.json"


def hold(state_dir: Path, agent_id: str, problem: str = "", where: dict | None = None, seen: dict | None = None) -> None:
    """`problem`: why the last try did not work. `seen`: what is in it, when only big packages or models still wait (dock.heavy)."""
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    _file(state_dir, agent_id).write_text(json.dumps({"problem": problem, "where": where, "seen": seen}), encoding="utf-8")


def held(state_dir: Path, agent_id: str) -> dict | None:
    """None: it is set up. Else what the page shows of it."""
    try:
        found = json.loads(_file(state_dir, agent_id).read_text(encoding="utf-8"))
        return {"ok": False, "new": True, "problem": found["problem"], "where": found["where"], **(found.get("seen") or {})}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        return {"ok": False, "new": True, "problem": "", "where": None}


def tried(state_dir: Path, agent_id: str, found: dict) -> dict:
    """After a try. Values that are still missing are no failure: its packages are there, and it was allowed to run."""
    if held(state_dir, agent_id) is None:
        return found
    if (found["ok"] or found.get("needs")) and found.get("waits"):
        seen = {**found, "new": True}
        hold(state_dir, agent_id, found.get("problem") or "", None, seen)
        return seen
    if found["ok"] or found.get("needs"):
        release(state_dir, agent_id)
        return found
    hold(state_dir, agent_id, found["problem"], found.get("where"), {"waits": found["waits"]} if found.get("waits") else None)
    return {**found, "new": True}


def release(state_dir: Path, agent_id: str) -> None:
    _file(state_dir, agent_id).unlink(missing_ok=True)
