"""Everything of a person in one file, `dock backup`, and back again on this or another computer, `dock restore`. See docs/backup.md.

Left out is what can be made again: packages, what was built, and installed coding agents. The saved keys stay locked with DOCK_TOKEN, which is not in the file.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import time
import zipfile
from contextlib import closing
from pathlib import Path, PurePosixPath

from dock import files, system
from dock.config import Settings
from dock.files import FileProblem

FORMAT = 1
ABOUT = "about.json"
MADE = {".venv", files.COMPILED, ".build", ".dock-build", ".ruff_cache", ".pytest_cache", ".mypy_cache", *files.SKIPPED}  # in the folder of an agent, or its copy
AGAIN = {"programs", "brought", "trash", "before-update"}  # in the state folder
LIVE = re.compile(r"-(wal|shm|journal)$")  # beside a database that is in use; what is in them goes into the copy
OLD = "in-use.sqlite3"  # only a lock


def found_in(root: Path, without: set[str] = frozenset()) -> list[tuple[Path, str]]:
    found = []
    for here, folders, names in os.walk(root):
        place = Path(here).relative_to(root)
        skipped = MADE if place.parts else MADE | without
        if place.name == "home" and place.parent.name.endswith(".fence"):
            skipped = skipped | {".cache"}  # downloads of a fenced agent, which can be made again
        folders[:] = sorted(f for f in folders if f not in skipped and not files.made_by_tool(os.path.join(here, f)) and not files.leads_out(os.path.join(here, f)))
        for name in sorted(names):
            if name == ".dock-build" or LIVE.search(name) and Path(here, LIVE.sub("", name)).is_file() or not place.parts and name == OLD:
                continue
            if stat.S_ISREG(os.lstat(os.path.join(here, name)).st_mode):
                found.append((Path(here, name), (place / name).as_posix()))
    return found


def is_database(path: Path) -> bool:
    try:
        with path.open("rb") as file:
            return file.read(16) == b"SQLite format 3\0"
    except OSError:
        return False


def save(settings: Settings, target: Path) -> list[str]:
    """Writes the file, also while agent-dock runs. Returns what a person should know of it."""
    if target.exists():
        raise FileProblem(f"There is already a file {target}")
    if not target.parent.is_dir():
        raise FileProblem(f"There is no folder {target.parent}")
    agents, partial = [], target.with_name(f"{target.name}.part")
    try:
        with os.fdopen(os.open(partial, os.O_CREAT | os.O_EXCL | os.O_RDWR | getattr(os, "O_BINARY", 0), 0o600), "w+b") as file, \
                zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as packed, tempfile.TemporaryDirectory(dir=target.parent, ignore_cleanup_errors=True) as scratch:
            for part, root, without in (("agents", settings.agents_dir, set()), ("state", settings.state_dir, AGAIN)):
                for path, name in found_in(root, without):
                    if path in (target, partial) or Path(scratch) in path.parents:
                        continue
                    try:
                        if is_database(path):
                            copy = Path(scratch) / "copy"
                            with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=30)) as live, closing(sqlite3.connect(copy)) as still:
                                live.backup(still)
                            packed.write(copy, f"{part}/{name}")
                            copy.unlink()
                        else:
                            packed.write(path, f"{part}/{name}")
                    except FileNotFoundError:  # it went meanwhile
                        continue
                    if part == "agents" and "/" in name:
                        agents.append(name.split("/")[0])
            packed.writestr(ABOUT, json.dumps({"backup": FORMAT, "made": time.time(), "agents": sorted(set(agents))}))
        os.rename(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    return sorted(set(agents))


def names_of(packed: zipfile.ZipFile) -> list[str]:
    """The files in it, after checking that each one stays where it belongs."""
    try:
        about = json.loads(packed.read(ABOUT))
        known = about["backup"]
    except (KeyError, ValueError, TypeError):
        raise FileProblem("This is not a backup of agent-dock") from None
    if known != FORMAT:
        raise FileProblem("This backup was made by a newer agent-dock. Update this one first")
    names = [name for name in packed.namelist() if name != ABOUT and not name.endswith("/")]
    for name in names:
        parts = PurePosixPath(name).parts
        if "\\" in name or len(parts) < 2 or parts[0] not in ("agents", "state") or "/".join(parts) != name or any(part in ("..", ".") or ":" in part or not part.isprintable() for part in parts):
            raise FileProblem(f"This backup has a file in a place where none may be: {name[:100]!r}")
    return names


def opened(file: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(file)
    except FileNotFoundError:
        raise FileProblem(f"There is no file {file}") from None
    except (OSError, zipfile.BadZipFile):
        raise FileProblem("This is not a backup of agent-dock") from None


def what(settings: Settings, file: Path) -> dict:
    """What it has, and what of here would go."""
    with opened(file) as packed:
        names = names_of(packed)
        made = json.loads(packed.read(ABOUT)).get("made", 0)
    agents = sorted({name.split("/")[1] for name in names if name.startswith("agents/") and name.count("/") > 1})
    return {
        "made": made, "agents": agents, "replaced": [a for a in agents if (settings.agents_dir / a).exists()],
        "conversations": settings.state_dir.is_dir() and any(settings.state_dir.glob("*.dock.sqlite3")),
    }


def restore(settings: Settings, file: Path) -> Path | None:
    """Puts everything in its place. What was there before goes aside, into the folder that is returned. The caller holds the lock of the state folder."""
    aside = settings.state_dir / "trash" / f"{time.strftime('%Y%m%d-%H%M%S')}-before-restore"
    with opened(file) as packed:
        names = names_of(packed)
        settings.prepare_state()
        settings.agents_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=settings.state_dir, prefix="restore-", ignore_cleanup_errors=True) as scratch:
            for name in names:  # all of it first, so that a broken file changes nothing here
                path = Path(scratch, *PurePosixPath(name).parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with packed.open(name) as source, path.open("xb") as target:
                        shutil.copyfileobj(source, target)
                except (zipfile.BadZipFile, OSError, EOFError) as error:
                    raise FileProblem(f"{name} could not be read from the backup or written here") from error
                mode = packed.getinfo(name).external_attr >> 16
                path.chmod(0o600 if name.startswith("state/") else 0o755 if mode & 0o100 else 0o644)
            for part, root in (("agents", settings.agents_dir), ("state", settings.state_dir)):
                new = Path(scratch) / part
                going = [root / one.name for one in new.iterdir() if (root / one.name).exists()] if new.is_dir() else []
                if part == "state":  # conversations of here and there do not mix
                    going = [one for one in root.iterdir() if one.name not in AGAIN and not one.name.startswith(OLD) and one != Path(scratch)]
                for one in going:
                    (aside / part).mkdir(parents=True, exist_ok=True)
                    system.retry(system.move, one, aside / part / one.name)
                for one in sorted(new.iterdir()) if new.is_dir() else []:
                    system.retry(system.move, one, root / one.name)
    return aside if aside.is_dir() else None
