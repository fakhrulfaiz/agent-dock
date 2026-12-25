"""Looking through the runs of one agent: search, filters, older ones, and totals. See "Runs" in docs/admin-page.md.

Everything here only reads, with a connection of its own, so it can work in a thread while the ledger writes.
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from starlette.requests import Request

from dock.ledger import HISTORY, opened

SOURCE = "dock_source"  # in the state of a call inside the service, as dock.team.CALLER
WAY = "x-dock-way"  # how our own programs say who they are
OURS = {"mcp", "terminal"}
UNKNOWN = "unknown"  # runs from before it was kept
MOST = 1000  # runs in one answer
MOST_DAYS = 400
MAX_WORDS = 200  # characters

# What became of a run. A question is answered when its conversation went on, and stopped when nobody can answer it any more.
STATE = """CASE WHEN r.status<>'input_required' THEN r.status
 WHEN EXISTS (SELECT 1 FROM contexts c WHERE c.id=r.context AND c.waiting_task=r.task)
  AND NOT EXISTS (SELECT 1 FROM runs l WHERE l.context=r.context AND l.rowid>r.rowid AND l.status='input_required') THEN 'input_required'
 WHEN EXISTS (SELECT 1 FROM runs l WHERE l.context=r.context AND l.rowid>r.rowid) THEN 'answered' ELSE 'cancelled' END"""

LISTED = f"""SELECT r.rowid AS number, r.id, r.context, r.status, {STATE} AS state, r.at AS started, r.ended, r.took, substr(r.message, 1, 200) AS message,
 substr(r.output, 1, 200) AS output, r.model, r.usage, r.spent, r.place, r.version, r.caller, r.files, r.origin, r.source, r.source_name,
 r.tokens_in, r.tokens_out, r.tokens_cached, r.cost, r.currency,
 EXISTS (SELECT 1 FROM runs e WHERE e.context=r.context AND e.rowid<r.rowid) AS follows FROM runs r"""


def came_from(request: Request, way: str) -> tuple[str, str | None]:
    """Who sends a message, and the name of an app."""
    if app := request.scope.get("app_id"):
        return f"app:{app}", request.scope.get("app_name")
    if (ours := request.headers.get(WAY)) in OURS:
        return ours, None
    origin = request.headers.get("origin")
    if way == "a2a" and origin and urlsplit(origin).netloc.lower() == request.headers.get("host", "").lower():
        return "page", None  # a browser says where it comes from; programs do not
    return way, None


@dataclass(frozen=True)
class Asked:
    """What a person looks for."""

    words: tuple[str, ...] = ()
    status: str | None = None
    model: str | None = None
    version: int | None = None
    source: str | None = None
    since: float | None = None

    @classmethod
    def read(cls, given: Mapping[str, str]) -> Asked:
        """Raises ValueError with one sentence."""
        text = given.get("q", "")
        if len(text) > MAX_WORDS:
            raise ValueError(f"Search for at most {MAX_WORDS} characters")
        return cls(tuple(text.casefold().split()), given.get("status") or None, given.get("model") or None,
                   whole(given, "version"), given.get("from") or None, moment("since", given["since"]) if given.get("since") else None)

    def where(self) -> tuple[str, list]:
        """The search comes last, as it has to read the most."""
        parts, values = ["r.at IS NOT NULL"], []
        if self.source == UNKNOWN:
            parts.append("r.source IS NULL")
        for test, value in (("r.model=?", self.model), ("r.version=?", self.version), ("r.source=?", None if self.source == UNKNOWN else self.source),
                            ("+r.at>=?", self.since), (f"{STATE}=?", self.status)):
            if value is not None:
                parts.append(test)
                values.append(value)
        if self.words:
            parts.append("has_words(r.message, r.output)")
        return " AND ".join(parts), values


def whole(given: Mapping[str, str], name: str, usual: int | None = None) -> int | None:
    if not given.get(name):
        return usual
    try:
        found = int(given[name])
    except ValueError:
        found = -1
    if not 0 <= found < 2**63:
        raise ValueError(f"{name} must be a whole number")
    return found


def moment(name: str, text: str) -> float:
    try:
        found = float(text)
    except ValueError:
        found = math.nan
    if not math.isfinite(found):
        raise ValueError(f"{name} must be in seconds since 1970")
    return found


def days_of(given: Mapping[str, str]) -> list[float]:
    """`days`: when each day begins, as only the person's computer knows its time zone."""
    days = [moment("days", one) for one in given.get("days", "").split(",") if one]
    if len(days) > MOST_DAYS or days != sorted(set(days)):
        raise ValueError(f"days must be at most {MOST_DAYS} times, the earliest first")
    return days


def reading(path: Path, words: tuple[str, ...] = ()) -> closing[sqlite3.Connection]:
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None, timeout=10)
    db.row_factory = sqlite3.Row

    def has_words(message: str | None, output: str | None) -> bool:
        text = f"{message or ''}\n{output or ''}".casefold()  # LIKE of SQLite knows capital letters only in English
        return all(word in text for word in words)

    db.create_function("has_words", 2, has_words, deterministic=True)
    db.execute("BEGIN")  # one moment for all that is read
    return closing(db)


def shown(row: sqlite3.Row) -> dict:
    """A run for the page. Of an older one the message, the steps and the files are gone, and `kept` is false."""
    run = dict(row)
    tokens, cost = [run.pop(name) for name in ("tokens_in", "tokens_out", "tokens_cached")], {"amount": run.pop("cost"), "currency": run.pop("currency")}
    run.pop("number", None)
    run = opened(run)
    if run["usage"] is None and tokens[0] is not None:
        run["usage"] = {"input_tokens": tokens[0], "output_tokens": tokens[1], **({"cached_tokens": tokens[2]} if tokens[2] else {})}
    if run["spent"] is None and cost["amount"] is not None:
        run["spent"] = {"cost": cost, "context": None}
    return {**run, "source": run["source"] or UNKNOWN, "follows": bool(run["follows"]), "kept": run["message"] is not None}


