"""Per-agent persistent key-value memory store (SQLite), shared by all worker adapters. Never imports dock."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS store (
    prefix TEXT NOT NULL,
    key TEXT NOT NULL,
    value BLOB NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (prefix, key)
)
"""


def _decode(raw: Any) -> Any:
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    try:
        return json.loads(text)
    except ValueError:
        return text


class Store:
    """Isolated SQLite key-value store compatible with LangGraph's AsyncSqliteStore schema."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.executescript(SCHEMA)
        return conn

    def get(self, key: str, namespace: str = "default") -> Any | None:
        if not self.path.is_file():
            return None
        conn = self._connect()
        try:
            row = conn.execute("SELECT value FROM store WHERE prefix = ? AND key = ?", (namespace or "default", key)).fetchone()
            return _decode(row[0]) if row else None
        finally:
            conn.close()

    def set(self, key: str, value: Any, namespace: str = "default") -> None:
        ns = (namespace or "default").strip() or "default"
        raw = json.dumps(value, ensure_ascii=False, default=str).encode("utf-8")
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO store (prefix, key, value, created_at, updated_at) VALUES (?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP) "
                "ON CONFLICT(prefix, key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP",
                (ns, key, raw),
            )
            conn.commit()
        finally:
            conn.close()

    def delete(self, key: str, namespace: str = "default") -> bool:
        if not self.path.is_file():
            return False
        conn = self._connect()
        try:
            cur = conn.execute("DELETE FROM store WHERE prefix = ? AND key = ?", (namespace or "default", key))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()

    def list(self, namespace: str | None = None, limit: int = 100) -> list[dict]:
        if not self.path.is_file():
            return []
        conn = self._connect()
        try:
            if namespace:
                rows = conn.execute("SELECT prefix, key, value, updated_at FROM store WHERE prefix = ? ORDER BY updated_at DESC LIMIT ?", (namespace, limit)).fetchall()
            else:
                rows = conn.execute("SELECT prefix, key, value, updated_at FROM store ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
            return [{"namespace": p, "key": k, "value": _decode(v), "updated": u} for p, k, v, u in rows]
        finally:
            conn.close()

    def search(self, query: str = "", namespace: str | None = None, limit: int = 20) -> list[dict]:
        needle = (query or "").strip().lower()
        found = self.list(namespace=namespace or None, limit=200)
        if not needle:
            return found[:limit]
        words = [w for w in needle.split() if w]
        matched = []
        for item in found:
            blob = f"{item['namespace']} {item['key']} {json.dumps(item['value'], ensure_ascii=False, default=str)}".lower()
            if all(w in blob for w in words):
                matched.append(item)
                if len(matched) >= limit:
                    break
        return matched


def tools(store: Store):
    """Plain Python functions for remember, recall, and forget, ready to wrap for any framework."""

    def remember(key: str, value: str, namespace: str = "default") -> str:
        """Save a fact or preference to persistent memory across conversations."""
        store.set(key, value, namespace=namespace)
        return f"Remembered {namespace}/{key}"

    def recall(query: str = "", namespace: str = "") -> str:
        """Search or list saved memories across conversations."""
        items = store.search(query=query, namespace=namespace or None)
        if not items:
            return "No saved memories match."
        return json.dumps(items, ensure_ascii=False, default=str)

    def forget(key: str, namespace: str = "default") -> str:
        """Remove a saved memory by key."""
        return f"Forgot {namespace}/{key}" if store.delete(key, namespace=namespace) else f"No memory found at {namespace}/{key}"

    return remember, recall, forget
