"""Newer code of an agent that came from a Git address: what changed there, beside what the person changed here.

Both commits are made into an agent as when it was brought in, so that what agent-dock adds itself is not a difference.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from dock import files
from dock.agents import Agent
from dock.files import FileProblem

LINE = re.compile(r"# From (\S+) at ([0-9a-f]{40}|[0-9a-f]{64})(?:, folder ([^\n]+?))?(?:, asked for (\S+))?")


@dataclass(frozen=True)
class Origin:
    """Where an agent came from. It is the first line of its agent.yaml, for people who open it later."""

    address: str
    commit: str
    folder: str = ""
    ref: str = ""  # the branch, tag or commit that was asked for

    @property
    def line(self) -> str:
        return f"# From {self.address} at {self.commit}{f', folder {self.folder}' if self.folder else ''}{f', asked for {self.ref}' if self.ref else ''}\n"

    @property
    def about(self) -> dict:
        return asdict(self)


def origin_of(agent: Agent) -> Origin | None:
    try:
        first = files.read(agent.directory, "agent.yaml")["text"].partition("\n")[0].rstrip("\r")
    except FileProblem:
        return None
    found = LINE.fullmatch(first)
    return Origin(found[1], found[2], found[3] or "", found[4] or "") if found else None


def without_line(text: str) -> str:
    first, _, rest = text.partition("\n")
    return rest if LINE.fullmatch(first.rstrip("\r")) else text


def texts_of(root: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Its texts by path, and the versions of the files that are none."""
    texts, others = {}, {}
    for one in files.listing(root):
        try:
            texts[one["path"]] = files.read(root, one["path"])["text"]
        except FileProblem as problem:
            if problem.status == 415:
                others[one["path"]] = files.version_of((root / one["path"]).read_bytes())
    return texts, others


def compare(agent: Agent, base: Path, theirs: Path, origin: Origin) -> dict:
    """What changed between the two folders, for the agent as it is now. `yours` is what the person did with the same file:
    `same` nothing, `merged` other lines, so that both fit, `changed` the same lines, so that one of the two has to go."""
    (old, old_others), (new, new_others), (mine, _) = texts_of(base), texts_of(theirs), texts_of(agent.directory)
    found = []
    for path in sorted({*old, *new}, key=lambda p: (p != "agent.yaml", p)):
        before = mine.get(path)
        now = without_line(before) if path == "agent.yaml" and before is not None else before
        if old.get(path) == new.get(path) or now == new.get(path):
            continue
        after, yours = new.get(path), "same"
        if now != old.get(path):
            merged = merge(now, old[path], after) if None not in (now, old.get(path), after) else None
            after, yours = (after, "changed") if merged is None else (merged, "merged")
        if after is not None and path == "agent.yaml":
            after = origin.line + after
        found.append({
            "path": path, "version": files.version_of(before.encode()) if before is not None else None, "before": before or "",
            "after": after, "becomes": files.version_of(after.encode()) if after is not None else None, "yours": yours,
        })
    return {"changes": found, "others": sorted(p for p in {*old_others, *new_others} if old_others.get(p) != new_others.get(p))}


def merge(mine: str, base: str, theirs: str) -> str | None:
    """Both changes in one text, or None when they are in the same lines."""
    git = shutil.which("git")
    if git is None:
        return None
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        for name, text in (("mine", mine), ("base", base), ("theirs", theirs)):
            (Path(scratch) / name).write_bytes(text.encode())
        done = subprocess.run([git, "merge-file", "-p", "mine", "base", "theirs"], cwd=scratch, capture_output=True, stdin=subprocess.DEVNULL)
    return done.stdout.decode() if done.returncode == 0 else None


def take(agent: Agent, found: dict, shown, origin: Origin, trash: Path) -> list[dict]:
    """Puts the files that a person chose into the agent, if they are still those that were shown. The rest stays as it is."""
    changes = {c["path"]: c for c in found["changes"]}
    if not isinstance(shown, dict) or any(path not in changes or seen != [changes[path]["version"], changes[path]["becomes"]] for path, seen in shown.items()):
        raise FileProblem("The files were changed meanwhile. Look again", 409)
    chosen = [changes[path] for path in shown]
    if any(c["path"] == "agent.yaml" and c["after"] is None for c in chosen):
        raise FileProblem("An agent needs its agent.yaml, and the newer code has none")
    if "agent.yaml" not in shown:  # only where it is from, so that the next look begins here
        about = files.read(agent.directory, "agent.yaml")
        chosen.append({"path": "agent.yaml", "version": about["version"], "after": origin.line + without_line(about["text"])})
    files.apply(agent.directory, chosen, trash)
    return chosen
