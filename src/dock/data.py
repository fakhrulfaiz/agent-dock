"""What an agent answers from: where its texts come from, where they are kept, and a command of its own that loads them.

What is there is read from its code. How files get into a store is different in each agent, so `data` in agent.yaml names the command for that,
which a coding agent can write. A person runs it. See docs/data.md.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from dock import files, keys
from dock.config import words
from dock.files import FileProblem

LINES = 200
LARGEST = 20 * 1024 * 1024
MOST_FILES = 200
ABOUT = 300
# What the code uses, by the names of modules and classes in it.
STORES = {
    "Milvus": r"pymilvus|langchain_milvus|MilvusClient", "Chroma": r"chromadb|langchain_chroma|\bChroma\b", "Qdrant": r"qdrant_client|langchain_qdrant",
    "FAISS": r"\bfaiss\b|\bFAISS\b", "LanceDB": r"lancedb", "Weaviate": r"\bweaviate\b", "Pinecone": r"\bpinecone\b|langchain_pinecone",
    "Neo4j": r"\bneo4j\b|Neo4jGraph|langchain_neo4j", "pgvector": r"pgvector|PGVector", "Elasticsearch": r"elasticsearch", "Memory": r"InMemoryVectorStore|DocArrayInMemorySearch",
    "Memory store": r"\b(?:runtime\.store|BaseStore|AsyncSqliteStore|InMemoryStore|BaseMemoryService|InMemoryMemoryService|load_memory|preload_memory|memory_service)\b|memory\s*=\s*True",
}
SOURCES = {
    "arXiv": r"\barxiv\b|ArxivLoader", "Wikipedia": r"\bwikipedia\b|WikipediaLoader", "Web pages": r"WebBaseLoader|RecursiveUrlLoader|FireCrawlLoader|trafilatura",
    "PDF files": r"PyPDF\w*|pypdf|pdfplumber|PyMuPDF\w*|\bfitz\b", "Files": r"DirectoryLoader|TextLoader|CSVLoader|UnstructuredFileLoader|SimpleDirectoryReader",
    "YouTube": r"YoutubeLoader|youtube_transcript_api",
}
KEPT = re.compile(r"(.+\.(?:db|lance|faiss)|chroma\.sqlite3|index\.faiss|.*(?:chroma|faiss|lancedb|qdrant|vector_?store)[\w-]*)", re.IGNORECASE)


@dataclass(frozen=True)
class Data:
    about: str = ""  # what it is, for a person
    load: str | None = None  # the command
    files: bool = False  # whether it reads those that a person adds, in the folder DOCK_DATA


def read(value) -> Data | None:
    """`data` of agent.yaml."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"about", "load", "files"}:
        raise ValueError("data in agent.yaml takes about, load and files")
    about, load, takes = value.get("about", ""), value.get("load"), value.get("files", False)
    if not isinstance(about, str) or not isinstance(takes, bool) or not (load is None or isinstance(load, str) and words(load)):
        raise ValueError("data in agent.yaml needs about as text, load as a command, and files as true or false")
    if takes and not load:
        raise ValueError("files under data in agent.yaml needs load, the command that reads them")
    return Data(" ".join(about.split())[:ABOUT], load, takes)


_seen: dict[Path, tuple[str, dict]] = {}


def found(agent) -> dict:
    """The stores and the sources that its code names."""
    version = agent.fingerprint()
    if (known := _seen.get(agent.directory)) and known[0] == version:
        return known[1]
    code = []
    for one in files.listing(agent.directory):
        if one["path"].endswith(".py"):
            try:
                code.append("\n".join(line for line in files.read(agent.directory, one["path"])["text"].splitlines() if not line.lstrip().startswith("#")))
            except FileProblem:
                continue
    text = "\n".join(code)
    result = {what: [name for name, sign in signs.items() if re.search(sign, text)] for what, signs in (("stores", STORES), ("sources", SOURCES))}
    _seen[agent.directory] = version, result
    return result


STORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS store (
    prefix TEXT NOT NULL,
    key TEXT NOT NULL,
    value BLOB NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (prefix, key)
)
"""


def store_file(state_dir: Path, agent) -> Path:
    """Where an agent's persistent key-value memory store lives (SQLite)."""
    base = agent.walls.data / "data" if getattr(agent, "fenced", False) and getattr(agent, "walls", None) else state_dir
    return base / f"{agent.id}.store.sqlite3"


def crewai_dir(state_dir: Path, agent) -> Path:
    base = agent.walls.data / "data" if getattr(agent, "fenced", False) and getattr(agent, "walls", None) else state_dir
    return base / f"{agent.id}.crewai"


def harness_memory_file(agent) -> Path | None:
    if getattr(agent, "framework", "") != "deepagents":
        return None
    return agent.code / "memory" / "MEMORY.md"


def _crewai_memories(state_dir: Path, agent, limit: int) -> list[dict]:
    folder = crewai_dir(state_dir, agent)
    if not folder.is_dir():
        return []
    items: list[dict] = []
    for db in sorted(folder.rglob("*.db")) + sorted(folder.rglob("*.sqlite*")):
        if not db.is_file() or db.name.endswith(("-wal", "-shm")):
            continue
        rel = db.relative_to(folder).as_posix()
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
                for table in tables:
                    cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall()]
                    if not cols:
                        continue
                    rows = conn.execute(f'SELECT rowid, * FROM "{table}" ORDER BY rowid DESC LIMIT ?', (max(1, limit - len(items)),)).fetchall()
                    for row in rows:
                        rowid, vals = row[0], dict(zip(cols, row[1:]))
                        updated = str(vals.get("datetime") or vals.get("updated_at") or vals.get("created_at") or "") or None
                        items.append({
                            "source": "crewai", "namespace": f"{rel}:{table}", "key": str(rowid),
                            "value": vals, "updated": updated, "editable": False, "deletable": True,
                        })
                        if len(items) >= limit:
                            return items
            finally:
                conn.close()
        except sqlite3.Error:
            continue
    return items


def _memdock_req(agent, method: str, path: str, *, params: dict | None = None, body: dict | None = None) -> dict:
    base = (getattr(agent, "memory_url", "") or "http://127.0.0.1:8765").rstrip("/")
    url = base + path
    if params:
        clean = {k: str(v) for k, v in params.items() if v is not None and v != ""}
        if clean:
            url += "?" + urllib.parse.urlencode(clean)
    headers = {"Content-Type": "application/json"}
    if token_var := getattr(agent, "memory_token", ""):
        if secret := keys.value(token_var):
            headers["Authorization"] = f"Bearer {secret}"
    raw_body = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=raw_body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            text = resp.read().decode("utf-8", "replace")
            return json.loads(text) if text else {}
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", "replace")
        try:
            msg = json.loads(raw).get("error", raw)
        except ValueError:
            msg = raw or error.reason
        raise FileProblem(f"Memdock error ({error.code}): {msg}") from None
    except OSError as error:
        raise FileProblem(f"Could not reach Memdock at {base}: {error}") from None


def _memdock_memories(agent, limit: int = 200) -> list[dict]:
    ns = getattr(agent, "memory_namespace", "") or getattr(agent, "id", "") or "default"
    try:
        res = _memdock_req(agent, "GET", "/v1/memories", params={"namespace": ns, "limit": limit})
    except FileProblem:
        return []
    out: list[dict] = []
    for m in res.get("memories") or []:
        imm = bool(m.get("immutable"))
        out.append({
            "source": "memdock",
            "namespace": (m.get("scope") or {}).get("namespace") or ns,
            "key": str(m.get("id") or ""),
            "value": str(m.get("content") or ""),
            "updated": m.get("created_at") or None,
            "editable": not imm,
            "deletable": not imm,
        })
    return out


