"""What was there before each step of a run, so that a later run can begin with it. For frameworks that keep only the end of a run.

The id of a step is the id of its run and a number, so the step itself says where to look. See `again` in docs/design/contract.md.
"""

from __future__ import annotations

import json
import sqlite3
import threading

MOST = 200  # runs, as many as the service shows
GONE = "What came before this step is no longer there, or the agent has changed too much"


class Gone(Exception):
    def __init__(self) -> None:
        super().__init__(GONE)


class Points:
    def __init__(self, path: str) -> None:
        self.file, self.lock = sqlite3.connect(path, check_same_thread=False, timeout=30), threading.Lock()
        with self.lock, self.file:
            self.file.execute("CREATE TABLE IF NOT EXISTS points (run TEXT PRIMARY KEY, conversation TEXT NOT NULL, kept TEXT NOT NULL)")

    def keep(self, run: str, conversation: str, kept: dict) -> None:
        with self.lock, self.file:
            self.file.execute("INSERT OR REPLACE INTO points VALUES (?, ?, ?)", (run, conversation, json.dumps(kept)))
            self.file.execute("DELETE FROM points WHERE rowid NOT IN (SELECT rowid FROM points ORDER BY rowid DESC LIMIT ?)", (MOST,))

    def find(self, again: dict) -> tuple[dict, str]:
        """What was kept of the run that has this step, and the number of the step in it."""
        run, _, number = again["step"].rpartition(".")
        with self.lock:
            found = self.file.execute("SELECT kept FROM points WHERE run = ? AND conversation = ?", (run, again["context"])).fetchone()
        if found is None:
            raise Gone
        return json.loads(found[0]), number

    def latest(self, conversation: str) -> dict | None:
        with self.lock:
            found = self.file.execute("SELECT kept FROM points WHERE conversation = ? ORDER BY rowid DESC LIMIT 1", (conversation,)).fetchone()
        return json.loads(found[0]) if found else None


def packed(lists: list[list]) -> list[dict]:
    """Lists that mostly begin like the one before them, as what is new in each."""
    before, found = [], []
    for one in lists:
        same = next((i for i, (a, b) in enumerate(zip(before, one)) if a != b), min(len(before), len(one)))
        found.append({"same": same, "new": one[same:]})
        before = one
    return found


def unpacked(parts: list[dict]) -> list[list]:
    found = []
    for part in parts:
        found.append([*(found[-1][:part["same"]] if found else []), *part["new"]])
    return found
