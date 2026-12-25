"""Deletes what was kept for too long: conversations nobody used (DOCK_KEEP_DAYS) and the trash (DOCK_TRASH_DAYS)."""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path

log = logging.getLogger("dock")

# Where the frameworks and the adapters in worker/ keep a conversation, and the column that names it. A new way of saving goes here.
CHECKPOINTS = (("writes", "thread_id"), ("checkpoints", "thread_id"),  # LangGraph
               ("events", "session_id"), ("sessions", "id"),  # Google ADK
               ("sessions", "context"), ("talks", "context"),  # coding agents, agents elsewhere
               ("conversations", "id"), ("points", "conversation"))  # OpenAI Agents SDK, Pydantic AI, CrewAI
TASKS = (("tasks", "context_id"),)
# Not used since a time: all its runs ended before it, none runs, and no question waits. A run without any time counts as unknown.
UNUSED = ("SELECT context FROM runs GROUP BY context HAVING MAX(COALESCE(ended, started)) < ? AND SUM(status='running') = 0 "
          "AND context NOT IN (SELECT id FROM contexts WHERE waiting_task IS NOT NULL)")
TRASHED = re.compile(r"^(\d{8}-\d{6})(?!\d)")  # an entry of the trash begins with when it was moved there
COPIED = re.compile(r"\.(\d{8}-\d{6})$")  # a copy from before an update ends with it, see ledger.keep_copy
WORTH = 1 << 20  # free space in a file from which it is made smaller


def opened(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path, isolation_level=None, timeout=1)  # short: the service waits meanwhile, and there is a next time


def delete(path: Path, places: tuple[tuple[str, str], ...], context: str) -> None:
    if not path.is_file():
        return
    with closing(opened(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        for table, column in places:
            if any(row[1] == column for row in db.execute(f"PRAGMA table_info({table})")):
                db.execute(f"DELETE FROM {table} WHERE {column}=?", (context,))


def forget(state_dir: Path, agent: str, context: str, before: float) -> bool:
    """One conversation, if it is still unused. What an app began stays its own (`owners`): an agent in a sandbox still remembers it."""
    ledger = state_dir / f"{agent}.dock.sqlite3"
    with closing(opened(ledger)) as db:
        if not db.execute(f"SELECT 1 FROM ({UNUSED}) WHERE context=?", (before, context)).fetchone():
            return False
        # First what the framework saved: if that fails, the conversation is still listed and is tried again.
        delete(state_dir / f"{agent}.checkpoints.sqlite3", CHECKPOINTS, context)
        fenced = state_dir / f"{agent}.fence" / "data" / f"{agent}.checkpoints.sqlite3"
        if not fenced.is_symlink():  # the agent can write that folder
            delete(fenced, CHECKPOINTS, context)
        delete(state_dir / f"{agent}.tasks.sqlite3", TASKS, context)
        runs = [row[0] for row in db.execute("SELECT id FROM runs WHERE context=?", (context,))]
        with db:
            db.execute("BEGIN IMMEDIATE")
            for table, column in (("said", "context"), ("messages", "context"), ("runs", "context"), ("contexts", "id")):
                db.execute(f"DELETE FROM {table} WHERE {column}=?", (context,))
    for run in runs:
        shutil.rmtree(state_dir / f"{agent}.files" / run, ignore_errors=True)
    return True


def compact(path: Path) -> None:
    """SQLite keeps the space of what was deleted. Only when nothing of the agent runs: it locks the whole file."""
    if not path.is_file():
        return
    with closing(opened(path)) as db:
        free, pages, size = (db.execute(f"PRAGMA {name}").fetchone()[0] for name in ("freelist_count", "page_count", "page_size"))
        if free * size >= WORTH and free * 4 >= pages:
            db.execute("VACUUM")
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")


async def forget_unused(state_dir: Path, hosted: dict, before: float) -> int:
    """`hosted`: the agents that are in use now, as the service has them. It runs between two requests, so none starts while one is deleted."""
    gone = 0
    for ledger in state_dir.glob("*.dock.sqlite3"):
        agent = ledger.name.removesuffix(".dock.sqlite3")
        try:
            with closing(opened(ledger)) as db:
                unused = [row[0] for row in db.execute(UNUSED, (before,))]
        except sqlite3.Error as problem:  # of an older version, or in use just now: next time
            log.info("%s was not looked through: %s", ledger.name, problem)
            continue
        for context in unused:
            await asyncio.sleep(0)
            entry = hosted.get(agent)
            if entry and (context in entry.executor.busy or context in entry.executor.questions):
                continue
            try:
                gone += forget(state_dir, agent, context, before)
            except sqlite3.Error as problem:
                log.info("A conversation of %s was not deleted: %s", agent, problem)
        entry = hosted.get(agent)
        if entry and (entry.executor.runs or entry.executor.questions):
            continue
        for kind in ("dock", "checkpoints", "tasks"):
            try:
                compact(state_dir / f"{agent}.{kind}.sqlite3")
            except sqlite3.Error as problem:
                log.info("%s.%s.sqlite3 was not made smaller: %s", agent, kind, problem)
    return gone


def empty_old(state_dir: Path, before: float) -> None:
    """Entries of the trash and copies from before updates that are older. What is not named by its time stays."""
    for folder, named in ((state_dir / "trash", TRASHED), (state_dir / "before-update", COPIED)):
        if folder.is_symlink() or not folder.is_dir():
            continue
        for entry in folder.iterdir():
            if not (found := named.search(entry.name)):
                continue
            try:
                if time.mktime(time.strptime(found[1], "%Y%m%d-%H%M%S")) >= before:
                    continue
                if entry.is_symlink() or not entry.is_dir():
                    entry.unlink()  # a link itself, never what it points to
                else:
                    shutil.rmtree(entry)
            except (ValueError, OverflowError, OSError) as problem:
                log.info("%s stays in %s: %s", entry.name, folder.name, problem)
