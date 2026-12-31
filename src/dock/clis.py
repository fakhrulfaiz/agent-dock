"""The CLIs that may ask here for a newer version of themselves, each with a key that opens nothing else. See docs/harness.md."""

from __future__ import annotations

import hmac
import json
import os
import secrets
import time
from pathlib import Path

from dock import system
from dock.apps import hashed


class Clis:
    """One for each file that was made. Only the hash of its key is kept."""

    def __init__(self, state_dir: Path) -> None:
        self.file = state_dir / ".clis.json"  # with a dot, as the state of an agent begins with its id

    def _read(self) -> list[dict]:
        try:
            return json.loads(self.file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []

    def _write(self, found: list[dict]) -> None:
        partial = self.file.with_suffix(".new")
        with os.fdopen(os.open(partial, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600), "w", encoding="utf-8") as out:
            json.dump(found, out)
        system.retry(os.replace, partial, self.file)

    def of(self, agent_id: str) -> list[dict]:
        """By command: when it was made last, and when one of it asked last."""
        found: dict[str, dict] = {}
        for one in self._read():
            if one["agent"] == agent_id:
                known = found.setdefault(one["command"], {"command": one["command"], "made": 0, "asked": None})
                known["made"] = max(known["made"], one["made"])
                known["asked"] = max(filter(None, (known["asked"], one["asked"])), default=None)
        return list(found.values())

    def key(self, agent_id: str, command: str, memory: bool, look: dict | None = None, runs: bool = False) -> str:
        """A new one, which is seen only here and in the file that is made."""
        key = f"cli_{secrets.token_urlsafe(32)}"
        self._write([*self._read(), {"agent": agent_id, "command": command, "hash": hashed(key), "memory": memory, "look": look or {}, "runs": bool(runs), "made": time.time(), "asked": None}])
        return key

    def who(self, key: str) -> dict | None:
        found, sought = self._read(), hashed(key)
        one = next((one for one in found if hmac.compare_digest(one["hash"], sought)), None)
        if one:
            one["asked"] = time.time()
            self._write(found)
        return one

    def remove(self, agent_id: str, command: str | None = None) -> None:
        """Ends the updates of one command, or of all of a harness."""
        self._write([one for one in self._read() if one["agent"] != agent_id or command not in (None, one["command"])])
