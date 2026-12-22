"""What the service remembers about conversations: accepted messages, runs, open questions."""

from __future__ import annotations

import sqlite3
from pathlib import Path


class Ledger:
    def __init__(self, path: Path) -> None:
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            """
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS contexts (
              id TEXT PRIMARY KEY, waiting_task TEXT, question TEXT);
            CREATE TABLE IF NOT EXISTS messages (
              context TEXT, id TEXT, run TEXT, PRIMARY KEY (context, id));
            CREATE TABLE IF NOT EXISTS runs (
              id TEXT PRIMARY KEY, context TEXT, task TEXT, status TEXT, output TEXT);
            """
        )

    def context(self, context_id: str) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM contexts WHERE id=?", (context_id,)).fetchone()

    def run_of(self, context_id: str, message_id: str) -> sqlite3.Row | None:
        return self.db.execute(
            "SELECT runs.* FROM messages JOIN runs ON runs.id=messages.run "
            "WHERE messages.context=? AND messages.id=?",
            (context_id, message_id),
        ).fetchone()

    def accept(self, run_id: str, context_id: str, task_id: str, message_ids: list[str]) -> None:
        """Stored before the graph runs, in one step."""
        with self.db:
            self.db.execute("BEGIN")
            self.db.execute("INSERT OR IGNORE INTO contexts (id) VALUES (?)", (context_id,))
            self.db.execute("UPDATE contexts SET waiting_task=NULL, question=NULL WHERE id=?", (context_id,))
            self.db.execute("INSERT INTO runs VALUES (?,?,?,'running',NULL)", (run_id, context_id, task_id))
            self.db.executemany(
                "INSERT INTO messages VALUES (?,?,?)", [(context_id, m, run_id) for m in message_ids]
            )

    def finish(self, run_id: str, status: str, output: str | None = None) -> None:
        with self.db:
            self.db.execute("BEGIN")
            self.db.execute("UPDATE runs SET status=?, output=? WHERE id=?", (status, output, run_id))
            if status == "input_required":
                self.db.execute(
                    "UPDATE contexts SET question=?, waiting_task=(SELECT task FROM runs WHERE id=?) "
                    "WHERE id=(SELECT context FROM runs WHERE id=?)",
                    (output, run_id, run_id),
                )

    def stop_waiting(self, task_id: str) -> None:
        self.db.execute("UPDATE contexts SET waiting_task=NULL, question=NULL WHERE waiting_task=?", (task_id,))

    def fail_unfinished(self) -> list[str]:
        """Runs a previous service process left behind. Returns their task ids."""
        tasks = [r["task"] for r in self.db.execute("SELECT task FROM runs WHERE status='running'")]
        self.db.execute("UPDATE runs SET status='failed' WHERE status='running'")
        return tasks

    def close(self) -> None:
        self.db.close()
