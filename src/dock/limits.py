"""How long an agent may work on one message, and how many tokens it may use in a day. See docs/limits.md.

With a connection each request to the model is checked before it is passed on, so an agent in a loop stops at its next one. The tokens
of an agent that asks its model itself are known only after a message, so there only the next message can be refused.
"""

from __future__ import annotations

import math
import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

DAYS = 40  # that are kept
OUTPUT = 4096  # tokens an answer is expected to take at most, when the request does not say


@dataclass(frozen=True)
class Limits:
    """What `limits` in agent.yaml says. None: nothing is said. 0: no limit."""

    minutes: float | None = None  # for one message; the time it waits for a person does not count
    tokens: int | None = None  # for one day, both ways together

    def effective(self) -> Limits:
        """With the usual limits where the agent says nothing, and None where there is none."""
        general = usual()
        minutes = general.minutes if self.minutes is None else self.minutes
        tokens = general.tokens if self.tokens is None else self.tokens
        return Limits(minutes or None, tokens or None)

    def for_page(self) -> dict:
        return {"minutes": self.minutes, "tokens": self.tokens}


def read(value) -> Limits:
    if value is None:
        return Limits()
    if not isinstance(value, dict) or set(value) - {"minutes", "tokens"}:
        raise ValueError("limits in agent.yaml takes minutes and tokens, such as {minutes: 10, tokens: 200000}")
    minutes, tokens = value.get("minutes"), value.get("tokens")
    if minutes is not None and (isinstance(minutes, bool) or not isinstance(minutes, int | float) or not 0 <= minutes < math.inf):
        raise ValueError("minutes under limits in agent.yaml must be a number, or 0 for no limit")
    if tokens is not None and (isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0):
        raise ValueError("tokens under limits in agent.yaml must be a whole number, or 0 for no limit")
    return Limits(minutes, tokens)


def usual() -> Limits:
    """For agents that say nothing themselves."""
    try:
        minutes, tokens = float(os.environ.get("DOCK_RUN_MINUTES") or 0), int(os.environ.get("DOCK_DAY_TOKENS") or 0)
        if not 0 <= minutes < math.inf or tokens < 0:
            raise ValueError
    except ValueError:
        raise SystemExit("DOCK_RUN_MINUTES and DOCK_DAY_TOKENS must be numbers, 0 or more") from None
    return Limits(minutes or None, tokens or None)


def too_long(name: str, minutes: float) -> str:
    return f"{name} was stopped: it worked longer than {minutes:g} minute{'' if minutes == 1 else 's'}"


def used_up(name: str, tokens: int) -> str:
    return f"{name} has used its {tokens:,} tokens for today. It goes on tomorrow, or with a higher limit in its settings"


class Reserved:
    """Tokens kept free for one request that is under way."""

    def __init__(self, book: Book, who: str, guess: int) -> None:
        self.book, self.who, self.guess, self.open = book, who, guess, True
        book.reserved[who] = book.reserved.get(who, 0) + guess

    def settle(self, tokens: int) -> None:
        if self.open:
            self.open = False
            self.book.reserved[self.who] -= self.guess
            self.book.add(self.who, tokens)


@dataclass(frozen=True)
class Budget:
    """The tokens of one agent. `most` None: they are only counted."""

    book: Book
    who: str
    most: int | None

    def left(self) -> bool:
        return self.most is None or self.book.used(self.who) + self.book.reserved.get(self.who, 0) < self.most

    def count(self, usage: dict | None) -> None:
        """What an agent says it used, when its requests do not pass through here."""
        self.book.add(self.who, sum((usage or {}).get(name) or 0 for name in ("input_tokens", "output_tokens")))

    def reserve(self, guess: int) -> Reserved | None:
        """None: nothing is left. The last request may take more than there was, as nobody knows before how long an answer gets."""
        return Reserved(self.book, self.who, guess) if self.left() else None


class Book:
    """The tokens of each agent and day, kept over a restart. Before it is open, as for `dock check`, only in memory."""

    def __init__(self) -> None:
        self.reserved: dict[str, int] = {}
        self.db: sqlite3.Connection | None = None

    def open(self, state_dir: Path) -> None:
        self._use(str(state_dir / "tokens.sqlite3"))

    def _use(self, place: str) -> sqlite3.Connection:
        self.close()
        self.db = sqlite3.connect(place, isolation_level=None)
        self.db.executescript("PRAGMA journal_mode=WAL; CREATE TABLE IF NOT EXISTS used (agent TEXT, day TEXT, tokens INTEGER, PRIMARY KEY (agent, day));")
        self.db.execute("DELETE FROM used WHERE day < ?", (time.strftime("%Y-%m-%d", time.localtime(time.time() - DAYS * 86400)),))
        return self.db

    def _db(self) -> sqlite3.Connection:
        return self.db or self._use(":memory:")

    def budget(self, who: str, most: int | None) -> Budget:
        return Budget(self, who, most)

    def used(self, who: str) -> int:
        """Today, in the time zone of this computer."""
        row = self._db().execute("SELECT tokens FROM used WHERE agent=? AND day=?", (who, time.strftime("%Y-%m-%d"))).fetchone()
        return row[0] if row else 0

    def add(self, who: str, tokens: int) -> None:
        if tokens > 0:
            self._db().execute("INSERT INTO used VALUES (?,?,?) ON CONFLICT (agent, day) DO UPDATE SET tokens = tokens + excluded.tokens",
                               (who, time.strftime("%Y-%m-%d"), tokens))

    def forget(self, who: str) -> None:
        self._db().execute("DELETE FROM used WHERE agent=? OR agent=?", (who, f"{who}/ask"))

    def close(self) -> None:
        if self.db is not None:
            self.db.close()
            self.db = None


book = Book()  # one for the program, as the keys are
