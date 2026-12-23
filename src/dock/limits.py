"""How long an agent may work on one message, how many tokens it may use in a day, and how much money in a month. See docs/limits.md.

With a connection each request to the model is checked before it is passed on, so an agent in a loop stops at its next one. The tokens
of an agent that asks its model itself are known only after a message, so there only the next message can be refused.
"""

from __future__ import annotations

import asyncio
import math
import os
import sqlite3
import time
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path

from dock.prices import Price, prices

DAYS = 40  # that are kept
MONTHS = 400  # days for which money is kept
OUTPUT = 4096  # tokens an answer is expected to take at most, when the request does not say


@dataclass(frozen=True)
class Limits:
    """What `limits` in agent.yaml says. None: nothing is said. 0: no limit."""

    minutes: float | None = None  # for one message; the time it waits for a person does not count
    tokens: int | None = None  # for one day, both ways together
    money: float | None = None  # US dollars for one month
    at_once: int | None = None  # messages it works on at the same time
    waiting: int | None = None  # messages that may wait for their turn; more are refused. 0: none may wait

    def effective(self) -> Limits:
        """With the usual limits where the agent says nothing, and None where there is none."""
        general = usual()
        minutes = general.minutes if self.minutes is None else self.minutes
        tokens = general.tokens if self.tokens is None else self.tokens
        money = general.money if self.money is None else self.money
        return Limits(minutes or None, tokens or None, money or None, self.at_once, self.waiting)

    def for_page(self) -> dict:
        return asdict(self)


def read(value) -> Limits:
    if value is None:
        return Limits()
    if not isinstance(value, dict) or set(value) - {"minutes", "tokens", "money", "at_once", "waiting"}:
        raise ValueError("limits in agent.yaml takes minutes, tokens, money, at_once and waiting, such as {minutes: 10, tokens: 200000, money: 5}")
    minutes, tokens, money = value.get("minutes"), value.get("tokens"), value.get("money")
    if minutes is not None and (isinstance(minutes, bool) or not isinstance(minutes, int | float) or not 0 <= minutes < math.inf):
        raise ValueError("minutes under limits in agent.yaml must be a number, or 0 for no limit")
    if tokens is not None and (isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0):
        raise ValueError("tokens under limits in agent.yaml must be a whole number, or 0 for no limit")
    if money is not None and (isinstance(money, bool) or not isinstance(money, int | float) or not 0 <= money < math.inf):
        raise ValueError("money under limits in agent.yaml must be a number of US dollars for one month, or 0 for no limit")
    at_once, waiting = value.get("at_once"), value.get("waiting")
    if at_once is not None and (isinstance(at_once, bool) or not isinstance(at_once, int) or at_once < 1):
        raise ValueError("at_once under limits in agent.yaml must be a whole number, 1 or more")
    if waiting is not None and (isinstance(waiting, bool) or not isinstance(waiting, int) or waiting < 0):
        raise ValueError("waiting under limits in agent.yaml must be a whole number, or 0 when no message may wait")
    return Limits(minutes, tokens, money, at_once, waiting)


def usual() -> Limits:
    """For agents that say nothing themselves."""
    try:
        minutes, tokens = float(os.environ.get("DOCK_RUN_MINUTES") or 0), int(os.environ.get("DOCK_DAY_TOKENS") or 0)
        money = float(os.environ.get("DOCK_MONTH_MONEY") or 0)
        if not 0 <= minutes < math.inf or tokens < 0 or not 0 <= money < math.inf:
            raise ValueError
    except ValueError:
        raise SystemExit("DOCK_RUN_MINUTES, DOCK_DAY_TOKENS and DOCK_MONTH_MONEY must be numbers, 0 or more") from None
    return Limits(minutes or None, tokens or None, money or None)


class Full(Exception):
    """So many work and wait already that one more may not."""


