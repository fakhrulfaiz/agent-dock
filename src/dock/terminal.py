"""A conversation with one agent in the folder of a person, for a terminal: its process, what it asks, and what was said before. Nothing here draws."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from dock import limits, spending, system
from dock.agents import Agent, load_agent
from dock.cases import Case
from dock.files import MAX_SIZE
from dock.kinds.acp import check_folder
from dock.process import AgentError, Worker
from dock.servers import Servers
from dock.team import TEAM
from dock.trials import Result, ask_agent
from dock.undo import Turn, Undo

WORDS = {"read_file": "Read", "write_file": "Write", "edit_file": "Edit", "delete": "Delete", "execute": "Run", "ls": "List", "glob": "Find", "grep": "Search", "write_todos": "Plan"}
CHANGES = {"write_file", "edit_file"}  # that a person may allow for a whole chat
REFUSED = "The person did not allow this. Do not try it again in another way"


def hindrance(folder: Path) -> str | None:
    """Why it does not work in this folder."""
    if Path.home().resolve().is_relative_to(folder.resolve()):
        return f"{folder} holds your home folder. Go to the folder of a project first"
    return None


def changed_text(folder: Path, name: str, args: dict) -> tuple[str, str] | None:
    """What a tool that changes a file replaces, and what it writes instead."""
    if name == "edit_file":
        return str(args.get("old_string") or ""), str(args.get("new_string") or "")
    if name != "write_file":
        return None
    there, old = (folder / str(args.get("file_path") or "").lstrip("/")).resolve(), ""
    if there.is_relative_to(folder) and there.is_file() and there.stat().st_size < MAX_SIZE:
        old = there.read_text(encoding="utf-8", errors="replace")
    return old, str(args.get("content") or "")


def told(done: list[str], left: list[str]) -> str:
    """What became of taking back a change."""
    parts = [f"As before: {', '.join(done)}" if done else "", f"Not put back, as it was changed again since or is too big: {', '.join(left)}" if left else ""]
    return "\n\n".join(filter(None, parts))


async def use_tool(worker: Worker, servers: Servers, run_id: str, event: dict, allowed: Callable, message: str, scratch: Path, given: list[dict] = (), sent: list[dict] = ()) -> list[dict]:
    """Uses a tool of an MCP server or asks another agent, after a yes when it needs one. Returns the files that came with it."""
    wanted = worker.tools.get(event["name"])
    if wanted is None:
        worker.answer(run_id, event["id"], False, "There is no such tool")
    elif wanted.asks and not await allowed(wanted, event["arguments"]):
        worker.answer(run_id, event["id"], False, REFUSED)
    elif wanted.server is TEAM:
        asked = Result(Case(message), sent=list(sent), given=[*given])
        worker.answer(run_id, event["id"], *await ask_agent(worker.agent, wanted.original, event, asked, scratch, servers))
        return asked.given[len(given):]
    else:
        worker.answer(run_id, event["id"], *await servers.call(worker.agent.code, wanted, event["arguments"]))
    return []


@dataclass
class Chat:
    id: str
    folder: str
    title: str = ""
    at: float = 0
    said: list[dict] = field(default_factory=list)  # {"who": "you" or "agent", "text"}
    paid: float = 0  # US dollars, of what has a price


class Chats:
    """What was said, a file for each conversation. What the agent itself knows of it is in its checkpoints."""

    def __init__(self, place: Path) -> None:
        self.place = place
        place.mkdir(parents=True, exist_ok=True, mode=0o700)

    def add(self, chat: Chat, who: str, text: str) -> None:
        file = self.place / f"{chat.id}.jsonl"
        lines = [] if file.exists() else [{"folder": chat.folder, "title": " ".join(text.split())[:80]}]
        chat.title = chat.title or lines[0]["title"] if lines else chat.title
        chat.said.append({"who": who, "text": text})
        with file.open("a", encoding="utf-8", newline="\n") as out:
            for one in (*lines, chat.said[-1]):
                out.write(json.dumps(one, ensure_ascii=False) + "\n")

    def pay(self, chat: Chat, amount: float) -> None:
        chat.paid += amount
        with (self.place / f"{chat.id}.jsonl").open("a", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps({"paid": round(amount, 9)}) + "\n")

    def of(self, folder: Path) -> list[Chat]:
        """Those of this folder, the latest first."""
        found = []
        for file in self.place.glob("*.jsonl"):
            try:
                about, *said = [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]
                if about["folder"] == str(folder):
                    found.append(Chat(file.stem, about["folder"], about["title"], file.stat().st_mtime, [one for one in said if "who" in one], sum(one.get("paid", 0) for one in said)))
            except (OSError, ValueError, KeyError):
                continue
        return sorted(found, key=lambda one: -one.at)


class Session:
    """`allowed(tool, arguments)` and `reach(host, port)` ask the person."""

    def __init__(self, agents: Path, agent_id: str, folder: Path, state: Path, allowed: Callable[..., Awaitable[bool]], reach: Callable[..., Awaitable[bool]]) -> None:
        self.agents, self.agent_id, self.folder, self.state = agents, agent_id, folder.resolve(), state
        self.allowed, self.reach = allowed, reach
        self.chats = Chats(state / "chats")
        self.chat = Chat(str(uuid.uuid4()), str(self.folder))
        self.model: str | None = None
        self.worker: Worker | None = None
        self.servers = Servers(3600, lambda one: load_agent(agents, one))
        self.run_id: str | None = None  # while it works
        self.stopped = False
        self.waits = False  # for an answer of the person
        self.purse = spending.Purse(state / "limit.json")
        self.undo = Undo(state / "undo")
        self.taken: list[str] = []  # files that were put back, of which the agent does not know yet

    def agent(self) -> Agent:
        """As its files are now, working in the folder of the person."""
        found = load_agent(self.agents, self.agent_id)
        if found is None:
            raise AgentError(f"Its files are not in {self.agents} any more")
        if found.problem:
            raise AgentError(found.problem)
        found = replace(found, folder=str(self.folder))
        try:
            check_folder(found)
        except ValueError as problem:
            raise AgentError(str(problem).replace("folder in agent.yaml", str(self.folder))) from None
        return found

    async def ready(self) -> Worker:
        """Its process. A new one when its files changed, such as after a switch."""
        agent = self.agent()
        if self.worker and self.worker.alive and self.worker.version == agent.fingerprint():
            return self.worker
        if self.worker:
            await self.worker.stop()
        self.worker = Worker(agent, self.servers)
        self.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        await self.worker.start(self.state / f"{agent.id}.sqlite3", extra_env={"DOCK_FOLDER": str(self.folder), "DOCK_UNDO": str(self.undo.pointer), "DOCK_TALLY": "1"})
        return self.worker

    def begin(self, chat: Chat | None = None) -> None:
        self.chat, self.waits = chat or Chat(str(uuid.uuid4()), str(self.folder)), False

    async def say(self, message: str) -> AsyncIterator[dict]:
        """The events of a run, the last of which is done, interrupt, error or stopped. After an interrupt the next message is the answer."""
        try:
            agent = self.agent()
            model = self.model or agent.model
            if problem := self.purse.problem(self.chat.paid, model) or agent.budget.problem():
                raise AgentError(problem)
            worker = await self.ready()
        except AgentError as problem:
            yield {"type": "error", "message": str(problem)}
            return
        resume, self.waits, self.stopped = self.waits, False, False
        if not resume:
            self.chats.add(self.chat, "you", message)
            self.undo.begin(self.chat.id)
        if self.taken:
            message, self.taken = f"{message}\n\n(I took back what you did last, so these files are as they were before: {', '.join(self.taken)})", []
        paid, month, tokens, full = 0.0, limits.book.paid(agent.id), 0, None  # of this run, and why it was ended
        run_id = self.run_id = str(uuid.uuid4())
        last: dict | None = None
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
            try:
                events = worker.run(run_id, context=self.chat.id, messages=[{"id": run_id, "text": message}], model=model, resume=resume, history=None, attended=True)
                given: list[dict] = []
                while True:
                    event = await events.get()
                    if self.stopped:
                        event = {"type": "error", "message": full} if full else {"type": "stopped"}
                    if event["type"] == "site":
                        yes = await self.reach(event["host"], event["port"])
                        if not event["answered"].done():
                            event["answered"].set_result(yes)
                    elif event["type"] == "call":
                        given += await use_tool(worker, self.servers, run_id, event, self.allowed, message, Path(scratch), given)
                    elif event["type"] == "file":
                        if file := await worker.take(run_id, event, len(given)):
                            given.append(file)
                    elif event["type"] == "tally":
                        paid = spending.cost(event["by"], model) or paid
                        tokens = sum(limits.tokens_of(one) for one in event["by"].values() if one)
                        most = agent.limits.effective()
                        full = self.purse.problem(self.chat.paid + paid, model) or (f"{agent.name} has used its ${limits.dollars(most.money)} for this month" if most.money and month + paid >= most.money else None)
                        event |= {"paid": self.chat.paid + paid}
                        if full:
                            self.stopping = asyncio.create_task(self.stop())  # it goes on reading until that is done
                    if event["type"] == "interrupt":
                        self.waits = True
                    elif event["type"] == "done":
                        self.chats.add(self.chat, "agent", event["reply"])
                    if event["type"] in ("done", "interrupt", "error", "stopped"):
                        last = event
                        break
                    yield event
            except AgentError as problem:
                last = {"type": "error", "message": full} if full else {"type": "stopped"} if self.stopped else {"type": "error", "message": str(problem)}
            finally:
                if last is None and worker.alive:  # nobody listens any more
                    with contextlib.suppress(AgentError):
                        await worker.cancel(run_id)
                worker.forget(run_id)
                self.run_id = None
                if paid:
                    self.chats.pay(self.chat, paid)
                    limits.book.pay(agent.id, paid)
                limits.book.add(agent.id, tokens)
        yield last  # when all is put away, as the next message can follow at once

    async def stop(self) -> None:
        """Ends what it does now. The conversation stays."""
        if self.run_id is None or self.stopped:
            return
        self.stopped, queue = True, self.worker._runs.get(self.run_id)
        await self.worker.cancel(self.run_id)
        if queue is not None:
            queue.put_nowait({"type": "stopped"})

    def last_changes(self) -> Turn | None:
        return self.undo.last(self.chat.id)

    def put_back(self, turn: Turn) -> tuple[list[str], list[str]]:
        """Takes back what a message changed. Returns the files that are as before, and those that had to stay."""
        done, left = ([self.shown(one) for one in some] for some in self.undo.back(self.chat.id, turn))
        self.taken += done
        return done, left

    def shown(self, path: str) -> str:
        return Path(path).relative_to(self.folder).as_posix()

    async def close(self) -> None:
        self.undo.close()
        if self.worker:
            await self.worker.stop()
        await self.servers.close()


class Trusted:
    """The folders where the person said that it may work."""

    def __init__(self, file: Path) -> None:
        self.file = file

    def _read(self) -> list[str]:
        try:
            return json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def __contains__(self, folder: Path) -> bool:
        return str(folder.resolve()) in self._read()

    def add(self, folder: Path) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        partial = self.file.with_suffix(f".{time.time_ns()}")
        partial.write_text(json.dumps(sorted({*self._read(), str(folder.resolve())})), encoding="utf-8")
        system.retry(os.replace, partial, self.file)