def memory(state_dir: Path, agent, limit: int = 200) -> list[dict]:
    """Saved items from an agent's memory (Memdock, SQLite store, CrewAI storage, and harness MEMORY.md), newest first."""
    if getattr(agent, "memory_backend", "") == "memdock":
        return _memdock_memories(agent, limit)
    items: list[dict] = []
    if (md := harness_memory_file(agent)) is not None and md.is_file():
        text = md.read_text(encoding="utf-8", errors="replace").strip()
        if text:
            items.append({
                "source": "harness", "namespace": "harness", "key": "MEMORY.md",
                "value": text, "updated": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(md.stat().st_mtime)),
                "editable": True, "deletable": True,
            })
    path = store_file(state_dir, agent)
    if path.is_file():
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                rows = conn.execute("SELECT prefix, key, value, updated_at FROM store ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
            finally:
                conn.close()
        except sqlite3.Error:
            rows = []
        for prefix, key, raw, updated in rows:
            text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
            try:
                value = json.loads(text)
            except ValueError:
                value = text
            items.append({
                "source": "store", "namespace": prefix, "key": key, "value": value,
                "updated": str(updated) if updated is not None else None, "editable": True, "deletable": True,
            })
    if len(items) < limit:
        items.extend(_crewai_memories(state_dir, agent, limit - len(items)))
    return items[:limit]


def put_memory(state_dir: Path, agent, namespace: str, key: str, value, source: str = "store") -> None:
    """Adds or updates one memory entry (plain text or JSON)."""
    if source == "memdock" or (getattr(agent, "memory_backend", "") == "memdock" and source == "store"):
        ns = (namespace or getattr(agent, "memory_namespace", "") or getattr(agent, "id", "") or "default").strip()
        content = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        content = content.strip()
        if not content:
            raise FileProblem("Memory content is required")
        k = (key or "").strip()
        if k.startswith("mem_"):
            _memdock_req(agent, "PATCH", f"/v1/memories/{urllib.parse.quote(k, safe='')}", body={"content": content, "actor": "agent-dock"})
        else:
            _memdock_req(agent, "POST", "/v1/memories", body={"content": content, "type": "semantic", "scope": {"namespace": ns}})
        return
    if source == "harness":
        md = harness_memory_file(agent)
        if md is None:
            raise FileProblem("Only Deep Agents harnesses have MEMORY.md")
        md.parent.mkdir(parents=True, exist_ok=True)
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)
        md.write_text(text, encoding="utf-8")
        return
    if source != "store":
        raise FileProblem("Only store and harness memory entries can be edited")
    ns = (namespace or "default").strip() or "default"
    k = (key or "").strip()
    if not k:
        raise FileProblem("Key is required")
    if isinstance(value, str):
        stripped = value.strip()
        try:
            parsed = json.loads(stripped)
            raw = json.dumps(parsed, ensure_ascii=False).encode("utf-8")
        except ValueError:
            raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
    else:
        raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
    path = store_file(state_dir, agent)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        conn = sqlite3.connect(path)
        try:
            conn.executescript(STORE_SCHEMA)
            conn.execute(
                "INSERT INTO store (prefix, key, value, created_at, updated_at) VALUES (?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP) "
                "ON CONFLICT(prefix, key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP",
                (ns, k, raw),
            )
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error as error:
        raise FileProblem(f"Could not save memory: {error}") from None