class Gate:
    """Who may work now: first come, first served. The number may change while some wait."""

    def __init__(self) -> None:
        self.working, self.most = 0, None
        self.line: deque[asyncio.Future] = deque()

    @property
    def waiting(self) -> int:
        return len(self.line)

    async def enter(self, most: int | None, waiting: int | None) -> None:
        self.most = most
        self._let_in()
        if not self.line and (most is None or self.working < most):
            self.working += 1
            return
        if waiting is not None and self.waiting >= waiting:
            raise Full
        turn = asyncio.get_running_loop().create_future()
        self.line.append(turn)
        try:
            await turn
        except asyncio.CancelledError:
            if turn.done() and not turn.cancelled():
                self.leave()  # it was let in at the last moment
            else:
                self.line.remove(turn)
            raise

    def leave(self) -> None:
        self.working -= 1
        self._let_in()

    def _let_in(self) -> None:
        while self.line and (self.most is None or self.working < self.most):
            turn = self.line.popleft()
            if not turn.done():
                self.working += 1
                turn.set_result(None)


def too_much(name: str, working: int, waiting: int) -> str:
    waits = f", and {waiting} {'waits' if waiting == 1 else 'wait'} already" if waiting else ""
    return f"{name} has enough to do: it works on {working} message{'' if working == 1 else 's'}{waits}. Try again later"


def too_long(name: str, minutes: float) -> str:
    return f"{name} was stopped: it worked longer than {minutes:g} minute{'' if minutes == 1 else 's'}"


NO_PRICE = "There is no price for the model {model}, so the limit in money of {name} {so}. Set the price under Keys and accounts"
NEARLY = 0.8  # of a limit, from where on a person is told


def dollars(amount: float) -> str:
    return f"{amount:,.2f}" if amount >= 0.01 else f"{amount:g}"


def tokens_of(usage: dict) -> int:
    return sum(usage.get(name) or 0 for name in ("input_tokens", "output_tokens"))


class Reserved:
    """Tokens and money kept free for one request that is under way."""

    def __init__(self, book: Book, who: str, guess: dict, price: Price | None) -> None:
        self.book, self.who, self.price, self.open = book, who, price, True
        self.tokens, self.money = tokens_of(guess), price.cost(guess) if price else 0
        self._keep(1)

    def _keep(self, sign: int) -> None:
        tokens, money = self.book.reserved.get(self.who, (0, 0))
        self.book.reserved[self.who] = (tokens + sign * self.tokens, money + sign * self.money)

    def settle(self, usage: dict | None) -> float | None:
        """Returns what it cost, when its price is known."""
        if not self.open:
            return None
        self.open = False
        self._keep(-1)
        if not usage:
            return None
        self.book.add(self.who, tokens_of(usage))
        cost = self.price.cost(usage) if self.price else None
        self.book.pay(self.who, cost or 0)
        return cost


@dataclass(frozen=True)
class Budget:
    """The tokens of one agent for a day, and its money for a month. Without limits they are only counted."""

    book: Book
    who: str
    most: Limits
    name: str = "This agent"

    def problem(self) -> str | None:
        """Why it may not ask its model any more."""
        tokens, money = self.book.reserved.get(self.who, (0, 0))
        if self.most.tokens and self.book.used(self.who) + tokens >= self.most.tokens:
            return f"{self.name} has used its {self.most.tokens:,} tokens for today. It goes on tomorrow, or with a higher limit in its settings"
        if self.most.money and self.book.paid(self.who) + money >= self.most.money:
            return f"{self.name} has used its {dollars(self.most.money)} US dollars for this month. It goes on next month, or with a higher limit in its settings"
        return None

    def warning(self) -> str | None:
        """That a limit is reached, or nearly. What only is kept free for a request under way does not count."""
        tokens, money = self.book.used(self.who), self.book.paid(self.who)
        if (self.most.tokens and tokens >= self.most.tokens) or (self.most.money and money >= self.most.money):
            return self.problem()
        if self.most.money and money >= NEARLY * self.most.money:
            return f"{self.name} has used {min(99, round(100 * money / self.most.money))}% of its {dollars(self.most.money)} US dollars for this month"
        if self.most.tokens and tokens >= NEARLY * self.most.tokens:
            return f"{self.name} has used {min(99, round(100 * tokens / self.most.tokens))}% of its {self.most.tokens:,} tokens for today"
        return None

    def count(self, usage: dict | None, model: str | None = None, cost: dict | None = None) -> dict | None:
        """What an agent says it used, when its requests do not pass through here. Returns what that cost: as it says itself, else with the price of its model."""
        if usage:
            self.book.add(self.who, tokens_of(usage))
        paid = cost if cost and cost["currency"] == "USD" else cost_of(usage, model)
        if paid:
            self.book.pay(self.who, paid["amount"])
        return cost or paid

    def reserve(self, guess: dict, model: str | None) -> Reserved:
        """The last request may take more than there was, as nobody knows before how long an answer gets. Raises OverBudget."""
        price = prices.of(model)
        if self.most.money and price is None:
            raise OverBudget(NO_PRICE.format(model=(model or "it asked")[:100], name=self.name, so="cannot be checked"))
        if problem := self.problem():
            raise OverBudget(problem)
        return Reserved(self.book, self.who, guess, price)


