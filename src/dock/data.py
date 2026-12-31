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
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from dock import files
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
    "Memory store": r"\b(?:runtime\.store|BaseStore|AsyncSqliteStore|InMemoryStore)\b",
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


def store_file(state_dir: Path, agent) -> Path:
    """Where an agent's persistent key-value memory store lives (SQLite)."""
    base = agent.walls.data / "data" if getattr(agent, "fenced", False) and getattr(agent, "walls", None) else state_dir
    return base / f"{agent.id}.store.sqlite3"


def memory(state_dir: Path, agent, limit: int = 200) -> list[dict]:
    """Saved items from an agent's SQLite store, newest first."""
    path = store_file(state_dir, agent)
    if not path.is_file():
        return []
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            rows = conn.execute("SELECT prefix, key, value, updated_at FROM store ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    items = []
    for prefix, key, raw, updated in rows:
        text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
        try:
            value = json.loads(text)
        except ValueError:
            value = text
        items.append({"namespace": prefix, "key": key, "value": value, "updated": updated})
    return items


def forget(state_dir: Path, agent, namespace: str | None = None, key: str | None = None) -> None:
    """Deletes one item from the store, or all of them when neither namespace nor key is given."""
    path = store_file(state_dir, agent)
    if not path.is_file():
        return
    try:
        conn = sqlite3.connect(path)
        try:
            if namespace is not None and key is not None:
                conn.execute("DELETE FROM store WHERE prefix = ? AND key = ?", (namespace, key))
            else:
                conn.execute("DELETE FROM store")
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error as error:
        raise FileProblem(f"Could not update the store: {error}") from None


def has(agent, state_dir: Path | None = None) -> bool:
    return agent.data is not None or (agent.kind.code and bool(found(agent)["stores"])) or (state_dir is not None and bool(memory(state_dir, agent, limit=1)))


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
            "memory": memory(self.state_dir, agent), "has_store": store_file(self.state_dir, agent).is_file(),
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