def forget(state_dir: Path, agent, namespace: str | None = None, key: str | None = None, source: str | None = None) -> None:
    """Deletes one item from memory, or clears all memory when neither namespace nor key is given."""
    if source == "memdock" or getattr(agent, "memory_backend", "") == "memdock":
        ns = (namespace or getattr(agent, "memory_namespace", "") or getattr(agent, "id", "") or "default").strip()
        if key:
            _memdock_req(agent, "DELETE", f"/v1/memories/{urllib.parse.quote(key.strip(), safe='')}", params={"actor": "agent-dock"})
        else:
            _memdock_req(agent, "DELETE", "/v1/memories", params={"namespace": ns, "confirm": "all", "actor": "agent-dock"})
        return
    if namespace is not None and key is not None:
        if source == "harness":
            if (md := harness_memory_file(agent)) is not None and md.is_file():
                md.write_text("", encoding="utf-8")
            return
        if source == "crewai":
            rel, _, table = namespace.rpartition(":")
            folder = crewai_dir(state_dir, agent)
            db = (folder / rel).resolve()
            if not rel or not table or not db.is_relative_to(folder.resolve()) or not db.is_file():
                return
            try:
                conn = sqlite3.connect(db)
                try:
                    conn.execute(f'DELETE FROM "{table}" WHERE rowid = ?', (int(key),))
                    conn.commit()
                finally:
                    conn.close()
            except (sqlite3.Error, ValueError) as error:
                raise FileProblem(f"Could not update CrewAI memory: {error}") from None
            return
        path = store_file(state_dir, agent)
        if not path.is_file():
            return
        try:
            conn = sqlite3.connect(path)
            try:
                conn.execute("DELETE FROM store WHERE prefix = ? AND key = ?", (namespace, key))
                conn.commit()
            finally:
                conn.close()
        except sqlite3.Error as error:
            raise FileProblem(f"Could not update the store: {error}") from None
        return

    # Clear all memory for this agent.
    path = store_file(state_dir, agent)
    if path.is_file():
        try:
            conn = sqlite3.connect(path)
            try:
                conn.execute("DELETE FROM store")
                conn.commit()
            finally:
                conn.close()
        except sqlite3.Error as error:
            raise FileProblem(f"Could not clear the store: {error}") from None
    if (md := harness_memory_file(agent)) is not None and md.is_file():
        md.write_text("", encoding="utf-8")
    folder = crewai_dir(state_dir, agent)
    if folder.is_dir():
        for db in list(folder.rglob("*.db")) + list(folder.rglob("*.sqlite*")):
            if not db.is_file() or db.name.endswith(("-wal", "-shm")):
                continue
            try:
                conn = sqlite3.connect(db)
                try:
                    for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
                        conn.execute(f'DELETE FROM "{table}"')
                    conn.commit()
                finally:
                    conn.close()
            except sqlite3.Error:
                continue


def has(agent, state_dir: Path | None = None) -> bool:
    return (
        agent.data is not None
        or getattr(agent, "memory", False)
        or getattr(agent, "framework", "") == "deepagents"
        or (agent.kind.code and bool(found(agent)["stores"]))
        or (state_dir is not None and bool(memory(state_dir, agent, limit=1)))
    )


def kept(directory: Path) -> list[dict]:
    """Stores in its own folder, with their size and when they last changed."""
    result = []
    for place in (directory, *(one for one in directory.iterdir() if one.is_dir() and one.name[0] not in "._" and one.name != "node_modules")):
        for path in place.iterdir():
            if path.is_symlink() or not KEPT.fullmatch(path.name) or path.suffix == ".py":
                continue
            parts = [path] if path.is_file() else [one for one in path.rglob("*") if one.is_file()]
            if parts and not any(one.suffix == ".py" for one in parts):  # else it is code about a store
                result.append({"name": str(path.relative_to(directory)), "size": sum(one.stat().st_size for one in parts), "at": max(one.stat().st_mtime for one in parts)})
    names = {one["name"] for one in result}
    return sorted((one for one in result if str(Path(one["name"]).parent) not in names), key=lambda one: one["name"])


@dataclass
class Job:
    state: str = "loading"  # done, failed, stopped
    problem: str = ""
    lines: deque[str] = field(default_factory=lambda: deque(maxlen=LINES))
    task: asyncio.Task | None = None


