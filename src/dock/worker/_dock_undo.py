"""Keeps what a file was before a harness changes it, so that a person can take the change back. For a harness in a terminal; see dock.terminal.

It stands around the file and shell functions of Deep Agents, so it holds for every harness.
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
MAX_TOTAL = 20 * 1024 * 1024
MAX_FILE = 2 * 1024 * 1024
MOST = 500  # files of a folder that is deleted
SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__"}
lock = threading.Lock()
_SNAPSHOT_META: dict[int, tuple[int, int, dict[str, str]]] = {}
_CONFIG: tuple[Path | None, Path | None] = (None, None)


def _digest(file: Path) -> str:
    with file.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _oversized_mark(file: Path, size: int) -> str:
    """Fast content fingerprint for oversized files so untouched large files stay quiet."""
    if size <= 16 * 1024 * 1024:
        return f"full:{size}:{_digest(file)}"
    digest = hashlib.sha256(f"{size}:".encode())
    with file.open("rb") as handle:
        digest.update(handle.read(65536))
        handle.seek(size // 2)
        digest.update(handle.read(65536))
        handle.seek(max(0, size - 65536))
        digest.update(handle.read(65536))
    return f"sample:{size}:{file.stat().st_mtime_ns}:{digest.hexdigest()}"


def _walk_files(folder: Path, turn_dir: Path) -> list[Path]:
    found: list[Path] = []
    turn_resolved = turn_dir.resolve()
    for base, dirs, names in os.walk(folder, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and (Path(base) / d).resolve() != turn_resolved)
        for name in sorted(names):
            path = Path(base) / name
            if path.is_symlink() or path.is_file():
                found.append(path)
    return found


def _safe_after(file: Path | None, cap_file: int) -> str | None:
    if file is None:
        return None
    if file.is_symlink():
        return ""
    try:
        if not file.is_file() or file.stat().st_size > cap_file:
            return None
        return _digest(file)
    except OSError:
        return None


def snapshot_before(
    folder: Path,
    turn_dir: Path,
    max_total: int = MAX_TOTAL,
    max_file: int = MAX_FILE,
) -> dict[str, str | None]:
    """Snapshots workspace files under size caps into `turn_dir` before a command runs."""
    turn_dir.mkdir(parents=True, exist_ok=True)
    before: dict[str, str | None] = {}
    oversized: dict[str, str] = {}
    total = 0
    for file in _walk_files(folder, turn_dir):
        key = str(file)
        try:
            if file.is_symlink():
                before[key] = None
                oversized[key] = "symlink"
                continue
            size = file.stat().st_size
            if size <= max_file and total + size <= max_total:
                digest = _digest(file)
                copy_path = turn_dir / f"cmd-{digest}"
                if not copy_path.exists():
                    shutil.copy2(file, copy_path)
                before[key] = digest
                total += size
            else:
                before[key] = None
                oversized[key] = _oversized_mark(file, size)
        except OSError:
            before[key] = None
    with lock:
        _SNAPSHOT_META[id(before)] = (max_file, max_total, oversized)
    return before


def record_after(
    folder: Path,
    turn_dir: Path,
    before: dict[str, str | None],
    max_file: int | None = None,
    max_total: int | None = None,
) -> list[dict]:
    """Diffs current workspace against `before` and appends undo entries to `changes.jsonl`."""
    with lock:
        stored_file, stored_total, oversized = _SNAPSHOT_META.pop(id(before), (MAX_FILE, MAX_TOTAL, {}))
    cap_file = stored_file if max_file is None else max_file
    cap_total = stored_total if max_total is None else max_total
    current = {str(file): file for file in _walk_files(folder, turn_dir)}
    entries: list[dict] = []

    for path, prev in before.items():
        file = current.get(path)
        if prev is None:
            if path in oversized:
                if oversized[path] == "symlink" and file is not None and file.is_symlink():
                    continue
                if file is not None and not file.is_symlink() and file.is_file():
                    try:
                        if _oversized_mark(file, file.stat().st_size) == oversized[path]:
                            continue
                    except OSError:
                        pass
            entries.append({"path": path, "copy": None, "after": _safe_after(file, cap_file), "lost": True})
            continue

        copy_name = f"cmd-{prev}"
        if file is None:
            entries.append({"path": path, "copy": copy_name, "after": None, "lost": False})
        elif file.is_symlink():
            entries.append({"path": path, "copy": copy_name, "after": "", "lost": True})
        else:
            try:
                if file.stat().st_size > cap_file:
                    entries.append({"path": path, "copy": copy_name, "after": None, "lost": True})
                else:
                    now = _digest(file)
                    if now != prev:
                        entries.append({"path": path, "copy": copy_name, "after": now, "lost": False})
            except OSError:
                entries.append({"path": path, "copy": copy_name, "after": None, "lost": True})

    created_total = 0
    for path, file in current.items():
        if path in before:
            continue
        if file.is_symlink():
            entries.append({"path": path, "copy": None, "after": "", "lost": True})
            continue
        try:
            size = file.stat().st_size
            if size > cap_file or created_total + size > cap_total:
                entries.append({"path": path, "copy": None, "after": None, "lost": True})
            else:
                created_total += size
                entries.append({"path": path, "copy": None, "after": _digest(file), "lost": False})
        except OSError:
            entries.append({"path": path, "copy": None, "after": None, "lost": True})

    if entries:
        with lock:
            turn_dir.mkdir(parents=True, exist_ok=True)
            with (turn_dir / "changes.jsonl").open("a", encoding="utf-8", newline="\n") as out:
                for entry in entries:
                    out.write(json.dumps(entry) + "\n")
    return entries


def seal(file: Path) -> str | None:
    """What a file is now. None: it is not there."""
    return _digest(file) if file.is_file() else None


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


def around(change):
    @functools.wraps(change)
    def changed(self, file_path: str, *args, **more):
        root, pointer = _CONFIG
        if root is None or pointer is None:
            return change(self, file_path, *args, **more)
        with lock:
            lines, place = [], None
            try:
                target = self._resolve_path(file_path)
                if target.is_relative_to(root):
                    place = Path(pointer.read_text(encoding="utf-8").strip())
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


def around_execute(run):
    @functools.wraps(run)
    def ran(self, *args, **more):
        root, pointer = _CONFIG
        if pointer is None:
            return run(self, *args, **more)
        place: Path | None = None
        cwd: Path | None = None
        before: dict[str, str | None] = {}
        try:
            cwd = Path(getattr(self, "cwd", "") or (root or Path.cwd())).resolve()
            if (root is None or cwd.is_relative_to(root)) and pointer.is_file():
                target = Path(pointer.read_text(encoding="utf-8").strip())
                if target.is_dir():
                    place = target
                    before = snapshot_before(cwd, place)
        except (OSError, ValueError, RuntimeError):
            place, before = None, {}
        try:
            return run(self, *args, **more)
        finally:
            if place is not None and cwd is not None:
                try:
                    record_after(cwd, place, before)
                except OSError:
                    pass

    return ran


def start() -> None:
    """When its environment says where: DOCK_UNDO / DOCK_UNDO_POINTER is a file with the folder of the chat that goes on."""
    global _CONFIG
    pointer = os.environ.get("DOCK_UNDO") or os.environ.get("DOCK_UNDO_POINTER")
    folder = os.environ.get("DOCK_FOLDER")
    if not pointer:
        _CONFIG = (None, None)
        return
    root = Path(folder).resolve() if folder else None
    _CONFIG = (root, Path(pointer))

    if root is not None:
        from deepagents.backends.filesystem import FilesystemBackend

        for name in ("write", "edit", "delete"):
            if hasattr(FilesystemBackend, name) and not getattr(getattr(FilesystemBackend, name), "_dock_undo", False):
                wrapped = around(getattr(FilesystemBackend, name))
                wrapped._dock_undo = True
                setattr(FilesystemBackend, name, wrapped)

    try:
        from deepagents.backends.local_shell import LocalShellBackend
    except ImportError:
        return

    target_name = "_execute" if hasattr(LocalShellBackend, "_execute") else "execute"
    if hasattr(LocalShellBackend, target_name) and not getattr(getattr(LocalShellBackend, target_name), "_dock_undo", False):
        wrapped = around_execute(getattr(LocalShellBackend, target_name))
        wrapped._dock_undo = True
        setattr(LocalShellBackend, target_name, wrapped)
