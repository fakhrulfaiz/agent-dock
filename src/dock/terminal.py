"""A conversation with one agent in the folder of a person, for a terminal: its process, what it asks, and what was said before. Nothing here draws."""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import importlib.util
import inspect
import json
import logging
import os
import re
import secrets
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from dock import attachments, harness, limits, spending, system
from dock.harness import extra_skill_dirs, list_runtime_skills
from dock.agents import Agent, load_agent
from dock.cases import Case
from dock.files import MAX_SIZE
from dock.jobs import Jobs, clean_env
from dock.kinds.acp import check_folder
from dock.process import AgentError, Worker
from dock.servers import Server, Servers
from dock.team import TEAM
from dock.trials import Result, ask_agent
from dock.undo import Turn, Undo

log = logging.getLogger("dock")

WORDS = {"read_file": "Read", "write_file": "Write", "edit_file": "Edit", "delete": "Delete", "execute": "Run", "ls": "List", "glob": "Find", "grep": "Search", "write_todos": "Plan",
         "start_background": "Run in background", "list_background": "Background jobs", "read_background": "Read job", "stop_background": "Stop job"}
CHANGES = {"write_file", "edit_file"}  # that a person may allow for a whole chat
PLAN_DENIED = {"write_file", "edit_file", "delete", "execute", "start_background", "stop_background"}
PLAN_DENY_REASON = "Plan mode is on — read-only. Tell the user your plan instead of making changes."
PLAN_PREFIX = "[Plan mode: read-only. Inspect files and propose a clear plan; do not modify files or run commands.]\n\n"
REFUSED = "The person did not allow this. Do not try it again in another way"
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", "dist", "build", ".next"}
SECRET_FILE = re.compile(r"\.env(?!\.(example|sample|template)$)(\..+)?$|.*\.(pem|key|p12|pfx|jks|keystore|kdbx)$|id_(rsa|dsa|ecdsa|ed25519)$|credentials(\..*)?$|\.(netrc|npmrc|pypirc|git-credentials)$", re.IGNORECASE)
MENTION = re.compile(r"(?:^|(?<=\s))@([^\s@]+)")
MAX_ATTACH = 20 * 1024 * 1024


def is_secret_path(rel: Path) -> bool:
    return any(SECRET_FILE.match(part) for part in rel.parts)


def project_files(folder: Path, query: str = "", limit: int = 30) -> list[str]:
    """Relative file paths inside `folder` matching `query`, skipping build/vcs folders and secrets."""
    needle, found = query.lower(), []
    root = folder.resolve()
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        rel_dir = Path(base).relative_to(root)
        for name in sorted(names):
            rel = rel_dir / name if rel_dir != Path(".") else Path(name)
            if is_secret_path(rel):
                continue
            posix = rel.as_posix()
            if not needle or needle in posix.lower():
                found.append(posix)
                if len(found) >= limit:
                    return found
    return found


def _mime_of(path: Path, data: bytes) -> str:
    for head, kind in attachments.BEGINNINGS.items():
        if data.startswith(head):
            return kind
    guessed, _ = attachments.kinds.guess_type(path.name)
    return guessed or attachments.UNKNOWN


def attached_in(folder: Path, message: str) -> list[dict]:
    """Resolves `@path` mentions in `message` to attachment dicts for `worker.run`."""
    root, seen, found = folder.resolve(), set(), []
    for match in MENTION.finditer(message):
        raw = match.group(1).rstrip(".,;:!?)")
        if not raw or raw in seen:
            continue
        candidate = (root / raw.lstrip("/")).resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():
            continue
        rel = candidate.relative_to(root)
        if is_secret_path(rel):
            continue
        try:
            size = candidate.stat().st_size
            if size > MAX_ATTACH:
                continue
            data = candidate.read_bytes()
        except OSError:
            continue
        seen.add(raw)
        kind = _mime_of(candidate, data)
        entry = {"id": secrets.token_hex(6), "name": rel.as_posix(), "type": kind, "size": len(data)}
        found.append(attachments.for_process(entry, str(candidate), data))
        if len(found) >= attachments.MOST:
            break
    return found


