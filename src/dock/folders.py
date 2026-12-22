"""The folders of this computer, for choosing one on the page. Only their names: no files, and nothing is changed."""

from __future__ import annotations

import os
from pathlib import Path

from dock import system
from dock.config import Settings
from dock.files import FileProblem

MOST = 1000


def holds_ours(place: Path, settings: Settings) -> bool:
    """Whether it holds the agents or the state of agent-dock, or is inside them."""
    return any(own.is_relative_to(place) or place.is_relative_to(own) for own in (settings.agents_dir.resolve(), settings.state_dir.resolve()))


def look(path: str, settings: Settings) -> dict:
    """Empty: the person's home folder."""
    try:
        place = Path(path or "~").expanduser()
        if not place.is_absolute():
            raise FileProblem("Write the full path, or press Choose", 422)
        place = place.resolve()
        if not place.is_dir():
            raise FileProblem(f"There is no folder {place}", 404)
        with os.scandir(place) as found:
            names = sorted((one.name for one in found if not one.name.startswith((".", "$")) and is_folder(one)), key=str.casefold)
    except PermissionError:
        raise FileProblem("agent-dock may not open this folder", 403) from None
    except (OSError, ValueError, RuntimeError):  # a name that cannot be, or a home that nobody knows
        raise FileProblem("This folder cannot be opened", 422) from None
    return {
        "path": str(place), "parent": None if place.parent == place else str(place.parent), "roots": system.roots(),
        "folders": [{"name": name, "path": str(place / name)} for name in names[:MOST]], "more": len(names) > MOST, "ours": holds_ours(place, settings),
    }


def is_folder(one: os.DirEntry) -> bool:
    try:
        return one.is_dir()
    except OSError:
        return False
