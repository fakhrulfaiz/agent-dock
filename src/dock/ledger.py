"""What the service remembers about conversations: accepted messages, runs, open questions."""

from __future__ import annotations

import json
import logging
import secrets
import shutil
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger("dock")

HISTORY = 200  # runs of an agent shown with their message and steps
MAX_MESSAGE = 100_000  # characters kept of it, to send it again
CUT_OFF = "agent-dock stopped while this was running. It was not started again"
TURNS = 30  # messages of one conversation that the page can bring back
# Added to the table since the first version; a run without `started` is from before that.
DETAILS = {
    "started": "REAL", "ended": "REAL", "message": "TEXT", "model": "TEXT", "usage": "TEXT", "steps": "TEXT",
    "place": "TEXT",  # the file and line that failed
    "ask": "TEXT",  # the choices of its question
    "version": "INTEGER",  # of the agent, see dock.versions
    "caller": "TEXT",  # the agent that asked for it, see dock.team
    "files": "TEXT",  # that came with it or that it gave, see dock.attachments
    "spent": "TEXT",  # what it cost and how full the conversation is, when the program says so
    "origin": "TEXT",  # the run it goes on from, and the step it began with. `only`: the one node that ran
    "calls": "TEXT",  # of models and tools, and what changed in the state, see dock.tracing
}
# What stays of every run, for dock.past. Beside `started` and the others, as an older agent-dock empties those of older runs.
KEPT = {
    "at": "REAL",  # when it began, or for the oldest when it ended
    "took": "REAL",  # seconds; 0 when it was refused, nothing when that is not known
    "tokens_in": "INTEGER", "tokens_out": "INTEGER", "tokens_cached": "INTEGER", "cost": "REAL", "currency": "TEXT",
    "source": "TEXT",  # who sent the message: page, a2a, json, app:<id>, agent:<id> …, `again` for the rest of an earlier run, or `only` for one node
    "source_name": "TEXT",
}
SHORTEST = 0.001  # a run that worked took longer than none
NUMBERS = """tokens_in=json_extract(usage, '$.input_tokens'), tokens_out=coalesce(json_extract(usage, '$.output_tokens'), 0 * json_extract(usage, '$.input_tokens')),
 tokens_cached=json_extract(usage, '$.cached_tokens'), cost=json_extract(spent, '$.cost.amount'), currency=json_extract(spent, '$.cost.currency')"""


def opened(row: sqlite3.Row | dict) -> dict:
    """A run as the page gets it."""
    run = {name: value for name, value in dict(row).items() if name != "calls" and (name not in KEPT or name in ("took", "source", "source_name"))}
    run["usage"], run["where"] = json.loads(run["usage"] or "null"), json.loads(run.pop("place") or "null")
    run["spent"], run["caller"] = json.loads(run["spent"] or "null"), json.loads(run["caller"] or "null")
    run["origin"] = json.loads(run["origin"] or "null")
    run["files"] = [{name: value for name, value in file.items() if name != "stored"} for file in json.loads(run["files"] or "[]")]
    if "steps" in run:
        run["steps"], run["ask"] = json.loads(run["steps"] or "[]"), json.loads(run["ask"] or "null")
    return run


def keep_copy(db: sqlite3.Connection, path: Path) -> None:
    """The file as it is before an update of agent-dock changes it, so the older version can be used again."""
    folder = path.with_name("before-update")
    folder.mkdir(exist_ok=True, mode=0o700)
    copy = sqlite3.connect(folder / f"{path.name}.{time.strftime('%Y%m%d-%H%M%S')}")
    try:
        db.backup(copy)
    finally:
        copy.close()


def forget_steps(db: sqlite3.Connection, before: float | None = None) -> int:
    """Deletes what went in and out of steps, of all runs or of those that began earlier, and says in how many runs there was something."""
    changed, before = [], before or time.time() + 1
    asked = {run for [run] in db.execute("SELECT id FROM runs WHERE calls IS NOT NULL AND started < ?", (before,))}
    for run, steps in db.execute("SELECT id, steps FROM runs WHERE steps LIKE '%\"g%' AND started < ?", (before,)):
        steps = json.loads(steps)
        if any("got" in step or "gave" in step for step in steps):
            changed.append((json.dumps([{k: v for k, v in step.items() if k not in ("got", "gave")} for step in steps]), run))
    if changed or asked:
        with db:
            db.execute("BEGIN")
            db.execute("UPDATE runs SET calls=NULL WHERE calls IS NOT NULL AND started < ?", (before,))
            db.executemany("UPDATE runs SET steps=? WHERE id=?", changed)
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return len(asked | {run for _, run in changed})


