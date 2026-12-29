"""Files that the code of an agent writes into its own folder during a run, such as `open("out/report.md", "w")`. See docs/files.md.

The folder is looked at before and after, so this works for every framework and language. A copy is kept with the run, as the next run may write over
the file. Only the owner sees them: nobody decided to give them to the person who asked.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from dock import attachments
from dock.files import MAX_DEPTH, FileProblem, allowed, leads_out, made_by_tool

BY = "code"  # `by` of such a file, beside person and agent
MOST = 20  # files of one run
SEEN = 20_000  # a folder with more is not looked at
LEFT_OUT = (".log", ".lock", ".pyc", ".tmp", ".pid", ".bin", ".wal")  # what programs keep for themselves

Look = dict[str, tuple[int, int]]


def look(root: Path) -> Look | None:
    """When each file was changed, and its size. None when there are too many."""
    found: Look = {}
    for here, folders, names in os.walk(root):
        relative = Path(here).relative_to(root)
        folders[:] = [f for f in folders if allowed(f) and len(relative.parts) < MAX_DEPTH - 1 and not made_by_tool(os.path.join(here, f)) and not leads_out(os.path.join(here, f))]
        for name in names:
            if not allowed(name) or name.lower().endswith(LEFT_OUT):
                continue
            try:
                about = os.lstat(os.path.join(here, name))
            except OSError:  # it is gone by now
                continue
            if stat.S_ISREG(about.st_mode):
                found[(relative / name).as_posix()] = (about.st_mtime_ns, about.st_size)
        if len(found) > SEEN:
            return None
    return found


def taken(agent, before: Look | None, already: list[dict], place: Path, largest: int) -> tuple[list[dict], Look | None]:
    """Keeps a copy of what is new or changed since then, and says how the folder is now."""
    now = look(agent.directory) if before is not None else None
    if now is None:
        return [], None
    changed = sorted((path for path, about in now.items() if before.get(path) != about), key=lambda path: now[path][0])
    given = {(one["name"], one["size"]) for one in already if one["by"] == "agent"}
    room = MOST - sum(one["by"] == BY for one in already)
    kept = []
    for path in changed:
        if len(kept) >= room:
            break
        if (path.rsplit("/", 1)[-1], now[path][1]) in given:
            continue
        try:
            data = attachments.fetched(agent, path, largest)
        except (attachments.Refused, FileProblem, OSError):  # too large, or gone by now
            continue
        file = attachments.made(path, "", data)
        [entry] = attachments.save(place, [file], BY)
        kept.append({**entry, "name": path if len(path) <= 200 else entry["name"]})
    return kept, now