class OverBudget(Exception):
    """One sentence for a person."""


def cost_of(usage: dict | None, model: str | None) -> dict | None:
    price = prices.of(model) if usage else None
    return in_dollars(price.cost({"input_tokens": 0, **usage})) if price else None


def in_dollars(amount: float) -> dict:
    return {"amount": round(amount, 9), "currency": "USD"}


class Book:
    """The tokens of each agent and day, and its money of each month, kept over a restart. Before it is open, as for `dock check`, only in memory."""

    def __init__(self) -> None:
        self.reserved: dict[str, tuple[int, float]] = {}  # tokens and money
        self.db: sqlite3.Connection | None = None

    def open(self, state_dir: Path) -> None:
        self._use(str(state_dir / "tokens.sqlite3"))

    def _use(self, place: str) -> sqlite3.Connection:
        self.close()
        self.db = sqlite3.connect(place, isolation_level=None)
        self.db.executescript("PRAGMA journal_mode=WAL; CREATE TABLE IF NOT EXISTS used (agent TEXT, day TEXT, tokens INTEGER, PRIMARY KEY (agent, day));"
                              "CREATE TABLE IF NOT EXISTS paid (agent TEXT, month TEXT, money REAL, PRIMARY KEY (agent, month));")
        self.db.execute("DELETE FROM used WHERE day < ?", (time.strftime("%Y-%m-%d", time.localtime(time.time() - DAYS * 86400)),))
        self.db.execute("DELETE FROM paid WHERE month < ?", (time.strftime("%Y-%m", time.localtime(time.time() - MONTHS * 86400)),))
        return self.db

    def _db(self) -> sqlite3.Connection:
        return self.db or self._use(":memory:")

    def budget(self, who: str, most: Limits, name: str = "This agent") -> Budget:
        return Budget(self, who, most, name)

    def used(self, who: str) -> int:
        """Today, in the time zone of this computer."""
        row = self._db().execute("SELECT tokens FROM used WHERE agent=? AND day=?", (who, time.strftime("%Y-%m-%d"))).fetchone()
        return row[0] if row else 0

    def add(self, who: str, tokens: int) -> None:
        if tokens > 0:
            self._db().execute("INSERT INTO used VALUES (?,?,?) ON CONFLICT (agent, day) DO UPDATE SET tokens = tokens + excluded.tokens",
                               (who, time.strftime("%Y-%m-%d"), tokens))

    def paid(self, who: str) -> float:
        """This month, in US dollars."""
        row = self._db().execute("SELECT money FROM paid WHERE agent=? AND month=?", (who, time.strftime("%Y-%m"))).fetchone()
        return row[0] if row else 0

    def pay(self, who: str, money: float) -> None:
        if money > 0:
            self._db().execute("INSERT INTO paid VALUES (?,?,?) ON CONFLICT (agent, month) DO UPDATE SET money = money + excluded.money",
                               (who, time.strftime("%Y-%m"), money))

    def forget(self, who: str) -> None:
        for table in ("used", "paid"):
            self._db().execute(f"DELETE FROM {table} WHERE agent=? OR agent=?", (who, f"{who}/ask"))

    def close(self) -> None:
        if self.db is not None:
            self.db.close()
            self.db = None


book = Book()  # one for the program, as the keys are
