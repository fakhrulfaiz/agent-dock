"""Tokens for apps. One opens only talking to the agents it was made for, and only the conversations it began. See docs/use-from-your-app.md."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

PREFIX = "dock_app_"
FILE = "apps.sqlite3"
MAX_NAME = 80
# What an app may ask for. Never the agent's files, its runs, or the conversations of others.
OPEN = re.compile(r"/agents/([^/]+)/(?:a2a|invoke|ag-ui|stop|conversations/[^/]+/result|attachments/[^/]+/[^/]+|\.well-known/agent-card\.json)")
ADDON = re.compile(r"/api/addon(?:/.*)?")  # it looks itself which agents the token is for, see addon.py


class Apps:
    """The file is opened for each use, as `dock app` in a terminal changes it beside the service."""

    def __init__(self, state_dir: Path) -> None:
        self.path = state_dir / FILE

    def opened(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE IF NOT EXISTS apps (id TEXT PRIMARY KEY, name TEXT, hash TEXT UNIQUE, agents TEXT, made REAL, used REAL)")
        return db

    def add(self, name: str, agents: list[str]) -> tuple[str, str]:
        """(id, token). The token is shown once and only its hash is kept."""
        token, app = PREFIX + secrets.token_urlsafe(32), secrets.token_hex(4)
        with closing(self.opened()) as db:
            db.execute("INSERT INTO apps VALUES (?,?,?,?,?,NULL)", (app, name.strip()[:MAX_NAME], hashed(token), json.dumps(agents), time.time()))
        return app, token

    def listed(self) -> list[dict]:
        if not self.path.exists():
            return []
        with closing(self.opened()) as db:
            return [{**dict(row), "agents": json.loads(row["agents"])} for row in db.execute("SELECT id, name, agents, made, used FROM apps ORDER BY made")]

    def remove(self, app: str) -> bool:
        """It no longer opens anything, from the next request on."""
        if not self.path.exists():
            return False
        with closing(self.opened()) as db:
            return db.execute("DELETE FROM apps WHERE id=?", (app,)).rowcount > 0

    def who(self, token: str) -> dict | None:
        if not token.startswith(PREFIX) or not self.path.exists():
            return None
        with closing(self.opened()) as db:
            row = db.execute("SELECT id, name, agents, used FROM apps WHERE hash=?", (hashed(token),)).fetchone()
            if row is None:
                return None
            if time.time() - (row["used"] or 0) > 60:
                db.execute("UPDATE apps SET used=? WHERE id=?", (time.time(), row["id"]))
            return {"id": row["id"], "name": row["name"], "agents": json.loads(row["agents"])}


def hashed(token: str) -> str:
    """A token is 32 random bytes, so nobody can guess it from a fast hash."""
    return hashlib.sha256(token.encode()).hexdigest()


def may(app: dict, path: str) -> bool:
    if ADDON.fullmatch(path):
        return True
    found = OPEN.fullmatch(path)
    return found is not None and found[1] in app["agents"]
