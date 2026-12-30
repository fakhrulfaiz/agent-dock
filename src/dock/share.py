"""What other people may open of an agent, on the port of the web apps: a chat at /<agent>/chat/, and its own page at /<agent>/app/. See docs/share.md and docs/design/share.md.

Who may open it is a choice of the person here, kept in the state folder and never in agent.yaml: code from elsewhere must not open itself.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from dock import prices
from dock.agents import Agent

FILE = "shares.sqlite3"
WAYS = ("password", "anyone")
VISITOR, DAY = 20, 200  # messages a day, unless the person says otherwise
SHORTEST = 8  # letters of a password
TRIES, ALL_TRIES, WITHIN = 10, 100, 15 * 60  # wrong passwords from one address, and from all together, in so many seconds
COOKIE = "dock_visitor"
COOKIE_SECONDS = 30 * 24 * 3600
ADDRESS = re.compile(r"https?://(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::\d{1,5})?")


def page_of(agent_id: str) -> str:
    """The name under which the agent's own page is kept, beside the one of its chat."""
    return f"{agent_id}/app"


class Shares:
    def __init__(self, state_dir: Path) -> None:
        self.path = state_dir / FILE
        self.wrong: dict[tuple[str, str], list[float]] = {}  # by agent and address

    def opened(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE IF NOT EXISTS shares (agent TEXT PRIMARY KEY, who TEXT, salt TEXT, hash TEXT, key TEXT, visitor INTEGER, day INTEGER)")
        db.execute("CREATE TABLE IF NOT EXISTS counts (agent TEXT, day TEXT, visitor TEXT, many INTEGER, PRIMARY KEY (agent, day, visitor))")
        db.execute("CREATE TABLE IF NOT EXISTS said (name TEXT PRIMARY KEY, value TEXT)")
        return db

    # ---------- what the person chose ----------

    def of(self, agent_id: str) -> dict | None:
        if not self.path.exists():
            return None
        with closing(self.opened()) as db:
            row = db.execute("SELECT * FROM shares WHERE agent=?", (agent_id,)).fetchone()
        return dict(row) if row else None

    def any(self) -> bool:
        if not self.path.exists():
            return False
        with closing(self.opened()) as db:
            return db.execute("SELECT 1 FROM shares").fetchone() is not None

    def set(self, agent_id: str, who: str, password: str | None, visitor: int, day: int) -> None:
        """A new password, or another way in, signs out everybody who is in."""
        before = self.of(agent_id) or {}
        salt, hashed, key = before.get("salt") or "", before.get("hash") or "", before.get("key") or ""
        if password is not None:
            salt = secrets.token_hex(16)
            hashed = _slow(password, salt)
        if password is not None or before.get("who") != who:
            key = secrets.token_hex(32)
        with closing(self.opened()) as db:
            db.execute("INSERT OR REPLACE INTO shares VALUES (?,?,?,?,?,?,?)", (agent_id, who, salt, hashed, key, visitor, day))

    def forget(self, agent_id: str) -> None:
        if self.path.exists():
            with closing(self.opened()) as db:
                db.execute("DELETE FROM shares WHERE agent=?", (agent_id,))
                db.execute("DELETE FROM counts WHERE agent=?", (agent_id,))

    def forget_all(self, agent_id: str) -> None:
        self.forget(agent_id)
        self.forget(page_of(agent_id))

    def address(self) -> str:
        """Where people reach the port of the web apps, when the person said so on the page."""
        if not self.path.exists():
            return ""
        with closing(self.opened()) as db:
            row = db.execute("SELECT value FROM said WHERE name='address'").fetchone()
        return row["value"] if row else ""

    def set_address(self, value: str) -> None:
        with closing(self.opened()) as db:
            db.execute("INSERT OR REPLACE INTO said VALUES ('address', ?)", (value,))

    # ---------- who comes ----------

    def admits(self, share: dict, password: str, address: str) -> bool | None:
        """None: too many wrong ones, so nothing is looked at for a while."""
        now, agent_id = time.monotonic(), share["agent"]
        for key, times in list(self.wrong.items()):
            if left := [at for at in times if now - at < WITHIN]:
                self.wrong[key] = left
            else:
                del self.wrong[key]
        if len(self.wrong.get((agent_id, address), ())) >= TRIES or sum(len(times) for (agent, _), times in self.wrong.items() if agent == agent_id) >= ALL_TRIES:
            return None
        if hmac.compare_digest(_slow(password, share["salt"]), share["hash"]):
            self.wrong.pop((agent_id, address), None)
            return True
        self.wrong.setdefault((agent_id, address), []).append(now)
        return False

    @staticmethod
    def pass_for(share: dict) -> str:
        """A cookie for a new visitor. It is signed, so that nobody makes one, and holds after a restart."""
        secret = secrets.token_urlsafe(24)
        return f"{secret}.{_signed(share, secret)}"

    @staticmethod
    def visitor(share: dict, cookie: str | None) -> str | None:
        """Which visitor this is, under a name that does not open anything."""
        secret, _, signed = (cookie or "").partition(".")
        if not secret or not hmac.compare_digest(signed.encode(), _signed(share, secret).encode()):
            return None
        return hashlib.sha256(secret.encode()).hexdigest()[:32]

    def count(self, share: dict, visitor: str) -> str | None:
        """Counts one message, or says why there may be no more today."""
        today, agent_id = time.strftime("%Y-%m-%d"), share["agent"]
        with closing(self.opened()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute("DELETE FROM counts WHERE day<>?", (today,))
                mine = db.execute("SELECT many FROM counts WHERE agent=? AND visitor=?", (agent_id, visitor)).fetchone()
                every = db.execute("SELECT SUM(many) AS many FROM counts WHERE agent=?", (agent_id,)).fetchone()["many"] or 0
                if mine and mine["many"] >= share["visitor"]:
                    return "You have sent all messages for today"
                if every >= share["day"]:
                    return "This chat has had all its messages for today"
                db.execute("INSERT INTO counts VALUES (?,?,?,1) ON CONFLICT DO UPDATE SET many=many+1", (agent_id, today, visitor))
            finally:
                db.execute("COMMIT")
        return None

    def used(self, agent_id: str) -> int:
        """Messages of today."""
        if not self.path.exists():
            return 0
        with closing(self.opened()) as db:
            return db.execute("SELECT SUM(many) AS many FROM counts WHERE agent=? AND day=?", (agent_id, time.strftime("%Y-%m-%d"))).fetchone()["many"] or 0


def _slow(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def _signed(share: dict, secret: str) -> str:
    return hmac.new(bytes.fromhex(share["key"]), f"{share['agent']}.{secret}".encode(), hashlib.sha256).hexdigest()


def hindrance(agent: Agent, who: str, page: bool = False) -> str | None:
    """Why this agent cannot be shared like that. For the chat it is asked again for each visitor, as agent.yaml may change in between. `page`: its own."""
    if agent.problem:
        return "This agent does not load"
    if agent.takes and not page:
        return "This agent takes fields, and the chat has only a text"
    if who != "anyone":
        return None
    if agent.program or agent.folder:
        return "This agent can run commands and read files here, so it needs a password"
    limits = agent.limits.effective()
    if not limits.tokens and not limits.money:
        return "Anyone needs a limit in tokens or money"
    if not limits.tokens and agent.model and prices.prices.of(agent.model) is None:
        return f"The limit in money has no effect, as {agent.model} has no price"
    return None
