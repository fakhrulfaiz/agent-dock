"""Finds files of the project that it names from inside a folder of its own, as code does that was started in that folder: `from tools import …` in `app/crew.py`, for `app/tools.py`."""

from __future__ import annotations

import importlib.machinery
import os
import sys

DEEP = 5
SKIPPED = {"node_modules", "__pycache__", "venv", "env", "tests", "test", "site-packages", "build", "dist"}


class Folders:
    """Asked last, so what is installed or beside the entry comes first."""

    def __init__(self, root: str) -> None:
        self.root = root
        self.holds: dict[str, list[str]] | None = None  # by the name of a module: the folders that have it

    def _read(self) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for folder, folders, names in os.walk(self.root):
            deep = len(os.path.relpath(folder, self.root).split(os.sep))
            folders[:] = sorted(one for one in folders if deep < DEEP and one[0] != "." and one not in SKIPPED)
            for name in [*(one[:-3] for one in names if one.endswith(".py")), *folders]:
                found.setdefault(name, []).append(folder)
        return found

    def find_spec(self, name: str, path=None, target=None):
        if path is not None or "." in name:
            return None
        if self.holds is None:
            self.holds = self._read()
        places = self.holds.get(name, [])
        if len(places) > 1:  # the one that the asking file is in, or below
            asking = sys._getframe(1)
            while asking and not (asking.f_code.co_filename.startswith(self.root + os.sep)):
                asking = asking.f_back
            of = os.path.dirname(asking.f_code.co_filename) if asking else ""
            places = sorted((one for one in places if f"{of}{os.sep}".startswith(f"{one}{os.sep}")), key=len)[-1:]
        if not places:
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, places)
        return spec if spec and (spec.origin or spec.submodule_search_locations) else None


def use(root: str) -> None:
    sys.meta_path.append(Folders(os.path.realpath(root)))