def forget_old(state_dir: Path, before: float) -> None:
    for path in state_dir.glob("*.dock.sqlite3"):
        db = sqlite3.connect(path, isolation_level=None)
        try:
            forget_steps(db, before)
        except sqlite3.Error as problem:  # of an older version, or in use just now: next time
            log.info("%s was not looked through: %s", path.name, problem)
        finally:
            db.close()


class Ledger:
    def __init__(self, path: Path, ended: Callable[[dict], None] | None = None) -> None:
        self.ended = ended  # is told about each run that has ended
        self.files = path.with_name(f"{path.name.partition('.')[0]}.files")
        self.path, self.opened_as = path, secrets.token_hex(4)
        older = path.exists()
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
            CREATE TABLE IF NOT EXISTS said (id INTEGER PRIMARY KEY, context TEXT, role TEXT, content TEXT);
            CREATE TABLE IF NOT EXISTS owners (context TEXT PRIMARY KEY, app TEXT);  -- conversations that apps began
            CREATE INDEX IF NOT EXISTS said_in ON said (context, id);
            """
        )
        have = {row["name"] for row in self.db.execute("PRAGMA table_info(runs)")}
        columns = DETAILS | KEPT
        missing = [name for name in columns if name not in have]
        if missing and older:
            keep_copy(self.db, path)
        for name in missing:
            self.db.execute(f"ALTER TABLE runs ADD COLUMN {name} {columns[name]}")
        self.db.executescript(
            """
            CREATE INDEX IF NOT EXISTS runs_in ON runs (context, status);
            CREATE INDEX IF NOT EXISTS runs_whole ON runs (id) WHERE started IS NOT NULL;  -- the latest, with their message and steps
            CREATE INDEX IF NOT EXISTS runs_kept ON runs (at, status, model, version, source, source_name, context, task,
              started, ended, took, tokens_in, tokens_out, tokens_cached, cost, currency);  -- all that totals need
            """
        )
        self._keep_numbers()

    def _keep_numbers(self) -> None:
        """For runs of an agent-dock that did not keep them. Whether the page or A2A sent a message is not known then."""
        self.db.execute(
            f"""UPDATE runs SET at=coalesce(started, ended), {NUMBERS},
            took=CASE WHEN ended=started THEN 0 ELSE max(ended-started, {SHORTEST}) END,
            source=CASE WHEN origin IS NOT NULL THEN 'again' WHEN caller IS NOT NULL THEN 'agent:' || json_extract(caller, '$.agent')
              ELSE (SELECT 'app:' || app FROM owners WHERE owners.context=runs.context) END,
            source_name=CASE WHEN origin IS NULL THEN json_extract(caller, '$.name') END
            WHERE at IS NULL AND coalesce(started, ended) IS NOT NULL"""
        )

    @property
    def mark(self) -> str:
        """Another one after each change."""
        return f"{self.opened_as}-{self.db.total_changes}"

    def context(self, context_id: str) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM contexts WHERE id=?", (context_id,)).fetchone()

    def belongs(self, context_id: str, app: str | None, begin: bool = False) -> bool:
        """Whether an app may use a conversation: only one it began itself. Without `app` it is the person, who may use all."""
        if app is None:
            return True
        row = self.db.execute("SELECT app FROM owners WHERE context=?", (context_id,)).fetchone()
        if row is None and begin and self.context(context_id) is None and not self.db.execute("SELECT 1 FROM runs WHERE context=?", (context_id,)).fetchone():
            self.db.execute("INSERT INTO owners VALUES (?,?)", (context_id, app))
            return True
        return row is not None and row["app"] == app

    def question_of(self, context_id: str) -> str | None:
        """The run whose question is open in a conversation."""
        row = self.db.execute("SELECT runs.id FROM contexts JOIN runs ON runs.task=contexts.waiting_task WHERE contexts.id=? AND runs.status='input_required' "
                              "ORDER BY runs.rowid DESC LIMIT 1", (context_id,)).fetchone()
        return row["id"] if row else None

    def context_of(self, task_id: str) -> str | None:
        row = self.db.execute("SELECT context FROM runs WHERE task=?", (task_id,)).fetchone()
        return row["context"] if row else None

    def run_of(self, context_id: str, message_id: str) -> sqlite3.Row | None:
        return self.db.execute(
            "SELECT runs.* FROM messages JOIN runs ON runs.id=messages.run "
            "WHERE messages.context=? AND messages.id=?",
            (context_id, message_id),
        ).fetchone()

    def run_for(self, context_id: str, message_id: str) -> dict | None:
        row = self.run_of(context_id, message_id)
        return opened(row) if row else None

    def accept(self, run_id: str, context_id: str, task_id: str, message_ids: list[str],
               message: str = "", model: str | None = None, version: int | None = None, caller: dict | None = None, files: list[dict] | None = None, origin: dict | None = None,
               source: tuple[str, str | None] | None = None) -> None:
        """Stored before the graph runs, in one step."""
        now, (sender, name) = time.time(), self._sender(caller, origin, source)
        with self.db:
            self.db.execute("BEGIN")
            self.db.execute("INSERT OR IGNORE INTO contexts (id) VALUES (?)", (context_id,))
            self.db.execute("UPDATE contexts SET waiting_task=NULL, question=NULL WHERE id=?", (context_id,))
            self.db.execute(
                "INSERT INTO runs (id, context, task, status, started, message, model, version, caller, files, origin, at, source, source_name) VALUES (?,?,?,'running',?,?,?,?,?,?,?,?,?,?)",
                (run_id, context_id, task_id, now, message[:MAX_MESSAGE], model, version, json.dumps(caller) if caller else None, json.dumps(files) if files else None, json.dumps(origin) if origin else None, now, sender, name),
            )
            self.db.executemany(
                "INSERT INTO messages VALUES (?,?,?)", [(context_id, m, run_id) for m in message_ids]
            )

    @staticmethod
    def _sender(caller: dict | None, origin: dict | None, source: tuple[str, str | None] | None) -> tuple[str | None, str | None]:
        return ("only" if "only" in origin else "again", None) if origin else (f"agent:{caller['agent']}", caller["name"]) if caller else source or (None, None)

    def keep_files(self, run_id: str, files: list[dict]) -> None:
        self.db.execute("UPDATE runs SET files=? WHERE id=?", (json.dumps(files), run_id))

    def file(self, run_id: str, file_id: str) -> tuple[dict, Path] | None:
        """What is known about a file of a run, and where it is."""
        row = self.db.execute("SELECT files FROM runs WHERE id=? AND started IS NOT NULL", (run_id,)).fetchone()
        entry = next((one for one in json.loads(row["files"] or "[]") if one["id"] == file_id), None) if row else None
        return (entry, self.files / run_id / entry["stored"]) if entry else None

    def refuse(self, run_id: str, context_id: str, task_id: str, message: str, problem: str,
               where: dict | None = None, caller: dict | None = None, source: tuple[str, str | None] | None = None) -> None:
        """A run that failed before the agent saw the message. The message may be sent again."""
        now, (sender, name) = time.time(), self._sender(caller, None, source)
        self.db.execute(
            "INSERT INTO runs (id, context, task, status, output, started, ended, message, place, at, took, source, source_name) "
            "VALUES (?,?,?,'failed',?,?,?,?,?,?,0,?,?)",
            (run_id, context_id, task_id, problem, now, now, message[:MAX_MESSAGE], json.dumps(where) if where else None, now, sender, name),
        )

    def record_cli(self, command: str, context_id: str, message: str, output: str, status: str, model: str | None,
                   usage: dict | None, spent: dict | None, started: float, ended: float) -> str:
        """Records a finished turn reported by an opt-in harness CLI."""
        run_id = secrets.token_hex(16)
        took = max(SHORTEST, ended - started) if ended >= started else SHORTEST
        t_in = usage.get("input_tokens") if isinstance(usage, dict) else None
        t_out = usage.get("output_tokens") if isinstance(usage, dict) else None
        t_cached = usage.get("cached_tokens") if isinstance(usage, dict) else None
        cost_obj = spent.get("cost") if isinstance(spent, dict) and isinstance(spent.get("cost"), dict) else None
        amount = cost_obj.get("amount") if cost_obj else None
        currency = cost_obj.get("currency") if cost_obj else None
        with self.db:
            self.db.execute("BEGIN")
            self.db.execute("INSERT OR IGNORE INTO contexts (id) VALUES (?)", (context_id,))
            self.db.execute(
                "INSERT INTO runs (id, context, task, status, output, started, ended, message, model, usage, spent, at, took, tokens_in, tokens_out, tokens_cached, cost, currency, source, source_name) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, context_id, run_id, status, output[:MAX_MESSAGE], started, ended, message[:MAX_MESSAGE], model,
                 json.dumps(usage) if usage else None, json.dumps(spent) if spent else None, started, took,
                 t_in, t_out, t_cached, amount, currency, f"cli:{command}", command),
            )
        return run_id

    def history(self, most: int = HISTORY) -> list[dict]:
        """The latest runs, newest first, without their steps and full reply."""
        rows = self.db.execute(
            "SELECT id, context, status, started, ended, substr(message, 1, 200) AS message, "
            "substr(output, 1, 200) AS output, model, usage, spent, place, version, caller, files, origin FROM runs WHERE started IS NOT NULL "
            "ORDER BY rowid DESC LIMIT ?", (most,),
        )
        return [opened(row) for row in rows]

    def details(self, run_id: str) -> dict | None:
        row = self.db.execute("SELECT * FROM runs WHERE id=? AND started IS NOT NULL", (run_id,)).fetchone()
        return opened(row) if row else None

    def calls(self, run_id: str) -> list[dict]:
        return [one for one in self.recorded(run_id) if one["kind"] != "state"]

    def recorded(self, run_id: str) -> list[dict]:
        """The calls, and with the kind `state` what changed in the state."""
        row = self.db.execute("SELECT calls FROM runs WHERE id=? AND started IS NOT NULL", (run_id,)).fetchone()
        return json.loads(row["calls"] or "[]") if row else []

    def size_of_recorded(self) -> int:
        """About how many characters are kept of steps, models, tools and states."""
        return self.db.execute("SELECT coalesce(sum(coalesce(length(steps), 0) + coalesce(length(calls), 0)), 0) FROM runs").fetchone()[0]

    def latest_of(self, task_id: str) -> dict | None:
        """The latest run of a task, which is what somebody who sent a message knows of it."""
        row = self.db.execute("SELECT * FROM runs WHERE task=? AND started IS NOT NULL ORDER BY rowid DESC", (task_id,)).fetchone()
        return opened(row) if row else None

    def conversations(self, most: int = 500) -> list[dict]:
        """Each conversation by its first message, the latest first."""
        rows = self.db.execute(
            "SELECT context AS id, message, MIN(rowid), COUNT(*) AS messages, (SELECT MAX(started) FROM runs AS r WHERE r.context=runs.context) AS latest "
            "FROM runs WHERE started IS NOT NULL GROUP BY context ORDER BY latest DESC LIMIT ?", (most,)
        ).fetchall()
        return [{"id": row["id"], "message": row["message"][:300], "messages": row["messages"], "latest": row["latest"]} for row in rows]

    def runs_in(self, context_id: str) -> list[dict]:
        """The latest runs of one conversation, oldest first."""
        rows = self.db.execute(
            "SELECT * FROM runs WHERE context=? AND started IS NOT NULL ORDER BY rowid DESC LIMIT ?", (context_id, TURNS)
        ).fetchall()
        return [opened(row) for row in reversed(rows)]

    def forget_recorded(self) -> int:
        return forget_steps(self.db)

    def remember(self, context_id: str, role: str, content: str) -> None:
        """Adds to the conversation of an agent that saves none itself. Kept whole, unlike `runs`."""
        self.db.execute("INSERT INTO said (context, role, content) VALUES (?,?,?)", (context_id, role, content))

    def conversation(self, context_id: str, exchanges: int = 50) -> list[dict]:
        """The latest messages and replies, oldest first."""
        rows = self.db.execute(
            "SELECT role, content FROM said WHERE context=? ORDER BY id DESC LIMIT ?", (context_id, 2 * exchanges)
        ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def finish(self, run_id: str, status: str, output: str | None = None, usage: dict | None = None,
               steps: list[dict] | None = None, said: tuple[str, str] | None = None,
               where: dict | None = None, ask: dict | None = None, spent: dict | None = None, calls: list[dict] | None = None) -> None:
        """`said`: the message and the whole reply, when they belong in the conversation kept here."""
        now = time.time()
        with self.db:
            self.db.execute("BEGIN")
            self.db.execute(
                "UPDATE runs SET status=?, output=?, ended=?, usage=?, steps=?, place=?, ask=?, spent=?, calls=? WHERE id=?",
                (status, output, now, *(json.dumps(v) if v else None for v in (usage, steps, where, ask, spent, calls)), run_id),
            )
            self.db.execute(f"UPDATE runs SET took=max(ended-started, {SHORTEST}), {NUMBERS} WHERE id=?", (run_id,))
            if said is not None:
                [context_id] = self.db.execute("SELECT context FROM runs WHERE id=?", (run_id,)).fetchone()
                self.remember(context_id, "user", said[0])
                self.remember(context_id, "assistant", said[1])
            # Older rows stay, so that a repeated message is still known, and with their numbers, but without the message and the steps.
            old = self.db.execute(
                "UPDATE runs SET started=NULL, message=NULL, steps=NULL, usage=NULL, place=NULL, ask=NULL, spent=NULL, caller=NULL, files=NULL, origin=NULL, calls=NULL WHERE started IS NOT NULL AND id NOT IN "
                "(SELECT id FROM runs WHERE started IS NOT NULL ORDER BY rowid DESC LIMIT ?) RETURNING id", (HISTORY,),
            ).fetchall()
            if status == "input_required":
                self.db.execute(
                    "UPDATE contexts SET question=?, waiting_task=(SELECT task FROM runs WHERE id=?) "
                    "WHERE id=(SELECT context FROM runs WHERE id=?)",
                    (output, run_id, run_id),
                )
        for row in old:
            shutil.rmtree(self.files / row["id"], ignore_errors=True)
        if self.ended and (run := self.details(run_id)):
            self.ended(run)

    def stop_waiting(self, task_id: str) -> None:
        self.db.execute("UPDATE contexts SET waiting_task=NULL, question=NULL WHERE waiting_task=?", (task_id,))

    def close_question(self, task_id: str, status: str, text: str | None) -> None:
        """Nobody can answer it any more."""
        with self.db:
            self.db.execute("BEGIN")
            self.db.execute("UPDATE runs SET status=?, output=? WHERE task=? AND status='input_required'", (status, text, task_id))
            self.stop_waiting(task_id)

    def questions(self, held: bool = False) -> list[str]:
        """The tasks that wait for an answer. `held`: only those whose question holds the process, whatever the kind."""
        rows = self.db.execute("SELECT waiting_task, (SELECT ask FROM runs WHERE task=waiting_task AND status='input_required') AS ask "
                               "FROM contexts WHERE waiting_task IS NOT NULL")
        return [r["waiting_task"] for r in rows if not held or (json.loads(r["ask"] or "null") or {}).get("tool")]

    def places_waiting(self) -> list[list[str]]:
        """For each open question that is saved and holds no process: the steps that wait for its answer, by their place in the picture."""
        rows = self.db.execute("SELECT steps, ask FROM runs JOIN contexts ON contexts.waiting_task=runs.task WHERE runs.status='input_required'")
        return [[step["path"] for step in json.loads(row["steps"] or "[]") if step["state"] == "waiting"] for row in rows if not (json.loads(row["ask"] or "null") or {}).get("tool")]

    def fail_unfinished(self) -> list[str]:
        """Runs a previous service process left behind. Returns their task ids."""
        tasks = [r["task"] for r in self.db.execute("SELECT task FROM runs WHERE status='running'")]
        self.db.execute("UPDATE runs SET status='failed', output=? WHERE status='running'", (CUT_OFF,))
        return tasks

    def close(self) -> None:
        self.db.close()
