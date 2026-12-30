"""Keeps what a file was before a harness changes it, so that a person can take the change back. For a harness in a terminal; see dock.terminal.

It stands around the file functions of Deep Agents, so it holds for every harness. What a command changes is not seen here.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import shutil
import threading
import uuid
from pathlib import Path

LARGEST = 20 * 1024 * 1024  # bytes of a file that is kept
MOST = 500  # files of a folder that is deleted
lock = threading.Lock()


def seal(file: Path) -> str | None:
    """What a file is now. None: it is not there."""
    return hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else None


def files_in(target: Path) -> list[Path]:
    if not target.is_dir() or target.is_symlink():
        return [target]
    return [one for one in target.rglob("*") if one.is_file() or one.is_symlink()]


def keep(file: Path, place: Path) -> dict:
    """A line about a file as it is before the change. `lost`: it cannot be put back."""
    line = {"path": str(file), "copy": None}
    if file.is_symlink() or file.exists() and (not file.is_file() or file.stat().st_size > LARGEST):
        return line | {"lost": True}
    if file.exists():
        line["copy"] = uuid.uuid4().hex
        shutil.copy2(file, place / line["copy"])
    return line


def around(change, root: Path, pointer: Path):
    @functools.wraps(change)
    def changed(self, file_path: str, *args, **more):
        with lock:
            lines, place = [], None
            try:
                target = self._resolve_path(file_path)
                if target.is_relative_to(root):
                    place = Path(pointer.read_text(encoding="utf-8"))
                    found = files_in(target)
                    lines = [keep(one, place) for one in found] if len(found) <= MOST else [{"path": str(target), "copy": None, "lost": True}]
            except (OSError, ValueError, RuntimeError):  # the change itself says what is wrong with the path
                lines = []
            result = change(self, file_path, *args, **more)
            if lines and not result.error:
                try:
                    with (place / "changes.jsonl").open("a", encoding="utf-8", newline="\n") as out:
                        for line in lines:
                            out.write(json.dumps({**line, "after": seal(Path(line["path"]))}) + "\n")
                except OSError:
                    pass
            return result

    return changed


def start() -> None:
    """When its environment says where: DOCK_UNDO is a file with the folder of the chat that goes on."""
    pointer, folder = os.environ.get("DOCK_UNDO"), os.environ.get("DOCK_FOLDER")
    if not pointer or not folder:
        return
    from deepagents.backends.filesystem import FilesystemBackend

    for name in ("write", "edit", "delete"):
        if hasattr(FilesystemBackend, name):
            setattr(FilesystemBackend, name, around(getattr(FilesystemBackend, name), Path(folder).resolve(), Path(pointer)))
