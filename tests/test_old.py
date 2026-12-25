"""DOCK_KEEP_DAYS and DOCK_TRASH_DAYS: what goes, and above all what never does."""

import asyncio
import sqlite3
import time
from contextlib import closing
from types import SimpleNamespace

from dock import old
from dock.ledger import Ledger
from helpers import reply_of, wait_until
from samples import write_sample

DAY = 86400


def rows(path, sql: str) -> list:
    with closing(sqlite3.connect(path)) as db:
        return [row[0] for row in db.execute(sql)]


def test_only_conversations_that_are_over_and_old_go(tmp_path):
    path = tmp_path / "a.dock.sqlite3"
    ledger = Ledger(path)
    for context in ("old", "recent", "running", "waiting", "answering", "timeless"):
        ledger.accept(f"r-{context}", context, f"t-{context}", [f"m-{context}"], "hello")
        if context != "running":
            ledger.finish(f"r-{context}", "input_required" if context == "waiting" else "completed", "hi", said=("hello", "hi"))
    ledger.db.execute("UPDATE runs SET started=started-?, ended=ended-?", (30 * DAY, 30 * DAY))
    ledger.db.execute("UPDATE runs SET ended=? WHERE context='recent'", (time.time(),))
    ledger.db.execute("UPDATE runs SET started=NULL, ended=NULL WHERE context='timeless'")
    ledger.close()
    with closing(sqlite3.connect(tmp_path / "a.checkpoints.sqlite3")) as db, db:
        db.execute("CREATE TABLE conversations (id TEXT PRIMARY KEY)")
        db.executemany("INSERT INTO conversations VALUES (?)", [("old",), ("recent",), ("waiting",)])
    files = tmp_path / "a.files"
    for run in ("r-old", "r-recent"):
        (files / run).mkdir(parents=True)
    in_use = SimpleNamespace(executor=SimpleNamespace(busy={"answering": None}, questions={}, runs={"t": None}))

    assert asyncio.run(old.forget_unused(tmp_path, {"a": in_use}, time.time() - 7 * DAY)) == 1

    kept = ["answering", "recent", "running", "timeless", "waiting"]
    assert sorted(rows(path, "SELECT id FROM contexts")) == kept
    assert sorted(rows(path, "SELECT context FROM runs")) == kept
    assert "old" not in rows(path, "SELECT context FROM messages") + rows(path, "SELECT context FROM said")
    assert sorted(rows(tmp_path / "a.checkpoints.sqlite3", "SELECT id FROM conversations")) == ["recent", "waiting"]
    assert [one.name for one in files.iterdir()] == ["r-recent"]


def test_an_old_conversation_of_a_real_agent_goes_with_what_the_framework_saved(server, tmp_path):
    write_sample("langgraph", tmp_path / "agents")
    dock = server()
    for context in ("gone", "stays"):
        assert reply_of(dock.send("sample", context, "first")) == "got first"
    dock.stop()
    state = tmp_path / "state"
    with closing(sqlite3.connect(state / "sample.dock.sqlite3")) as db, db:
        db.execute("UPDATE runs SET started=started-?, ended=ended-? WHERE context='gone'", (8 * DAY, 8 * DAY))
    saved = lambda: [set(rows(state / f"sample.{kind}.sqlite3", f"SELECT {column} FROM {table}"))  # noqa: E731
                     for kind, table, column in (("checkpoints", "checkpoints", "thread_id"), ("tasks", "tasks", "context_id"), ("dock", "contexts", "id"))]
    assert saved() == [{"gone", "stays"}] * 3
    dock.extra = {"DOCK_KEEP_DAYS": "7"}
    dock.start()
    wait_until(lambda: saved() == [{"stays"}] * 3)
    assert dock.context("sample", "gone")["known"] is False


def test_only_entries_named_by_an_old_time_leave_the_trash(tmp_path):
    state, outside = tmp_path / "state", tmp_path / "outside"
    outside.mkdir()
    (outside / "file").write_text("mine")
    trash, copies = state / "trash", state / "before-update"
    old_one, new_one = "20200101-120000-abc123-a", f"{time.strftime('%Y%m%d-%H%M%S')}-abc123-a"
    for folder in (trash / old_one, trash / new_one, trash / "notes", trash / "20201399-999999-x", copies):
        folder.mkdir(parents=True)
    (trash / old_one / "link").symlink_to(outside, target_is_directory=True)
    (trash / "20200101-120000-link").symlink_to(outside, target_is_directory=True)
    for name in ("a.dock.sqlite3.20200101-120000", "a.dock.sqlite3"):
        (copies / name).write_text("x")

    old.empty_old(state, time.time() - DAY)

    assert sorted(one.name for one in trash.iterdir()) == sorted([new_one, "notes", "20201399-999999-x"])
    assert [one.name for one in copies.iterdir()] == ["a.dock.sqlite3"]
    assert (outside / "file").read_text() == "mine"