def custom_commands(agent_dir: Path) -> dict[str, dict]:
    """Custom CLI slash commands from harness.yaml (`commands:`) and optional `commands.py`."""
    found: dict[str, dict] = {}
    try:
        for name, spec in harness.settings(agent_dir).get("commands", {}).items():
            found[name] = {"kind": "shell", "run": spec["run"], "about": spec["about"]}
    except ValueError:
        pass
    for py in (agent_dir / "commands.py", agent_dir / "cli" / "commands.py"):
        if not py.is_file():
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"_dock_harness_commands_{py.parent.name}", py)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                for name, fn in inspect.getmembers(mod, inspect.isfunction):
                    if name.startswith("_") or fn.__module__ != mod.__name__:
                        continue
                    key = name.replace("_", "-")
                    if harness.NAME.fullmatch(key):
                        doc = (inspect.getdoc(fn) or f"Run /{key}").splitlines()[0][:70]
                        found[key] = {"kind": "python", "fn": fn, "about": doc}
        except Exception as error:
            log.warning("Could not load %s: %s", py.name, error)
    return found


async def run_custom_command(spec: dict, folder: Path, rest: str, skills_dir: Path | None = None) -> tuple[str, bool]:
    """Runs a custom CLI command in `folder`. Returns (output_text, failed)."""
    if spec["kind"] == "python":
        fn = spec["fn"]
        params = [p for p in inspect.signature(fn).parameters.values() if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        args = (rest, folder)[:len(params)]
        try:
            res = await fn(*args) if inspect.iscoroutinefunction(fn) else await asyncio.to_thread(fn, *args)
            return ("" if res is None else str(res)) or "Done", False
        except Exception as error:
            return f"{type(error).__name__}: {error}", True
    cmd = spec["run"].replace("{args}", rest) if "{args}" in spec["run"] else (f"{spec['run']} {rest}" if rest else spec["run"])
    shell = ["cmd.exe", "/c", cmd] if os.name == "nt" else ["/bin/sh", "-c", cmd]
    env = clean_env()
    if skills_dir is not None and skills_dir.is_dir():
        env["DOCK_SKILLS_DIR"] = str(skills_dir.resolve())
    process, group = await system.start(*shell, cwd=folder, env=env, merged=True, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE)
    try:
        out, _ = await asyncio.wait_for(process.communicate(), timeout=300)
        text = out.decode("utf-8", "replace").strip()
        if len(text) > 12_000:
            text = "…\n" + text[-12_000:]
        return text or ("Done" if process.returncode == 0 else f"Exited with {process.returncode}"), process.returncode != 0
    except TimeoutError:
        group.kill()
        await group.gone()
        return "Command timed out after 5 minutes", True


async def run_hooks(agent_dir: Path, event: str, folder: Path, path: str = "", tool: str = "", timeout: float = 30.0) -> list[tuple[str, str, bool]]:
    """Runs configured harness.yaml hooks for `event` in `folder`. Returns [(command, output, failed), ...]."""
    try:
        commands = harness.settings(agent_dir).get("hooks", {}).get(event, [])
    except ValueError:
        return []
    if not commands:
        return []
    env = clean_env() | {"DOCK_HOOK_EVENT": event, "DOCK_HOOK_PATH": path, "DOCK_HOOK_TOOL": tool}
    results: list[tuple[str, str, bool]] = []
    for raw in commands:
        cmd = raw.replace("{path}", path).replace("{tool}", tool)
        shell = ["cmd.exe", "/c", cmd] if os.name == "nt" else ["/bin/sh", "-c", cmd]
        process, group = await system.start(*shell, cwd=folder, env=env, merged=True, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE)
        try:
            out, _ = await asyncio.wait_for(process.communicate(), timeout=timeout)
            text = out.decode("utf-8", "replace").strip()
            if len(text) > 4000:
                text = "…\n" + text[-4000:]
            results.append((cmd, text, process.returncode != 0))
        except TimeoutError:
            group.kill()
            await group.gone()
            results.append((cmd, f"Hook timed out after {int(timeout)}s", True))
    return results


class AllowedCommands:
    """Exact commands a person allowed to run without asking in each folder."""

    def __init__(self, file: Path) -> None:
        self.file = file

    def _read(self) -> dict[str, list[str]]:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
            return {k: [one for one in v if isinstance(one, str)] for k, v in data.items() if isinstance(k, str) and isinstance(v, list)} if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, data: dict[str, list[str]]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        partial = self.file.with_suffix(f".{time.time_ns()}")
        partial.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        system.retry(os.replace, partial, self.file)

    def has(self, folder: Path, command: str) -> bool:
        cmd = command.strip()
        return bool(cmd) and cmd in self._read().get(str(folder.resolve()), ())

    def add(self, folder: Path, command: str) -> None:
        cmd = command.strip()
        if not cmd:
            return
        data, key = self._read(), str(folder.resolve())
        items = data.get(key, [])
        if cmd not in items:
            data[key] = [*items, cmd]
            self._write(data)

    def list(self, folder: Path) -> list[str]:
        return list(self._read().get(str(folder.resolve()), ()))

    def clear(self, folder: Path) -> None:
        data, key = self._read(), str(folder.resolve())
        if key in data:
            del data[key]
            self._write(data)


class RunsReport:
    """Opt-in reporting of CLI turns (chat + cost) back to Agent dock's Runs tab."""

    def __init__(self, file: Path, config: dict | None = None) -> None:
        self.file = file
        self.config = config or {}  # {"address": str, "key": str, "on": bool, "command": str}

    @property
    def configured(self) -> bool:
        return bool(self.config.get("address") and self.config.get("key"))

    @property
    def enabled(self) -> bool:
        if not self.configured:
            return False
        try:
            return bool(json.loads(self.file.read_text(encoding="utf-8")).get("on"))
        except (OSError, ValueError, AttributeError):
            return bool(self.config.get("on", False))

    def set(self, on: bool) -> None:
        if on and not self.configured:
            raise ValueError("This CLI has no Agent dock address. Make it again with Updates from this Agent dock on")
        self.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        partial = self.file.with_suffix(".new")
        partial.write_text(json.dumps({"on": bool(on)}), encoding="utf-8")
        system.retry(os.replace, partial, self.file)

    async def send(self, payload: dict) -> None:
        if not self.enabled:
            return
        import httpx

        try:
            async with httpx.AsyncClient(timeout=5) as client:
                await client.post(self.config["address"], headers={"Authorization": f"Bearer {self.config['key']}"}, json=payload)
        except Exception as error:
            log.debug("Could not report run to Agent dock: %s", error)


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


def _host_mcp_servers(raw: list[dict], fenced_walls=None) -> list[Server]:
    """Converts parsed host-provided MCP server dicts into transient `Server` entries without mutating agent.yaml."""
    built: list[Server] = []
    for item in raw:
        name = item["name"]
        if cmd := item.get("command"):
            env_pairs = tuple(sorted((item.get("env") or {}).items()))
            built.append(Server(name=name, command=tuple(cmd), env_values=env_pairs, fenced=fenced_walls, all_tools=True))
        elif url := item.get("url"):
            headers = tuple(sorted((item.get("headers") or {}).items()))
            built.append(Server(name=name, url=url, headers=headers, transport=str(item.get("type") or ""), all_tools=True))
    return built


async def _prepare_files(worker: Worker, run_id: str, folder: Path, message: str, extra_files: list[dict] | None) -> list[dict]:
    """Combines `@path` mentions and caller-supplied attachments (e.g. ACP images), saving raw ones into `worker.files`."""
    attached = attached_in(folder, message)
    if not extra_files:
        return attached
    ready: list[dict] = []
    to_save: list[dict] = []
    for item in extra_files:
        if not isinstance(item, dict):
            continue
        if "path" in item and "id" in item and "type" in item:
            ready.append(item)
            continue
        raw = item.get("data")
        if isinstance(raw, str):
            try:
                raw_bytes = base64.b64decode(raw, validate=True)
            except (binascii.Error, ValueError):
                continue
        elif isinstance(raw, (bytes, bytearray)):
            raw_bytes = bytes(raw)
        else:
            continue
        if not raw_bytes or len(raw_bytes) > MAX_ATTACH:
            continue
        mime = str(item.get("mime") or item.get("type") or "").split(";")[0].strip().lower()
        default_name = f"image{attachments.ending('image', mime) or '.png'}" if mime.startswith("image/") else "attachment"
        name = str(item.get("name") or default_name)
        to_save.append(attachments.made(name, mime, raw_bytes))
    saved_entries: list[dict] = []
    if to_save:
        entries = await asyncio.to_thread(attachments.save, worker.files / run_id, to_save, "person")
        for entry, raw in zip(entries, to_save):
            placed = await worker.place(worker.files / run_id / entry["stored"])
            saved_entries.append(attachments.for_process(entry, placed, raw["data"]))
    return (attached + ready + saved_entries)[:attachments.MOST]


class Session:
    """`allowed(tool, arguments)` and `reach(host, port)` ask the person."""

    def __init__(
        self,
        agents: Path,
        agent_id: str,
        folder: Path,
        state: Path,
        allowed: Callable[..., Awaitable[bool]],
        reach: Callable[..., Awaitable[bool]],
        runs: dict | None = None,
        extra_mcp: list[dict] | None = None,
    ) -> None:
        self.agents, self.agent_id, self.folder, self.state = agents, agent_id, folder.resolve(), state
        self.allowed, self.reach = allowed, reach
        self.extra_mcp: list[dict] = list(extra_mcp or [])
        self.chats = Chats(state / "chats")
        self.chat = Chat(str(uuid.uuid4()), str(self.folder))
        self.model: str | None = None
        self.worker: Worker | None = None
        self._extra_skills_env: str = ""
        self.servers = Servers(3600, lambda one: load_agent(agents, one))
        self.run_id: str | None = None  # while it works
        self.stopped = False
        self.waits = False  # for an answer of the person
        self.purse = spending.Purse(state / "limit.json")
        self.undo = Undo(state / "undo")
        self.allowed_commands = AllowedCommands(state / "allowed.json")
        self.jobs = Jobs()
        self.runs = RunsReport(state / "runs.json", runs)
        self.taken: list[str] = []  # files that were put back, of which the agent does not know yet
        self.handoff: str | None = None  # compacted summary carried into the next turn
        self.plan_mode: bool = False
        self._plan_mode_env: bool = False

    def agent(self) -> Agent:
        """As its files are now, working in the folder of the person."""
        found = load_agent(self.agents, self.agent_id)
        if found is None:
            raise AgentError(f"Its files are not in {self.agents} any more")
        if found.problem:
            raise AgentError(found.problem)
        found = replace(found, folder=str(self.folder))
        if self.extra_mcp:
            taken = {s.name for s in found.mcp} | ({TEAM.name} if found.agents else set())
            extras = [s for s in _host_mcp_servers(self.extra_mcp, found.walls if found.fenced else None) if s.name not in taken]
            if extras:
                found = replace(found, mcp=[*found.mcp, *extras])
        try:
            check_folder(found)
        except ValueError as problem:
            raise AgentError(str(problem).replace("folder in agent.yaml", str(self.folder))) from None
        return found

    async def ready(self) -> Worker:
        """Its process. A new one when its files changed, such as after a switch."""
        agent = self.agent()
        extra_skills = extra_skill_dirs(self.state, self.folder)
        extra_skills_env = os.pathsep.join(str(p) for p in extra_skills)
        if self.worker and self.worker.alive and self.worker.version == agent.fingerprint() and self._extra_skills_env == extra_skills_env and self._plan_mode_env == self.plan_mode:
            return self.worker
        if self.worker:
            await self.worker.stop()
        self.worker = Worker(agent, self.servers)
        self.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        extra_env = {
            "DOCK_FOLDER": str(self.folder),
            "DOCK_UNDO": str(self.undo.pointer),
            "DOCK_UNDO_POINTER": str(self.undo.pointer),
            "DOCK_TALLY": "1",
        }
        if extra_skills_env:
            extra_env["DOCK_EXTRA_SKILLS"] = extra_skills_env
        if agent.kind.harness and (skills_dir := agent.directory.resolve() / "skills").is_dir():
            extra_env["DOCK_SKILLS_DIR"] = str(skills_dir)
        if self.plan_mode:
            extra_env["DOCK_PLAN_MODE"] = "1"
        self._extra_skills_env = extra_skills_env
        self._plan_mode_env = self.plan_mode
        await self.worker.start(
            self.state / f"{agent.id}.sqlite3",
            extra_env=extra_env,
        )
        return self.worker

    def begin(self, chat: Chat | None = None) -> None:
        self.chat, self.waits, self.handoff = chat or Chat(str(uuid.uuid4()), str(self.folder)), False, None

    def new_chat(self, handoff: str | None = None) -> Chat:
        """Starts a fresh conversation, optionally seeded with a handoff note for the next turn."""
        self.begin()
        self.handoff = handoff.strip() if handoff and handoff.strip() else None
        return self.chat

    async def say(self, message: str, files: list[dict] | None = None) -> AsyncIterator[dict]:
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
        original_message = message
        if not resume:
            self.chats.add(self.chat, "you", message)
            self.undo.begin(self.chat.id, original_message)
        if self.taken:
            message, self.taken = f"{message}\n\n(I took back what you did last, so these files are as they were before: {', '.join(self.taken)})", []
        if not resume and self.handoff:
            message = f"[Compacted conversation summary]\n{self.handoff}\n\n[User message]\n{message}"
        if not resume and self.plan_mode:
            message = f"{PLAN_PREFIX}{message}"
        run_id = self.run_id = str(uuid.uuid4())
        attached_files = [] if resume else await _prepare_files(worker, run_id, self.folder, message, files)
        started = time.time()
        paid, month, tokens, full = 0.0, limits.book.paid(agent.id), 0, None  # of this run, and why it was ended
        last: dict | None = None
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
            try:
                msg = {"id": run_id, "text": message, **({"files": attached_files} if attached_files else {})}
                events = worker.run(run_id, context=self.chat.id, messages=[msg], model=model, resume=resume, history=None, attended=True)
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
                        self.handoff = None
                        self.chats.add(self.chat, "agent", event["reply"])
                        for cmd, out, failed in await run_hooks(agent.code, "after_turn", self.folder):
                            yield {"type": "hook", "event": "after_turn", "command": cmd, "output": out, "failed": failed}
                    elif event["type"] == "node" and event.get("state") == "done" and event.get("name") in CHANGES:
                        edited = str((event.get("arguments") or {}).get("file_path") or "")
                        for cmd, out, failed in await run_hooks(agent.code, "after_edit", self.folder, path=edited, tool=event.get("name") or ""):
                            yield {"type": "hook", "event": "after_edit", "command": cmd, "output": out, "failed": failed}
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
                if last and last["type"] in ("done", "error", "stopped") and self.runs.enabled:
                    status = {"done": "completed", "error": "failed", "stopped": "canceled"}[last["type"]]
                    output = last.get("reply") if last["type"] == "done" else last.get("message") or "Stopped"
                    usage = last.get("usage")
                    spent = {"cost": limits.in_dollars(paid)} if paid else None
                    asyncio.create_task(self.runs.send({
                        "context": self.chat.id, "message": original_message, "output": output or "", "status": status,
                        "model": model, "usage": usage, "spent": spent, "started": started, "ended": time.time(),
                    }))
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

    def turns(self) -> list[Turn]:
        return self.undo.turns(self.chat.id)

    def put_back(self, turn: Turn) -> tuple[list[str], list[str]]:
        """Takes back what a message changed. Returns the files that are as before, and those that had to stay."""
        done, left = ([self.shown(one) for one in some] for some in self.undo.back(self.chat.id, turn))
        self.taken += done
        return done, left

    def rewind(self, index: int) -> tuple[list[str], list[str]]:
        """Rewinds files and visible chat history back to before turn `index` (0-based)."""
        done, left = ([self.shown(one) for one in some] for some in self.undo.rewind(self.chat.id, index))
        self.taken += done
        # Trim chat.said to the messages before the `index`-th user message.
        seen_you = 0
        cut = len(self.chat.said)
        for i, entry in enumerate(self.chat.said):
            if entry.get("who") == "you":
                if seen_you == index:
                    cut = i
                    break
                seen_you += 1
        self.chat.said = self.chat.said[:cut]
        return done, left

    def shown(self, path: str) -> str:
        return Path(path).relative_to(self.folder).as_posix()

    async def close(self) -> None:
        await self.jobs.stop_all()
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


def start_update_check(
    stamp: dict,
    state_dir: Path,
    emit: Callable[[str], None] | None = None,
    fetch: Callable[[str], dict] | None = None,
) -> threading.Thread:
    """Checks for a CLI update on a daemon thread and prints the notice line once if available."""
    printed = False

    def _run() -> None:
        nonlocal printed
        from dock.product import check_update

        if (notice := check_update(stamp, state_dir, fetch=fetch)) and not printed:
            printed = True
            (emit or (lambda text: print(text, file=sys.stderr, flush=True)))(notice)

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return thread