class Loader:
    """Runs the command of an agent that loads its data, and keeps the files that a person adds for it."""

    def __init__(self, state_dir: Path, run: Callable, ready: Callable, after: Callable) -> None:
        """`run`: a command of an agent, with more variables and where its lines go. `ready`: waits until nothing uses the store. `after`: once it ended."""
        self.state_dir, self.run, self.ready, self.after = state_dir, run, ready, after
        self.jobs: dict[str, Job] = {}

    def folder(self, agent_id: str) -> Path:
        return self.state_dir / f"{agent_id}.data"

    def _note(self, agent_id: str) -> Path:
        return self.state_dir / f"{agent_id}.loaded.json"

    def about(self, agent) -> dict:
        job, folder = self.jobs.get(agent.id), self.folder(agent.id)
        try:
            last = json.loads(self._note(agent.id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            last = None
        said = agent.data or Data()
        return {
            **found(agent), "about": said.about, "load": said.load, "takes_files": said.files, "kept": kept(agent.code), "last": last,
            "files": [{"name": one.name, "size": one.stat().st_size} for one in sorted(folder.iterdir()) if one.is_file()] if folder.is_dir() else [],
            "job": {"state": job.state, "problem": job.problem, "log": list(job.lines)} if job else None,
            "memory": memory(self.state_dir, agent), "has_store": bool(getattr(agent, "memory", False) or getattr(agent, "framework", "") == "deepagents" or store_file(self.state_dir, agent).is_file()),
            "memory_enabled": bool(getattr(agent, "memory", False)),
            "memory_backend": getattr(agent, "memory_backend", ""),
            "memory_url": getattr(agent, "memory_url", ""),
            "memory_namespace": getattr(agent, "memory_namespace", "") or getattr(agent, "id", ""),
            "framework": getattr(agent, "framework", ""),
        }

    def busy(self, agent_id: str) -> bool:
        return (job := self.jobs.get(agent_id)) is not None and job.state == "loading"

    def begin(self, agent) -> None:
        if agent.data is None or not agent.data.load:
            raise FileProblem("agent.yaml names no command that loads data")
        if self.busy(agent.id):
            raise FileProblem("It is being loaded already", 409)
        job = self.jobs[agent.id] = Job()
        job.task = asyncio.create_task(self._work(agent, job))

    async def _work(self, agent, job: Job) -> None:
        folder = self.folder(agent.id)
        folder.mkdir(mode=0o700, exist_ok=True)
        try:
            await self.ready(agent)
            await self.run(agent, lambda line: job.lines.append(line.rsplit("\r", 1)[-1]),  # of a bar that is drawn again and again, how it is now
                           agent.data.load, {"DOCK_DATA": str(folder)})
            said = next((line.strip() for line in reversed(job.lines) if line.strip() and line != agent.data.load), "")
            self._note(agent.id).write_text(json.dumps({"at": time.time(), "said": said[:ABOUT]}), encoding="utf-8")
            job.state = "done"
        except asyncio.CancelledError:
            job.state = "stopped"
            raise
        except Exception as problem:  # whatever it is, a person has to see it
            job.problem, job.state = str(problem), "failed"
        finally:
            self.after(agent.id)

    async def stop(self, agent_id: str) -> None:
        if self.busy(agent_id):
            self.jobs[agent_id].task.cancel()
            await asyncio.gather(self.jobs[agent_id].task, return_exceptions=True)

    async def close(self) -> None:
        await asyncio.gather(*(self.stop(agent_id) for agent_id in list(self.jobs)))

    def add(self, agent, name, data) -> None:
        if agent.data is None or not agent.data.files:
            raise FileProblem("This agent does not read files that are added")
        path = self._path(agent.id, name)
        try:
            content = base64.b64decode(data, validate=True)
        except (TypeError, ValueError, binascii.Error):
            raise FileProblem("Send data in base64") from None
        if len(content) > LARGEST:
            raise FileProblem(f"A file can have at most {LARGEST // 1024 // 1024} MB", 413)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        if not path.exists() and sum(1 for _ in path.parent.iterdir()) >= MOST_FILES:
            raise FileProblem(f"At most {MOST_FILES} files")
        path.write_bytes(content)

    def remove(self, agent, name) -> None:
        self._path(agent.id, name).unlink(missing_ok=True)

    def _path(self, agent_id: str, name) -> Path:
        if not isinstance(name, str) or not name or len(name.encode()) > 200 or name[0] == "." or re.search(r"[/\\:\x00-\x1f]", name):
            raise FileProblem("This name of a file cannot be used")
        return self.folder(agent_id) / name