def listed(path: Path, given: Mapping[str, str]) -> dict:
    """The runs that match, newest first. `before`: only those older than this one. `through`: at least down to this one, to look again at what is shown."""
    asked = Asked.read(given)
    limit = min(MOST, max(1, whole(given, "limit", HISTORY)))
    where, values = asked.where()
    with reading(path, asked.words) as db:
        def number(name: str) -> int | None:
            if not (run := given.get(name)):
                return None
            if (row := db.execute("SELECT rowid FROM runs WHERE id=?", (run,)).fetchone()) is None:
                raise ValueError(f"There is no run {run[:80]}, which {name} names")
            return row[0]

        before, through = number("before"), number("through")
        if before is not None:
            where, values = f"{where} AND r.rowid<?", [*values, before]
        found, more = [], False
        for row in db.execute(f"{LISTED} WHERE {where} ORDER BY r.rowid DESC", values):
            if len(found) >= MOST or (len(found) >= limit and (through is None or row["number"] < through)):
                more = True
                break
            found.append(shown(row))
    return {"runs": found, "more": more}


def one(path: Path, run_id: str) -> dict | None:
    """A run with all that is kept of it."""
    with reading(path) as db:
        row = db.execute(f"{LISTED} WHERE r.id=? AND r.at IS NOT NULL", (run_id,)).fetchone()
        if row is None:
            return None
        rest = db.execute("SELECT task, message, output, steps, ask FROM runs WHERE id=?", (run_id,)).fetchone()
    return {**shown(row), **dict(rest), "steps": json.loads(rest["steps"] or "[]"), "ask": json.loads(rest["ask"] or "null")}


def totals(path: Path, given: Mapping[str, str]) -> dict:
    """What the runs that match come to, by day too, and what there is to choose from in all runs."""
    asked, days = Asked.read(given), days_of(given)
    where, values = asked.where()
    with reading(path, asked.words) as db:
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute(f"CREATE TEMP TABLE chosen AS SELECT r.at, {STATE} AS state, r.started, r.ended, r.took, r.tokens_in, r.tokens_out, r.tokens_cached, r.cost, r.currency FROM runs r WHERE {where}", values)
        # A run that was refused before the agent saw it took no time (0) and cost nothing. Of the oldest runs the time and tokens were thrown away (NULL).
        about = dict(db.execute(
            "SELECT count(*) AS runs, coalesce(sum(state='failed'), 0) AS failed, coalesce(sum(state='running'), 0) AS running, coalesce(sum(state<>'running' AND took IS NOT 0), 0) AS worked, "
            "min(at) AS first, count(nullif(took, 0)) AS timed, count(tokens_in) AS counted, sum(tokens_in) AS input_tokens, sum(tokens_out) AS output_tokens, sum(tokens_cached) AS cached_tokens FROM chosen"
        ).fetchone())
        timed = about["timed"]
        time_at = lambda offset, most=1: db.execute("SELECT avg(took) FROM (SELECT took FROM chosen WHERE took>0 ORDER BY took LIMIT ? OFFSET ?)", (most, offset)).fetchone()[0]  # noqa: E731
        usage = {name: about.pop(name) or 0 for name in ("input_tokens", "output_tokens", "cached_tokens")}
        costs = "SELECT currency, sum(cost) AS amount, count(*) AS runs FROM chosen WHERE cost IS NOT NULL"
        found = {
            **about, "usage": usage if about["counted"] else None,
            "median": time_at((timed - 1) // 2, 2 - timed % 2) if timed else None, "slow": time_at(math.ceil(timed * 0.95) - 1) if timed else None,
            "costs": [dict(row) for row in db.execute(f"{costs} GROUP BY currency ORDER BY runs DESC, currency")],
        }
        by_day = [{"start": begin, "runs": 0, "failed": 0, "costs": {}} for begin in days]
        if days:
            db.execute("CREATE TEMP TABLE days (number INTEGER PRIMARY KEY, begin REAL, finish REAL)")
            db.executemany("INSERT INTO days VALUES (?,?,?)", zip(range(len(days)), days, [*days[1:], 1e18], strict=True))
            db.execute("CREATE INDEX temp.by_time ON chosen (at, state, currency, cost)")
            for row in db.execute("SELECT number, currency, count(*) AS runs, sum(state='failed') AS failed, sum(cost) AS cost FROM days CROSS JOIN chosen ON at>=begin AND at<finish GROUP BY 1, 2"):
                day = by_day[row["number"]]
                day["runs"] += row["runs"]
                day["failed"] += row["failed"]
                if row["cost"] is not None:
                    day["costs"][row["currency"]] = row["cost"]
        kinds = db.execute(f"SELECT {STATE} AS state, r.model, r.version, r.source, max(r.source_name) AS name FROM runs r WHERE r.at IS NOT NULL GROUP BY 1, 2, 3, 4").fetchall()
    return {
        "totals": found, "days": by_day,
        "choices": {
            "status": sorted({row["state"] for row in kinds}), "model": sorted({row["model"] for row in kinds if row["model"]}),
            "version": sorted({row["version"] for row in kinds if row["version"] is not None}, reverse=True),
            "from": [{"id": source, "name": name} for source, name in sorted({row["source"] or UNKNOWN: row["name"] for row in sorted(kinds, key=lambda row: row["name"] or "")}.items())],
        },
    }
