"""Tells apps that a message is done, at the address they gave. Kept on disk until the app has taken it, so also after a restart. See docs/use-from-your-app.md."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from dock.agents import Agent, load_agent

log = logging.getLogger("dock")

FILE = "tells.sqlite3"
PAUSES = (2, 10, 60, 300, 1800, *[7200] * 12)  # seconds after each try that failed: about a day in all
AT_ONCE = 8


class Tells:
    def __init__(self, state_dir: Path, agents_dir: Path, hosts: tuple[str, ...], host: Callable[[Agent], Awaitable]) -> None:
        self.path, self.agents_dir, self.hosts, self.host = state_dir / FILE, agents_dir, hosts, host
        self.news = asyncio.Event()
        self.db: sqlite3.Connection | None = None

    def _open(self) -> sqlite3.Connection:
        if self.db is None:
            self.db = sqlite3.connect(self.path, isolation_level=None, timeout=10)
            # `state` is empty while the agent works
            self.db.execute("CREATE TABLE IF NOT EXISTS tells (agent TEXT, conversation TEXT, message TEXT, address TEXT, state TEXT, tries INTEGER DEFAULT 0, due REAL DEFAULT 0,"
                            " PRIMARY KEY (agent, conversation, message, address))")
        return self.db

    def promise(self, agent: str, conversation: str, message: str, address: str) -> None:
        """Before the agent begins, so that a crash cannot lose it."""
        self._open().execute("INSERT OR REPLACE INTO tells (agent, conversation, message, address) VALUES (?,?,?,?)", (agent, conversation, message, address))

    def done(self, agent: str, conversation: str, message: str, state: str) -> None:
        self._open().execute("UPDATE tells SET state=?, due=? WHERE agent=? AND conversation=? AND message=? AND state IS NULL", (state, time.time(), agent, conversation, message))
        self.news.set()

    async def forever(self) -> None:
        if not self.path.exists() and not self.hosts:
            return
        db = self._open()
        await self._after_a_stop(db)
        async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False) as http:
            while True:
                self.news.clear()
                rows = db.execute("SELECT rowid, * FROM tells WHERE state IS NOT NULL AND due<=? ORDER BY due LIMIT ?", (time.time(), AT_ONCE)).fetchall()
                if rows:
                    await asyncio.gather(*(self._tell(db, http, *row) for row in rows))
                    continue
                following = db.execute("SELECT MIN(due) FROM tells WHERE state IS NOT NULL").fetchone()[0]
                try:
                    async with asyncio.timeout(None if following is None else max(following - time.time(), 0.05)):
                        await self.news.wait()
                except TimeoutError:
                    pass

    async def _after_a_stop(self, db: sqlite3.Connection) -> None:
        """What agent-dock worked on when it stopped. The ledger of the agent knows how that ended."""
        for agent_id, conversation, message in db.execute("SELECT agent, conversation, message FROM tells WHERE state IS NULL").fetchall():
            agent = load_agent(self.agents_dir, agent_id)
            run = (await self.host(agent)).ledger.run_of(conversation, message) if agent else None
            state = run["status"] if run and run["status"] != "running" else "failed"
            self.done(agent_id, conversation, message, state)

    async def _tell(self, db: sqlite3.Connection, http: httpx.AsyncClient, row: int, agent: str, conversation: str, message: str, address: str, state: str, tries: int, _: float) -> None:
        """Says that a message is done, and nothing of what is in it. The app then asks for the result with its token."""
        host = (urlsplit(address).hostname or "").lower()
        if host in self.hosts and (self.agents_dir / agent).is_dir():
            try:
                taken = (await http.post(address, json={"agent": agent, "conversation": conversation, "id": message, "state": state})).status_code < 300
            except httpx.HTTPError:
                taken = False
            if not taken and tries < len(PAUSES):
                db.execute("UPDATE tells SET tries=tries+1, due=? WHERE rowid=?", (time.time() + PAUSES[tries], row))
                return
            if not taken:
                log.warning("%s did not take the news about a message to %s", host, agent)
        db.execute("DELETE FROM tells WHERE rowid=?", (row,))

    def close(self) -> None:
        if self.db is not None:
            self.db.close()
            self.db = None
