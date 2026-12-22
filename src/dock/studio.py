"""What the page needs beyond talking to agents: a look inside them, their files, their runs, and changing them."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import shutil
import time
import tomllib
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from dock import files, kinds, starters, system
from dock.agents import ID_PATTERN, Agent, load_agent
from dock.config import Settings
from dock.edit import Project
from dock.files import FileProblem
from dock.process import Inspector, Pool

log = logging.getLogger("dock")

MAX_BODY = 4 * 1024 * 1024
SETTINGS = {"name": str, "description": str, "model": str, "models": list, "env": list, "input": str, "output": str,
            "program": str, "folder": str, "asks": str}
HIDDEN = shutil.ignore_patterns(".*", "__pycache__", "node_modules")


def from_this_page(request: Request) -> bool:
    """A browser says where a write comes from. Programs that are not browsers send no Origin."""
    origin = request.headers.get("origin")
    return origin is None or urlsplit(origin).netloc.lower() == request.headers.get("host", "").lower() != ""


def not_copied(folder: str, names: list[str]) -> set[str]:
    return HIDDEN(folder, names) | {name for name in names if system.left_out(os.path.join(folder, name))}


class Studio:
    def __init__(self, settings: Settings, pool: Pool, hosted: dict, host: Callable) -> None:
        self.settings, self.pool, self.hosted, self.host = settings, pool, hosted, host
        self.inspector = Inspector(settings.state_dir)
        self.one_at_a_time = asyncio.Lock()

    # ---------- what every route does ----------

    async def change(self, work: Callable, *args):
        """Changes files, one change at a time. In a thread, as on Windows this may wait for another program."""
        async with self.one_at_a_time:
            return await asyncio.to_thread(work, *args)

    def reads(self, handler):
        async def route(request: Request):
            try:
                return JSONResponse(await handler(request, self.agent_of(request)))
            except FileProblem as problem:
                return JSONResponse({"error": str(problem), **problem.more}, problem.status)

        return route

    def writes(self, handler):
        async def route(request: Request):
            try:
                if not self.settings.edit:
                    raise FileProblem("Editing is off. Start the service with DOCK_EDIT=1", 403)
                if not from_this_page(request):
                    raise FileProblem("This request comes from another page", 403)
                if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                    raise FileProblem("Send application/json", 415)
                return JSONResponse(await handler(request, await self.body(request)))
            except FileProblem as problem:
                return JSONResponse({"error": str(problem), **problem.more}, problem.status)

        return route

    async def body(self, request: Request) -> dict:
        data = b""
        async for part in request.stream():
            data += part
            if len(data) > MAX_BODY:
                raise FileProblem("The text is too large", 413)
        try:
            value = json.loads(data)
        except (ValueError, RecursionError):
            value = None
        if not isinstance(value, dict):
            raise FileProblem("Send a JSON object")
        return value

    def agent_of(self, request: Request) -> Agent:
        agent = load_agent(self.settings.agents_dir, request.path_params["agent_id"])
        if agent is None:
            raise FileProblem("There is no such agent", 404)
        return agent

    def trash(self, name: str) -> Path:
        return self.settings.state_dir / "trash" / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}-{name}"

    def changed(self, agent_id: str) -> None:
        """New messages get the files as they are now."""
        self.pool.retire(agent_id)
        self.inspector.known.pop(agent_id, None)

    # ---------- reading ----------

    async def look(self, request: Request, agent: Agent) -> dict:
        if agent.id in self.pool.leaving:
            raise FileProblem("There is no such agent", 404)
        packages = None
        try:
            packages = tomllib.loads(await self.text(agent, "pyproject.toml"))["project"]["dependencies"]
        except (FileProblem, tomllib.TOMLDecodeError, KeyError, TypeError):
            pass
        about = {
            "entry": agent.entry, "input_setting": agent.input, "output_setting": agent.output, "packages": packages,
            "env": [{"name": name, "set": bool(os.environ.get(name))} for name in agent.env],
        }
        if agent.framework in kinds.KINDS:
            about |= {s.name: getattr(agent, s.name) for s in agent.kind.settings}
        if agent.problem:
            return {**about, "ok": False, "problem": agent.problem, "where": {"file": "agent.yaml", "line": 1}}
        return {**about, **await self.inspector.look(agent, "fresh" in request.query_params)}

    async def text(self, agent: Agent, path: str) -> str:
        return (await asyncio.to_thread(files.read, agent.directory, path))["text"]

    async def list_files(self, request: Request, agent: Agent) -> dict:
        return {"files": files.listing(agent.directory)}

    async def read_file(self, request: Request, agent: Agent) -> dict:
        return await asyncio.to_thread(files.read, agent.directory, request.path_params["path"])

    async def history(self, request: Request, agent: Agent) -> dict:
        return {"runs": (await self.host(agent)).ledger.history()}

    async def run(self, request: Request, agent: Agent) -> dict:
        found = (await self.host(agent)).ledger.details(request.path_params["run_id"])
        if found is None:
            raise FileProblem("There is no such run", 404)
        return found

    async def conversation(self, request: Request, agent: Agent) -> dict:
        """What was said in one conversation, so the page can go on with it after a reload."""
        ledger, context_id = (await self.host(agent)).ledger, request.path_params["context_id"]
        known = ledger.context(context_id)
        return {"runs": ledger.runs_in(context_id), "waiting": bool(known and known["waiting_task"])}

    # ---------- changing ----------

    async def save_file(self, request: Request, body: dict) -> dict:
        agent, version = self.agent_of(request), body.get("version")
        if not isinstance(body.get("text"), str) or not (version is None or isinstance(version, str)):
            raise FileProblem("Send text and version")
        saved = await self.change(files.write, agent.directory, request.path_params["path"], body["text"], version)
        self.changed(agent.id)
        return saved

    async def remove_file(self, request: Request, body: dict) -> dict:
        agent, path = self.agent_of(request), request.path_params["path"]
        if path == "agent.yaml":
            raise FileProblem("An agent needs its agent.yaml")
        await self.change(files.remove, agent.directory, path, str(body.get("version")), self.trash(agent.id))
        self.changed(agent.id)
        return {}

    async def save_settings(self, request: Request, body: dict) -> dict:
        """Changes single settings in agent.yaml and leaves its other lines and comments alone."""
        agent, version, values = self.agent_of(request), body.get("version"), body.get("values")
        if not isinstance(version, str) or not isinstance(values, dict) or not values:
            raise FileProblem("Send version and values")
        text = await self.text(agent, "agent.yaml")
        for name, value in values.items():
            kind = SETTINGS.get(name)
            if kind is None or not isinstance(value, kind) or (kind is list and not all(isinstance(v, str) for v in value)):
                raise FileProblem(f"{name} cannot be set to this")
            text = starters.with_setting(text, name, value)
        saved = await self.change(files.write, agent.directory, "agent.yaml", text, version)
        self.changed(agent.id)
        return saved

    async def edits(self, request: Request, agent: Agent) -> dict:
        """What can be added, changed and removed on the picture."""
        return await asyncio.to_thread(lambda: self.editor(agent)[0].offers().for_page())

    def editor(self, agent: Agent) -> tuple:
        if agent.problem or agent.framework not in kinds.KINDS or agent.kind.editor is None:
            raise FileProblem(agent.problem or "This agent can only be changed in the code", 422)
        project = Project(agent.directory)
        return agent.kind.editor(agent, project), project

    async def edit(self, request: Request, body: dict) -> dict:
        """One change on the picture. Without `versions` it only says what would change; with them it is saved."""
        agent, versions = self.agent_of(request), body.get("versions")
        action, at, values = body.get("action"), body.get("at") or "", body.get("values") or {}
        if not isinstance(action, str) or not isinstance(at, str) or not isinstance(values, dict) or not isinstance(versions, dict | None):
            raise FileProblem("Send action, at and values")

        def work() -> dict:
            editor, project = self.editor(agent)
            said = editor.apply(action, at, values)
            changes = project.changes()
            if not changes:
                raise FileProblem("Nothing is different")
            if versions is None:
                return {"note": said, "changes": changes}
            if {c["path"]: c["version"] for c in changes} != versions:
                raise FileProblem("The files were changed meanwhile", 409)
            # What the graph needs comes first, so a stop halfway leaves an agent that still works.
            for change in sorted(changes, key=lambda c: c["path"] == editor.source.path):
                change["saved"] = files.write(agent.directory, change["path"], change["after"], change["version"])["version"]
            return {"note": said, "changes": changes}

        done = await self.change(work)
        if versions is not None:
            self.changed(agent.id)
        return done

    def new_id(self, body: dict) -> str:
        agent_id = body.get("id")
        if not isinstance(agent_id, str) or not ID_PATTERN.fullmatch(agent_id):
            raise FileProblem("The id has lower case letters, digits and -, and starts with a letter or digit")
        if not system.good_name(agent_id):
            raise FileProblem(f"Windows does not allow a folder with the name '{agent_id}'")
        self.must_be_free(agent_id)
        return agent_id

    def must_be_free(self, agent_id: str) -> None:
        if os.path.lexists(self.settings.agents_dir / agent_id):
            raise FileProblem(f"There is already an agent '{agent_id}'", 409)

    def put_in_place(self, agent_id: str, fill: Callable[[Path], None]) -> dict:
        """Fills a hidden folder first, so the agent appears whole or not at all."""
        self.must_be_free(agent_id)
        self.settings.agents_dir.mkdir(parents=True, exist_ok=True)
        partial = self.settings.agents_dir / f".new-{secrets.token_hex(6)}"
        partial.mkdir()
        try:
            fill(partial)
            system.retry(os.rename, partial, self.settings.agents_dir / agent_id)
        except OSError as error:
            log.exception("Could not write agent %s", agent_id)
            raise FileProblem("The agent could not be written; see the service log", 500) from error
        finally:
            shutil.rmtree(partial, ignore_errors=True)
        return {"id": agent_id}

    async def create(self, request: Request, body: dict) -> dict:
        agent_id = self.new_id(body)
        made = kinds.files_for(str(body.get("kind")), agent_id, body)

        def fill(folder: Path) -> None:
            for name, text in made.items():
                (folder / name).write_bytes(files.encode(text))

        return await self.change(self.put_in_place, agent_id, fill)

    async def duplicate(self, request: Request, body: dict) -> dict:
        agent, agent_id = self.agent_of(request), self.new_id(body)
        name = starters.text_field(body, "name", "Name", one_line=True)
        text = starters.with_setting(await self.text(agent, "agent.yaml"), "name", name)

        def fill(folder: Path) -> None:
            shutil.copytree(agent.directory, folder, symlinks=True, ignore=not_copied, dirs_exist_ok=True)
            (folder / "agent.yaml").unlink()
            (folder / "agent.yaml").write_bytes(files.encode(text))

        return await self.change(self.put_in_place, agent_id, fill)

    async def delete(self, request: Request, body: dict) -> dict:
        """Moves the agent and what the service remembers of it to the trash folder."""
        agent = self.agent_of(request)
        if body.get("confirm") != agent.name:
            raise FileProblem("Type the name of the agent to delete it")
        entry = self.hosted.get(agent.id)
        if entry is not None and entry.executor.runs:
            raise FileProblem("The agent is working. Stop its runs first", 409)
        if agent.id in self.pool.leaving:
            raise FileProblem("The agent is being deleted", 409)
        self.pool.leaving.add(agent.id)  # it takes no message from here on
        try:
            # First its processes: Windows does not move a folder that is in use.
            await self.inspector.close(agent.id)
            if entry is not None:
                await entry.executor.close_questions("The agent was deleted")
            await self.pool.settled(agent.id)
            trash = self.trash(agent.id)
            await self.change(self.to_trash, agent, trash)
            if (entry := self.hosted.pop(agent.id, None)) is not None:
                await entry.close()
            await self.change(self.state_to_trash, agent, trash)
        finally:
            self.pool.leaving.discard(agent.id)
            self.changed(agent.id)
        return {}

    def to_trash(self, agent: Agent, trash: Path) -> None:
        trash.mkdir(parents=True, mode=0o700)
        try:
            system.move(agent.directory, trash / "agent")
        except system.InUse as error:
            trash.rmdir()
            raise FileProblem("Another program is using the agent's folder. Close it there and try again", 423) from error

    def state_to_trash(self, agent: Agent, trash: Path) -> None:
        try:
            for path in list(self.settings.state_dir.iterdir()):
                # An id has no dot, so this matches the files of this agent only.
                if path.name.startswith(f"{agent.id}."):
                    system.move(path, trash / path.name)
        except OSError as error:
            log.exception("Could not move all saved conversations of agent %s to the trash", agent.id)
            raise FileProblem("The agent is in the trash, but not all its conversations; see the service log", 500) from error

    def routes(self) -> list[Route]:
        one = "/agents/{agent_id}"
        return [
            Route("/agents", self.writes(self.create), methods=["POST"]),
            Route(one, self.writes(self.delete), methods=["DELETE"]),
            Route(f"{one}/duplicate", self.writes(self.duplicate), methods=["POST"]),
            Route(f"{one}/settings", self.writes(self.save_settings), methods=["PUT"]),
            Route(f"{one}/inside", self.reads(self.look)),
            Route(f"{one}/edits", self.reads(self.edits), methods=["GET"]),
            Route(f"{one}/edits", self.writes(self.edit), methods=["POST"]),
            Route(f"{one}/runs", self.reads(self.history)),
            Route(f"{one}/runs/{{run_id}}", self.reads(self.run)),
            Route(f"{one}/conversations/{{context_id:path}}", self.reads(self.conversation)),
            Route(f"{one}/files", self.reads(self.list_files)),
            Route(f"{one}/files/{{path:path}}", self.reads(self.read_file), methods=["GET"]),
            Route(f"{one}/files/{{path:path}}", self.writes(self.save_file), methods=["PUT"]),
            Route(f"{one}/files/{{path:path}}", self.writes(self.remove_file), methods=["DELETE"]),
        ]
