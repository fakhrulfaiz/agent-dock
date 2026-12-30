"""The versions of an agent: a copy of its code whenever that changed, so that a run can say what it ran with, and a person can go back.

Only files that are code of its kind are kept, as an agent may write others into its folder itself. Only what `files.py` lets through, so no keys.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

from dock import files
from dock.agents import TEST_FILES, TESTS, Agent
from dock.files import FileProblem
from dock.kinds import KINDS

KEPT = 100  # of one agent
FIRST, OUTSIDE = "The first one", "Changed outside of agent-dock"

_lock = threading.Lock()
_seen: dict[Path, tuple[str, int]] = {}  # by the file of the versions: the agent's fingerprint, and its version


def place(state_dir: Path, agent_id: str) -> Path:
    return state_dir / f"{agent_id}.versions.sqlite3"


def opened(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None, timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS versions (number INTEGER PRIMARY KEY AUTOINCREMENT, made REAL, why TEXT, files TEXT);
        CREATE TABLE IF NOT EXISTS texts (version TEXT PRIMARY KEY, text TEXT);
    """)
    return db


def code_of(agent: Agent) -> dict[str, str]:
    """Its code as it is now, by path."""
    names = [f["path"] for f in files.listing(agent.directory)] if agent.kind.code else ["agent.yaml"]
    found = {}
    for path in names:
        if path == "agent.yaml" or path.endswith(agent.kind.sources) and path != TESTS and path.split("/")[0] not in (TEST_FILES, *agent.kind.apart):
            try:
                found[path] = files.read(agent.directory, path)["text"]
            except FileProblem:  # not text, or gone by now
                continue
    return found


def note(state_dir: Path, agent: Agent, why: str = OUTSIDE) -> int | None:
    """The number of the version the agent has now. Makes one when its code changed since the last."""
    if agent.framework not in KINDS:
        return None
    path, fingerprint = place(state_dir, agent.id), agent.fingerprint()
    with _lock:
        known = _seen.get(path)
        if known and known[0] == fingerprint and path.exists():
            return known[1]
        code = code_of(agent)
        named = {name: files.version_of(text.encode()) for name, text in code.items()}
        with closing(opened(path)) as db:
            last = db.execute("SELECT number, files FROM versions ORDER BY number DESC LIMIT 1").fetchone()
            if last and json.loads(last["files"]) == named:
                number = last["number"]
            else:
                db.execute("BEGIN")
                db.executemany("INSERT OR IGNORE INTO texts VALUES (?,?)", [(named[name], text) for name, text in code.items()])
                number = db.execute("INSERT INTO versions (made, why, files) VALUES (?,?,?)", (time.time(), why if last else FIRST, json.dumps(named))).lastrowid
                gone = db.execute("DELETE FROM versions WHERE number <= ?", (number - KEPT,)).rowcount
                if gone:
                    db.execute("DELETE FROM texts WHERE version NOT IN (SELECT value FROM versions, json_each(versions.files))")
                db.execute("COMMIT")
        _seen[path] = (fingerprint, number)
        return number


def listed(state_dir: Path, agent: Agent) -> list[dict]:
    """Newest first, each with the files that changed from the one before."""
    if not place(state_dir, agent.id).exists():
        return []
    now = note(state_dir, agent)
    with closing(opened(place(state_dir, agent.id))) as db:
        rows = [{**row, "files": json.loads(row["files"])} for row in map(dict, db.execute("SELECT * FROM versions ORDER BY number"))]
    before: dict = {}
    for row in rows:
        row["current"], after = row["number"] == now, row["files"]
        row["files"] = sorted((p for p in {*before, *after} if before.get(p) != after.get(p)), key=lambda p: (p != "agent.yaml", p))
        before = after
    return rows[::-1]


def difference(state_dir: Path, agent: Agent, number: int) -> dict:
    """What has to change for the agent to be as in that version."""
    now = note(state_dir, agent)
    with closing(opened(place(state_dir, agent.id))) as db:
        row = db.execute("SELECT files FROM versions WHERE number=?", (number,)).fetchone()
        if row is None:
            raise FileProblem("There is no such version", 404)
        wanted = {path: db.execute("SELECT text FROM texts WHERE version=?", (version,)).fetchone()["text"] for path, version in json.loads(row["files"]).items()}
    code = code_of(agent)
    return {"now": now, "changes": [
        {"path": path, "version": files.version_of(code[path].encode()) if path in code else None, "before": code.get(path, ""), "after": wanted.get(path)}
        for path in sorted({*code, *wanted}) if code.get(path) != wanted.get(path)
    ]}
