"""Putting a new agent into the agents folder."""

from __future__ import annotations

import logging
import os
import secrets
import shutil
from collections.abc import Callable
from pathlib import Path

from dock import files, kinds, system
from dock.agents import ID_PATTERN
from dock.files import FileProblem

log = logging.getLogger("dock")


def free_id(agents_dir: Path, agent_id) -> str:
    if not isinstance(agent_id, str) or not ID_PATTERN.fullmatch(agent_id):
        raise FileProblem("The id has lower case letters, digits and -, and starts with a letter or digit")
    if not system.good_name(agent_id):
        raise FileProblem(f"Windows does not allow a folder with the name '{agent_id}'")
    if os.path.lexists(agents_dir / agent_id):
        raise FileProblem(f"There is already an agent '{agent_id}'", 409)
    return agent_id


def put_in_place(agents_dir: Path, agent_id: str, fill: Callable[[Path], None]) -> dict:
    """Fills a hidden folder first, so the agent appears whole or not at all."""
    free_id(agents_dir, agent_id)
    agents_dir.mkdir(parents=True, exist_ok=True)
    partial = agents_dir / f".new-{secrets.token_hex(6)}"
    partial.mkdir()
    try:
        fill(partial)
        system.retry(os.rename, partial, agents_dir / agent_id)
    except OSError as error:
        log.exception("Could not write agent %s", agent_id)
        raise FileProblem("The agent could not be written; see the service log", 500) from error
    finally:
        shutil.rmtree(partial, ignore_errors=True)
    return {"id": agent_id}


def create(agents_dir: Path, agent_id: str, starter: str, data: dict) -> dict:
    made = kinds.files_for(starter, agent_id, data)

    def fill(folder: Path) -> None:
        for name, text in made.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(files.encode(text))

    return put_in_place(agents_dir, agent_id, fill)
