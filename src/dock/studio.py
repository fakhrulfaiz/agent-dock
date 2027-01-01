"""What the page needs beyond talking to agents: a look inside them, their files, their runs, and changing them."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import secrets
import shutil
import time
import tomllib
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
import yaml
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from dock import attachments, cases, checks, data, files, folders, forms, harness, judge, keys, kinds, knowledge, limits, linked, makers, making, needs, newer, notebooks, packing, pages, past, practice, product, programs, routes, sandbox, share, signing, starters, swaps, system, team, tracing, variables, versions, waiting, web
from dock.agents import Agent, list_agents, load_agent
from dock.apps import Apps
from dock.bring import bring, bring_linked, bring_notebook, choices, found_folder
from dock.config import Settings
from dock.edit import Project
from dock.edit.langgraph import TOOL
from dock.files import FileProblem
from dock.front import TICKET, Front
from dock.needs import Services
from dock.helper import Helper
from dock.mending import LOCKED, MONEY, Mender
from dock.prices import prices
from dock.process import AgentError, Inspector, Pool, forget_packages
from dock.repositories import Repositories
from dock.servers import OWN_SCREEN, Server, ServerProblem, Servers
from dock.servers import read as read_servers
from dock.serving import LOAD_SECONDS, WebServers, run_command, set_up
from dock.clis import Clis
from dock.trials import Job, Side, Trials, earlier, report, side_by_side, times_of, two_sides
from dock.improving import MOST_MONEY, RUNNING, Improver
from dock.improving import WORKING as IMPROVING
from dock.suggesting import WISH, WORKING, Suggester
from dock.ways import Ways, Wrong, read_body

log = logging.getLogger("dock")

PROGRAM_SECONDS = 30 * 60
MAX_BODY = 4 * 1024 * 1024
ON_PAGE = "Changed on the page"
RECENT = 50  # runs of all agents together
SETTINGS = {"name": str, "description": str, "model": str, "models": list, "env": list, "input": str, "output": str,
            "program": str, "folder": str, "account": str, "asks": str, "command": str, "build": str, "url": str, "token": str, "connection": str, "swap": str | dict, "runs_in": str, "network": str | list, "shows": dict, "page_state": dict, "page_tools": dict, "limits": dict, "record": bool, "memory": bool | str | dict, "serve": dict, "needs": dict, "setup": str, "values": dict, "optional": list, "accepts": list, "takes": dict, "returns": dict, "judge": dict, "check": dict}
CHECKS = {"limits": limits.read, "takes": lambda value: forms.read(value, "takes"), "returns": lambda value: forms.read(value, "returns"),
          "network": sandbox.read_network, "swap": swaps.read, "serve": web.read, "needs": needs.read, "values": variables.read_values, "shows": pages.read, "page_state": lambda value: forms.read(value, "page_state"), "page_tools": pages.read_tools, "check": checks.read}
HIDDEN = shutil.ignore_patterns(".*", "__pycache__", "node_modules")


def from_this_page(request: Request) -> bool:
    """A browser says where a write comes from. Programs that are not browsers send no Origin."""
    origin = request.headers.get("origin")
    return origin is None or urlsplit(origin).netloc.lower() == request.headers.get("host", "").lower() != ""


def not_copied(folder: str, names: list[str]) -> set[str]:
    return HIDDEN(folder, names) | {name for name in names if system.left_out(os.path.join(folder, name)) or files.made_by_tool(os.path.join(folder, name))}


def left_without(graph: dict | None, waiting: list[list[str]]) -> str:
    """Says how many conversations wait for an answer in a step that the graph no longer has, whoever changed it."""
    def places(graph: dict, inside: str = "") -> set[str]:
        return {place for node in graph["nodes"] for place in (inside + node["id"], *(places(node["graph"], f"{inside}{node['id']}:") if node.get("graph") else ()))}

    if not graph or not waiting:
        return ""
    known = places(graph)
    gone = [lost for paths in waiting if (lost := [path for path in paths if path and path not in known])]
    if not gone:
        return ""
    one, names = len(gone) == 1, ", ".join(sorted({path for paths in gone for path in paths}))
    return (f"{len(gone)} conversation{'' if one else 's'} wait{'s' if one else ''} for an answer in {names}, which is gone, so {'it' if one else 'they'} may not go on. "
            "Bring that step back, for example with an earlier version, or start again.")


def is_message(sent: bytes) -> bool:
    """Whether a request of A2A sends a message."""
    try:
        return json.loads(sent)["method"] in ("SendMessage", "SendStreamingMessage")
    except (ValueError, KeyError, TypeError, RecursionError):
        return False


class Studio:
    def __init__(self, settings: Settings, pool: Pool, hosted: dict, host: Callable, helper: Helper, servers: Servers, ways: Ways) -> None:
        self.helper, self.servers = helper, servers
        self.settings, self.pool, self.hosted, self.host = settings, pool, hosted, host
        self.inspector = Inspector(settings.state_dir, servers)
        self.clis = Clis(settings.state_dir)
        self.made: dict[str, tuple[str, bytes, float]] = {}  # programs to install, by the secret in their address, and until when
        self.one_at_a_time = asyncio.Lock()
        self.sign_ins = signing.SignIns()
        self.trials = Trials(settings.state_dir, servers)
        self.apps = Apps(settings.state_dir)
        self.services = Services(settings.state_dir, lambda agent, say: set_up(agent, settings.state_dir, say), self.changed, lambda agent_id: load_agent(settings.agents_dir, agent_id))
        needs.book.wake = self.services.wake
        self.loader = data.Loader(settings.state_dir, lambda agent, say, line, more: run_command(agent, settings.state_dir, say, line, LOAD_SECONDS, more), self.let_go, self.pool.retire)
        self.web = WebServers(settings.state_dir, self.services)
        self.front = Front(settings, lambda place: self.services.port_of(place) if "." in place else self.web.port_of(place), self.web.folder_of, self.services.direct_of, self.web.pages_of,
                           lambda agent_id: load_agent(settings.agents_dir, agent_id))
        self.repositories = Repositories(settings.state_dir / "brought")
        self.mender = Mender(self.inspector, helper, ways, self.change)
        self.suggester = Suggester(self.mender, helper, self.change)
        self.improver = Improver(self.mender, helper, self.change, settings.state_dir, servers)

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

    def writes(self, handler, files: bool = False, most: int = MAX_BODY):
        """`files`: some can come with it."""
        most = attachments.body_limit(self.settings.file_bytes) if files else most

        async def route(request: Request):
            try:
                self.may_write(request)
                return JSONResponse(await handler(request, await self.body(request, most)))
            except FileProblem as problem:
                return JSONResponse({"error": str(problem), **problem.more}, problem.status)

        return route

    def downloads(self, handler):
        """A file, by its run and its id."""
        async def route(request: Request):
            try:
                found = await handler(request, self.agent_of(request), request.path_params["run"], request.path_params["file"])
            except FileProblem as problem:
                return JSONResponse({"error": str(problem)}, problem.status)
            return found or JSONResponse({"error": "There is no such file any more"}, 404)

        return route

    def may_write(self, request: Request) -> None:
        if not self.settings.edit:
            raise FileProblem("Editing is off. Start the service with DOCK_EDIT=1", 403)
        if not from_this_page(request):
            raise FileProblem("This request comes from another page", 403)
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise FileProblem("Send application/json", 415)

    async def body(self, request: Request, most: int = MAX_BODY) -> dict:
        data = b""
        async for part in request.stream():
            data += part
            if len(data) > most:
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

    async def rewrite(self, agent: Agent, why: str, work: Callable, *args):
        """Changes files of an agent, so that there is a version before and after."""
        def noted():
            versions.note(self.settings.state_dir, agent)
            done = work(*args)
            if (now := load_agent(self.settings.agents_dir, agent.id)) is not None:
                versions.note(self.settings.state_dir, now, why)
            return done

        if agent.fenced:
            # A file that is replaced is no longer covered in a fence that is there already, so its processes end first.
            await self.pool.end(agent.id)
            await self.servers.leave(agent.code)
        try:
            return await self.change(noted)
        finally:
            self.changed(agent.id)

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
            "env": [{"name": name, "key": agent.key_for(name), "set": bool(agent.value_of(agent.key_for(name)))} for name in agent.env],
            "connection": {"id": agent.connection.id, "variable": agent.connection.variable, "key": agent.connection.key} if agent.connection else None,
            "swap": {"to": agent.swap.written(), "held": [name if agent.key_for(name) == name else f"{name}={agent.key_for(name)}" for name in agent.swap.held], "seen": swaps.seen(self.settings.state_dir, agent.id)} if agent.swap else None, "code_model": agent.code_model if agent.swap else agent.model, "answering_model": agent.model,
            "record": agent.record, "memory": agent.memory_setting, "accepts": agent.accepts,
            "check": agent.check.written() if agent.check else None, "judge": agent.judge.for_page() if agent.judge else None,
            **{name: {"fields": forms.fields(schema), "short": forms.is_short(schema)} for name, schema in (("takes", agent.takes), ("returns", agent.returns), ("page_state", agent.page_state))},
            "missing": agent.missing(), "runs_in": agent.runs_in, "network": agent.network,
            "data": not agent.problem and await asyncio.to_thread(data.has, agent, self.settings.state_dir),
            "shows": {"state": [one for one in agent.shows.state if one not in forms.names(agent.page_state)], "tools": list(agent.shows.tools), "reasoning": agent.shows.reasoning},
            "page_tools": [{"name": t.name, "about": t.description, "fields": forms.fields(t.schema), "schema": None if t.schema == pages.NOTHING or forms.is_short(t.schema) else t.schema} for t in agent.page_tools.values()],
            "limits": {**agent.limits.for_page(), "usual": {**limits.usual().for_page(), "at_once": None if agent.kind.shared else agent.kind.processes or self.settings.crew_processes}, "used": limits.book.used(agent.id), "paid": limits.book.paid(agent.id), "checked": None},
        }
        if agent.framework in kinds.KINDS:
            about |= {s.name: getattr(agent, s.name) for s in agent.kind.settings}
        if agent.problem:
            return {**about, "ok": False, "problem": agent.problem, "where": {"file": "agent.yaml", "line": 1}}
        if "about" in request.query_params:  # what agent.yaml says, at once: installing and loading can take minutes
            return {**about, "ok": True}
        self.pool.refresh(agent)  # on Windows a build, or a change of its packages, waits until they are gone
        found = await self.inspector.look(agent, "fresh" in request.query_params, "settled" in request.query_params)
        about["limits"]["checked"] = "call" if agent.connection or agent.swap else None if not found["ok"] else "message" if "usage" in found["abilities"] else "never"
        return {**about, **await self.warned(agent, found)}

    async def warned(self, agent: Agent, found: dict) -> dict:
        """What was found in an agent, or in a changed copy of it, with a word about conversations that it would leave behind."""
        gone = found["ok"] and left_without(found.get("graph"), (await self.host(agent)).ledger.places_waiting())
        return {**found, "warnings": [*found.get("warnings", []), gone]} if gone else found

    async def text(self, agent: Agent, path: str) -> str:
        return (await asyncio.to_thread(files.read, agent.directory, path))["text"]

    async def publish(self, request: Request, agent: Agent) -> dict:
        return await asyncio.to_thread(packing.plan, self.settings, agent)

    async def list_files(self, request: Request, agent: Agent) -> dict:
        return {"files": files.listing(agent.directory, pictures=files.MAX_PICTURE)}

    async def read_file(self, request: Request, agent: Agent) -> dict:
        return await asyncio.to_thread(files.read, agent.directory, request.path_params["path"])

    async def picture(self, request: Request) -> Response:
        try:
            name, kind, data = await asyncio.to_thread(files.picture, self.agent_of(request).directory, request.path_params["path"])
        except FileProblem as problem:
            return JSONResponse({"error": str(problem)}, problem.status)
        return attachments.download(name, kind, data)

    async def history(self, request: Request, agent: Agent) -> dict:
        """Those that match, newest first, see dock.past. `mark` is that of an earlier answer: when nothing changed since then, none are sent."""
        return await self.of_past(request, agent, past.listed)

    async def totals(self, request: Request, agent: Agent) -> dict:
        found = await self.of_past(request, agent, past.totals)
        if "choices" in found:
            names = {f"app:{app['id']}": app["name"] for app in self.apps.listed()}  # runs from before the name was kept
            found["choices"]["from"] = [{**one, "name": one["name"] or names.get(one["id"])} for one in found["choices"]["from"]]
        return found

    async def of_past(self, request: Request, agent: Agent, look: Callable) -> dict:
        ledger = (await self.host(agent)).ledger
        mark = ledger.mark
        if request.query_params.get("mark") == mark:
            return {"mark": mark, "same": True}
        try:
            return {"mark": mark, **await asyncio.to_thread(look, ledger.path, request.query_params)}
        except ValueError as problem:
            raise FileProblem(str(problem)) from None

    async def recent(self, request: Request) -> JSONResponse:
        """The latest runs of all agents, newest first."""
        found = [
            {**run, "agent": agent.id}
            for agent in list_agents(self.settings.agents_dir) if (self.settings.state_dir / f"{agent.id}.dock.sqlite3").exists()
            for run in (await self.host(agent)).ledger.history(RECENT)
        ]
        return JSONResponse({"runs": sorted(found, key=lambda run: run["started"], reverse=True)[:RECENT]})

    async def run(self, request: Request, agent: Agent) -> dict:
        ledger, run_id = (await self.host(agent)).ledger, request.path_params["run_id"]
        found = await asyncio.to_thread(past.one, ledger.path, run_id)
        if found is None and (latest := ledger.latest_of(run_id)):  # the chat knows its task
            found = await asyncio.to_thread(past.one, ledger.path, latest["id"])
        if found is None:
            raise FileProblem("There is no such run", 404)
        calls = (await self.host(agent)).ledger.calls(found["id"]) if found["kept"] else []
        return {**found, "practice": practice.possible(agent, found.get("steps") or [], calls)}

    async def traced(self, request: Request, agent: Agent) -> tuple[dict, list[dict], list[dict]]:
        """The steps and calls of a run and what changed in its state, or of the latest run of a task, as that is what the chat knows."""
        host, run_id = await self.host(agent), request.path_params["run_id"]
        if live := next((run for run in host.executor.runs.values() if run_id in (run.id, run.task_id)), None):
            return {"run": live.id, "live": True}, tracing.whole([{**step, **live.kept.get(step["id"], {})} for step in live.steps.values()], list(live.calls.known.values())), live.calls.changes
        if (found := host.ledger.details(run_id) or host.ledger.latest_of(run_id)) is None:
            raise FileProblem("There is no such run", 404)
        kept = host.ledger.recorded(found["id"])
        return {"run": found["id"], "live": False}, tracing.whole(found["steps"], [one for one in kept if one["kind"] != "state"]), [one for one in kept if one["kind"] == "state"]

    async def trace(self, request: Request, agent: Agent) -> dict:
        about, items, changes = await self.traced(request, agent)
        return {**about, "state": bool(changes), "items": tracing.outline(items)}

    async def trace_state(self, request: Request, agent: Agent) -> dict:
        """The state at the end of a run, or as it is now."""
        return {"state": tracing.state_after((await self.traced(request, agent))[2])}

    async def trace_item(self, request: Request, agent: Agent) -> dict:
        _, items, changes = await self.traced(request, agent)
        found = next((one for one in items if one["id"] == request.path_params["item"]), None)
        if found is None:
            raise FileProblem("This step was not kept", 404)
        return {**found, "state_before": tracing.state_before(changes, found["id"]), "state_after": tracing.state_after(changes, found["id"])}

    async def conversation(self, request: Request, agent: Agent) -> dict:
        """What was said in one conversation, so the page can go on with it after a reload."""
        ledger, context_id = (await self.host(agent)).ledger, request.path_params["context_id"]
        known = ledger.context(context_id)
        return {"runs": ledger.runs_in(context_id), "waiting": bool(known and known["waiting_task"])}

    # ---------- its web server ----------

    async def server_state(self, request: Request, agent: Agent) -> dict:
        serve = agent.serve
        suggested = None if serve else await asyncio.to_thread(web.suggest, agent.code)
        if suggested and not suggested.endswith("/") and (not agent.kind.code or agent.in_sandbox):
            suggested = None
        return {"command": serve.written() if serve else None, "beside": serve.pages.folder if serve and serve.pages else None, "suggested": suggested, "port_variable": serve.port_variable if serve else "PORT", **self.web.about(agent.id),
                "address": self.front.address(request, agent.id), "public": self.front.choices.of(agent.id)["public"], "web_port": self.front.port}

    async def server_has(self, request: Request, agent: Agent) -> dict:
        """What it would show, before anybody starts it."""
        return await asyncio.to_thread(routes.of, agent.code)

    async def pages_elsewhere(self, request: Request, agent: Agent) -> dict:
        """The pages of its web app that are in another folder of the repository it came from."""
        if agent.runs_in or not agent.kind.code or agent.serve and agent.serve.pages:
            return {"folders": []}
        return {"folders": (await self.repositories.pages_for(agent))[1]}

    async def pages_said(self, request: Request, agent: Agent) -> dict:
        """`pages` as agent.yaml has it, for a page that changes the command beside it."""
        about = yaml.safe_load((await self.change(files.read, agent.directory, "agent.yaml"))["text"]) or {}
        return {"said": (about.get("serve") or {}).get("pages")}

    async def bring_pages(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        if agent.linked:
            raise FileProblem("Its code is in a folder of yours, where agent-dock adds no pages")
        if agent.runs_in:
            raise FileProblem("Pages beside the server work for an agent without a fence")
        if self.web.about(agent.id)["state"] in ("starting", "running"):
            raise FileProblem("Stop the web app first", 409)
        one, there = await self.repositories.pages_for(agent)
        if body.get("folder") not in there:
            raise FileProblem("There are no such pages in the repository of this agent", 404)
        await self.change(self.repositories.add_pages, one, agent.directory, body["folder"])
        self.changed(agent.id)
        return await self.server_state(request, self.agent_of(request))

    async def start_server(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        if agent.problem:
            raise FileProblem(agent.problem, 422)
        # Without this a person who has a database of their own would get another one.
        on = needs.book.on.get(agent.id, {})
        if any(name not in on and any(not keys.keys.own(agent.id, agent.key_for(one)) and not keys.value(agent.key_for(one)) for one in need.gives) for name, need in agent.requires.items()):
            self.services.begin(agent)
            self.changed(agent.id)
        await self.front.listen()
        await self.web.start(agent)
        self.front.choices.set(agent.id, on=True)
        return await self.server_state(request, agent)

    async def stop_server(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        await self.web.stop(agent.id)
        self.front.doors.shut(agent.id)
        self.front.choices.set(agent.id, on=False)
        return await self.server_state(request, agent)

    async def share_server(self, request: Request, body: dict) -> dict:
        """Whether anybody who reaches the address may use it, or only who is signed in here."""
        agent = self.agent_of(request)
        if not isinstance(body.get("public"), bool):
            raise FileProblem("Send public as true or false")
        self.front.choices.set(agent.id, public=body["public"])
        return await self.server_state(request, agent)

    async def open_server(self, request: Request, agent: Agent) -> dict:
        """An address that lets the person in once, for a new window or the frame of this page."""
        address = self.front.address(request, agent.id)
        if address is None:
            raise FileProblem("Set DOCK_WEB_URL to the address of the port for apps", 409)
        return {"url": f"{address}?{TICKET}={self.front.doors.ticket(agent.id, request.headers.get('origin'))}"}

    # ---------- its chat for other people ----------

    async def share_state(self, request: Request, agent: Agent) -> dict:
        shares = self.front.shares
        shared = await asyncio.to_thread(shares.of, agent.id)
        base = self.front.web_url or self.front.base(request)
        return {"who": shared["who"] if shared else None, "visitor": shared["visitor"] if shared else share.VISITOR, "day": shared["day"] if shared else share.DAY,
                "used": await asyncio.to_thread(shares.used, agent.id), "address": f"{base}/{agent.id}/chat/" if base else None, "base": self.front.web_url, "fixed": bool(self.settings.web_url),
                "port": self.front.port or self.settings.web_port, "not_for": {who: share.hindrance(agent, who) for who in share.WAYS}, "page": await self.page_share(request, agent)}

    async def page_share(self, request: Request, agent: Agent) -> dict | None:
        """The same for its own page. None: its code has none that agent-dock knows how to start."""
        if agent.serve is None and not await asyncio.to_thread(web.suggest, agent.code):
            return None
        shared, now = await asyncio.to_thread(self.front.shares.of, share.page_of(agent.id)), self.web.about(agent.id)
        base = self.front.web_url or self.front.base(request)
        return {"who": "anyone" if self.front.choices.of(agent.id)["public"] else shared["who"] if shared else None, "address": f"{base}/{agent.id}/app/" if base else None,
                "ready": agent.serve is not None, "state": now["state"], "problem": now["problem"], "pages": now["pages"], "limited": bool(agent.connection or agent.swap),
                "not_for": {who: share.hindrance(agent, who, page=True) for who in share.WAYS}}

    async def share_page(self, request: Request, agent: Agent, who: str, password: str | None) -> None:
        """Its page has a door of its own already, so everybody who has the password gets one."""
        if agent.serve is None:
            raise FileProblem("Start its web app under Settings first, so that its command is known", 409)
        place, public = share.page_of(agent.id), self.front.choices.of(agent.id)["public"]
        if self.web.about(agent.id)["state"] not in ("starting", "running"):
            await self.start_server(request, {})
        if who == "password":
            await asyncio.to_thread(self.front.shares.set, place, who, password, share.VISITOR, share.DAY)
        else:
            await asyncio.to_thread(self.front.shares.forget, place)
        self.front.choices.set(agent.id, public=who == "anyone")
        if password is not None or public != (who == "anyone"):
            self.front.doors.shut(agent.id)

    async def start_share(self, request: Request, body: dict) -> dict:
        agent, what = self.agent_of(request), body.get("what", "chat")
        if what not in ("chat", "page"):
            raise FileProblem("Send what as chat or page")
        before = self.front.shares.of(share.page_of(agent.id) if what == "page" else agent.id)
        who, password, visitor, day = body.get("who"), body.get("password"), body.get("visitor", share.VISITOR), body.get("day", share.DAY)
        if who not in share.WAYS:
            raise FileProblem("Send who as password or anyone")
        if password is not None and (not isinstance(password, str) or not share.SHORTEST <= len(password) <= 200):
            raise FileProblem(f"The password needs at least {share.SHORTEST} letters", 422)
        if who == "password" and password is None and not (before and before["hash"]):
            raise FileProblem("Choose a password", 422)
        if any(isinstance(many, bool) or not isinstance(many, int) or not 1 <= many <= 1_000_000 for many in (visitor, day)):
            raise FileProblem("Messages a day must be a whole number, 1 or more", 422)
        if reason := share.hindrance(agent, who, page=what == "page"):
            raise FileProblem(reason, 422)
        if what == "page":
            await self.share_page(request, agent, who, password)
            return await self.share_state(request, agent)
        await self.front.listen()
        await asyncio.to_thread(self.front.shares.set, agent.id, who, password, visitor, day)
        return await self.share_state(request, agent)

    async def stop_share(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        if body.get("what") == "page":
            await asyncio.to_thread(self.front.shares.forget, share.page_of(agent.id))
            self.front.choices.set(agent.id, public=False)
            self.front.doors.shut(agent.id)
        else:
            await asyncio.to_thread(self.front.shares.forget, agent.id)
        return await self.share_state(request, agent)

    async def set_share_address(self, request: Request, body: dict) -> dict:
        """The address people reach the port at. One for all agents."""
        if self.settings.web_url:
            raise FileProblem("DOCK_WEB_URL says the address already", 409)
        value = body.get("address")
        value = value.strip().rstrip("/") if isinstance(value, str) else None
        if value is None or value and not share.ADDRESS.fullmatch(value):
            raise FileProblem("Write it like https://chat.example.com", 422)
        await asyncio.to_thread(self.front.shares.set_address, value)
        return {"base": value}

    async def start_chosen(self) -> None:
        """What agents need, and the apps, that were on when agent-dock ended."""
        if self.front.shares.any():
            try:
                await self.front.listen()
            except FileProblem as problem:
                log.error("The shared chats could not open: %s", problem)
        await self.services.resume(list_agents(self.settings.agents_dir))
        for agent_id, one in self.front.choices.all().items():
            agent = load_agent(self.settings.agents_dir, agent_id) if one.get("on") is True else None
            if agent is None or agent.problem or agent.serve is None:
                continue
            try:
                await self.front.listen()
                await self.web.start(agent)
            except FileProblem as problem:
                log.error("The app of agent %s could not start: %s", agent_id, problem)

    # ---------- what it needs ----------

    def in_use(self, agent_id: str) -> bool:
        """Whether something may ask its database now."""
        app, job = self.web.running.get(agent_id), self.trials.jobs.get(agent_id)
        return (self.pool.at_work(agent_id) or app is not None and app.task is not None and app.state != "ended" or self.loader.busy(agent_id) or job is not None and job.running
                or self.mender.running(agent_id) or any(many > 0 and place.split(".")[0] == agent_id for place, many in self.front.sockets.items()))

    async def list_needs(self, request: Request, agent: Agent) -> dict:
        found = await self.services.about(agent) if agent.requires else []
        suggested = {"needs": {}, "setup": None, "others": []}
        if not agent.requires and agent.kind.code and not agent.runs_in and not agent.problem:
            read = await asyncio.to_thread(variables.read_by_code, agent.code)
            suggested = await asyncio.to_thread(needs.suggest, agent.code, list(dict.fromkeys((*agent.env, *read))))
        return {"needs": found, "pages": await self.services.pages(agent) if any(one["state"] == "running" for one in found) else [], "docker": shutil.which("docker") is not None, "command": agent.setup, "setup": self.services.setting_up(agent.id), "others": suggested["others"],
                "suggested": [{"name": name, "title": needs.known(one["image"]).title, "image": one["image"], "gives": list(one.get("gives", {}))} for name, one in suggested["needs"].items()],
                "suggested_setup": suggested["setup"]}

    async def start_needs(self, request: Request, body: dict) -> dict:
        """Starts what agent.yaml lists. When it lists nothing, what was found in the code is written there first."""
        agent = self.agent_of(request)
        if agent.problem:
            raise FileProblem(agent.problem, 422)
        if not agent.requires:
            read = await asyncio.to_thread(variables.read_by_code, agent.code)
            found = await asyncio.to_thread(needs.suggest, agent.code, list(dict.fromkeys((*agent.env, *read))))
            if not found["needs"]:
                raise FileProblem("Nothing was found that this agent needs")
            now = await asyncio.to_thread(files.read, agent.directory, "agent.yaml")
            text = starters.with_setting(now["text"], "needs", found["needs"])
            if found["setup"] and not agent.setup:
                text = starters.with_setting(text, "setup", found["setup"])
            await self.rewrite(agent, ON_PAGE, files.write, agent.directory, "agent.yaml", text, now["version"])
            agent = self.agent_of(request)
        if agent.id in self.services.asleep:
            await self.services.rouse(agent.id)
        else:
            self.services.begin(agent)
        self.changed(agent.id)
        return await self.list_needs(request, agent)

    async def stop_needs(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        await self.web.stop(agent.id)  # it would only fail without them
        self.front.choices.set(agent.id, on=False)
        await self.services.stop(agent)
        self.changed(agent.id)
        return await self.list_needs(request, agent)

    async def erase_needs(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        if body.get("confirm") != agent.name:
            raise FileProblem("Type the name of the agent to delete its data")
        await self.web.stop(agent.id)
        self.front.choices.set(agent.id, on=False)
        await self.services.erase(agent)
        self.changed(agent.id)
        return await self.list_needs(request, agent)

    # ---------- its data ----------

    async def let_go(self, agent: Agent) -> None:
        """Before data is loaded: a store in a file can be open in one process only, so those of the agent end first."""
        await self.services.ready(agent)
        self.pool.retire(agent.id)
        await self.pool.settled(agent.id)

    async def list_data(self, request: Request, agent: Agent) -> dict:
        return {**await asyncio.to_thread(self.loader.about, agent), "inside": await self.services.inside(agent), "pages": await self.services.pages(agent)}

    async def sign_in_need(self, request: Request, body: dict) -> dict:
        """The address of a page of a service, which works once and for this browser, and what that page asks for."""
        agent = self.agent_of(request)
        page = next((one for one in await self.services.pages(agent) if (one["name"], one["port"]) == (body.get("name"), body.get("port"))), None)
        if page is None:
            raise FileProblem("It has no page, or does not run", 404)
        await self.front.listen()
        place = f"{agent.id}.{page['name']}.{page['port']}"
        if (address := self.front.address(request, place)) is None:
            raise FileProblem("Say in DOCK_WEB_URL where the port of web apps is reached", 409)
        base = urlsplit(address)
        path = page["path"].removeprefix("/").replace("{direct}", quote(f"bolt{'+s' if base.scheme == 'https' else ''}://{base.hostname}:{base.port or 443}", safe=""))
        ticket = f"{TICKET}={self.front.doors.ticket(place, None)}"
        return {"url": f"{address}{path}{'&' if '?' in path else '?'}{ticket}", **self.services.sign_in(agent, page["name"])}

    async def load_data(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        if agent.problem:
            raise FileProblem(agent.problem, 422)
        if waiting.held(self.settings.state_dir, agent.id):
            raise FileProblem(waiting.WORDS, 409)
        if missing := agent.unfilled():
            raise FileProblem(f"Needs values: {', '.join(missing)}", 409)
        entry = self.hosted.get(agent.id)
        if entry is not None and entry.executor.runs:
            raise FileProblem("The agent is working. Wait until it is done", 409)
        self.loader.begin(agent)
        return await self.list_data(request, agent)

    async def stop_data(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        await self.loader.stop(agent.id)
        return await self.list_data(request, agent)

    async def add_data(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        await asyncio.to_thread(self.loader.add, agent, body.get("name"), body.get("data"))
        return await self.list_data(request, agent)

    async def remove_data(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        await asyncio.to_thread(self.loader.remove, agent, body.get("name"))
        return await self.list_data(request, agent)

    async def save_memory(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        namespace = str(body.get("namespace") or "default")
        key = str(body.get("key") or "")
        source = str(body.get("source") or "store")
        if "value" not in body:
            raise FileProblem("Send value")
        await asyncio.to_thread(data.put_memory, self.settings.state_dir, agent, namespace, key, body["value"], source)
        return await self.list_data(request, agent)

    async def remove_memory(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        namespace, key, source = body.get("namespace"), body.get("key"), body.get("source")
        if (namespace is None) != (key is None):
            raise FileProblem("Give both namespace and key, or neither")
        await asyncio.to_thread(data.forget, self.settings.state_dir, agent, namespace, key, source)
        return await self.list_data(request, agent)

    # ---------- changing ----------

    async def save_file(self, request: Request, body: dict) -> dict:
        agent, version = self.agent_of(request), body.get("version")
        if not isinstance(body.get("text"), str) or not (version is None or isinstance(version, str)):
            raise FileProblem("Send text and version")
        return await self.rewrite(agent, ON_PAGE, files.write, agent.directory, request.path_params["path"], body["text"], version)

    async def remove_file(self, request: Request, body: dict) -> dict:
        agent, path = self.agent_of(request), request.path_params["path"]
        if path == "agent.yaml":
            raise FileProblem("An agent needs its agent.yaml")
        await self.rewrite(agent, ON_PAGE, files.remove, agent.directory, path, str(body.get("version")), self.trash(agent.id))
        return {}

    async def save_settings(self, request: Request, body: dict) -> dict:
        """Changes single settings in agent.yaml and leaves its other lines and comments alone."""
        agent, version, values = self.agent_of(request), body.get("version"), body.get("values")
        if not isinstance(version, str) or not isinstance(values, dict) or not values:
            raise FileProblem("Send version and values")
        text = await self.text(agent, "agent.yaml")
        for name, value in values.items():
            kind = SETTINGS.get(name)
            if kind is None or not isinstance(value, kind) or (isinstance(value, list) and not all(isinstance(v, str) for v in value)):
                raise FileProblem(f"{name} cannot be set to this")
            if check := CHECKS.get(name):
                try:
                    check(value or None)
                except ValueError as problem:
                    raise FileProblem(str(problem)) from None
            if name in ("judge", "check"):
                try:
                    if name == "judge":
                        judge.read(value or None, agent.connection, agent.model)
                    else:
                        checks.fits(replace(agent, check=checks.read(value or None)))
                except ValueError as problem:
                    raise FileProblem(str(problem)) from None
            text = starters.with_setting(text, name, None if name == "record" and value else value)  # kept is what it is without the line
        return await self.rewrite(agent, ON_PAGE, files.write, agent.directory, "agent.yaml", text, version)

    async def offered(self, request: Request, body: dict) -> dict:
        """The tools of the MCP servers that its code names. It starts them, as a message would."""
        agent = self.agent_of(request)
        if agent.kind.adapter != "_dock_langgraph":
            raise FileProblem("Only a LangGraph agent can be asked for this", 404)
        try:
            worker = await self.pool.acquire(agent)
            try:
                return {"servers": await worker.offered()}
            finally:
                self.pool.release(worker)
        except AgentError as problem:
            raise FileProblem(str(problem), 502) from None

    # ---------- a harness ----------

    async def harness(self, request: Request, agent: Agent) -> dict:
        if not agent.kind.harness:
            raise FileProblem("This agent is no harness", 404)
        mcp_tools = None
        if agent.servers and getattr(self.pool, "servers", None) is not None:
            try:
                mcp_tools, _ = await self.pool.servers.tools_for(agent.code, agent.servers)
            except Exception:
                mcp_tools = None
        return await asyncio.to_thread(harness.parts, agent, mcp_tools)

    async def harness_work(self, request: Request, agent: Agent) -> dict:
        if not agent.kind.harness:
            raise FileProblem("This agent is no harness", 404)
        return {"folder": str(harness.work_dir(agent)), "files": await asyncio.to_thread(harness.work_files, agent)}

    async def harness_work_file(self, request: Request, agent: Agent) -> dict:
        if not agent.kind.harness:
            raise FileProblem("This agent is no harness", 404)
        return await asyncio.to_thread(harness.read_work_file, agent, request.path_params["path"])

    async def switch_parts(self, request: Request, body: dict) -> dict:
        """Turns parts on or off, or says whether they ask first. All of them are one version."""
        agent = self.agent_of(request)
        text, version = await self.change(harness.changed, agent, body.get("changes"))
        await self.rewrite(agent, ON_PAGE, files.write, agent.directory, harness.FILE, text, version)
        return await self.harness(request, agent)

    async def add_to_harness(self, request: Request, body: dict) -> dict:
        """A new skill or subagent, or more of the ready tools."""
        agent = self.agent_of(request)
        if body.get("group") == "tools":
            names = starters.tools_field(body)
            if not names:
                raise FileProblem("Choose a tool")
            there = any(one["path"] == "tools.py" for one in await self.change(files.listing, agent.directory))
            now = await self.change(files.read, agent.directory, "tools.py") if there else None
            text = starters.more_tools(now["text"], names, TOOL) if now else starters.tools_file(names, TOOL)
            await self.rewrite(agent, ON_PAGE, files.write, agent.directory, "tools.py", text, now and now["version"])
        elif body.get("group") == "commands":
            text, version = await self.change(harness.set_command, agent, body.get("name"), body.get("run"), body.get("about"))
            await self.rewrite(agent, ON_PAGE, files.write, agent.directory, harness.FILE, text, version)
        else:
            path, text = await self.change(harness.new, agent, body.get("group"), body.get("name"), body.get("about"))
            await self.rewrite(agent, ON_PAGE, files.write, agent.directory, path, text, None)
        return await self.harness(request, agent)

    async def scaffold_cli(self, request: Request, body: dict) -> dict:
        """Creates an optional standalone cli/ package in the harness folder."""
        agent = self.agent_of(request)
        if not agent.kind.harness:
            raise FileProblem("This agent is no harness", 404)
        command = str(body.get("command") or agent.id).strip()
        await self.rewrite(agent, ON_PAGE, harness.add_cli_scaffold, agent.directory, command)
        return await self.harness(request, agent)

    async def make_program(self, request: Request, body: dict) -> dict:
        """A file that installs the harness as a command. Its address works for a while without a token, as the program that installs it has none."""
        agent, command, memory = self.agent_of(request), str(body.get("command") or "").strip(), body.get("memory") is True
        look, report_runs, update, runs = product.clean_look(body.get("look")), body.get("runs") is True, None, None
        if (address := body.get("updates")) is not None:
            if not isinstance(address, str) or not re.fullmatch(r"https?://[^\s/?#@]+(/[^\s?#@]*)?", address) or len(address) > 300:
                raise FileProblem("updates is the address of agent-dock, such as https://dock.example")
            await asyncio.to_thread(product.made, agent, command, memory, None, look)  # says what is wrong before a key is kept
            key = await self.change(self.clis.key, agent.id, command, memory, look, report_runs)
            base = address.rstrip("/")
            update = {"address": f"{base}/programs/latest", "key": key}
            runs = {"address": f"{base}/programs/runs", "key": key, "on": report_runs, "command": command}
        name, data, _ = await asyncio.to_thread(product.made, agent, command, memory, update, look, runs)
        now = time.monotonic()
        self.made = {secret: one for secret, one in self.made.items() if one[2] > now}
        while len(self.made) >= 10:
            self.made.pop(next(iter(self.made)))
        secret = secrets.token_urlsafe(24)
        self.made[secret] = (name, data, now + PROGRAM_SECONDS)
        return {"path": f"/programs/{secret}/{name}", "name": name, "size": len(data), "minutes": PROGRAM_SECONDS // 60}

    async def clis_of(self, request: Request, agent: Agent) -> dict:
        return {"clis": self.clis.of(agent.id)}

    async def end_updates(self, request: Request, body: dict) -> dict:
        """A CLI that is installed goes on working, but gets nothing new from here."""
        agent = self.agent_of(request)
        await self.change(self.clis.remove, agent.id, str(body.get("command")))
        return {"clis": self.clis.of(agent.id)}

    async def give_latest(self, request: Request):
        """What an installed CLI gets when it asks for a newer one, with its own key."""
        key = request.headers.get("authorization", "").removeprefix("Bearer ")
        one = await self.change(self.clis.who, key) if key.startswith("cli_") else None
        agent = load_agent(self.settings.agents_dir, one["agent"]) if one else None
        if agent is None:
            return JSONResponse({"error": "agent-dock gives no updates for it any more"}, 404)
        try:
            src = str(request.query_params.get("from") or "")
            runs_addr = src.removesuffix("/latest") + "/runs" if src.endswith("/latest") else ""
            runs = {"address": runs_addr, "key": key, "on": bool(one.get("runs")), "command": one["command"]} if runs_addr else None
            name, data, mark = await asyncio.to_thread(product.made, agent, one["command"], one["memory"], {"address": src, "key": key}, one.get("look"), runs)
        except FileProblem as problem:
            return JSONResponse({"error": str(problem)}, 409)
        if mark == request.query_params.get("mark"):
            return Response(status_code=204)
        return Response(data, media_type="application/octet-stream", headers={"X-Name": name, "Cache-Control": "no-store"})

    async def take_cli_run(self, request: Request):
        """Records one finished turn sent by an opt-in harness CLI."""
        key = request.headers.get("authorization", "").removeprefix("Bearer ")
        one = await self.change(self.clis.who, key) if key.startswith("cli_") else None
        if one is None or load_agent(self.settings.agents_dir, one["agent"]) is None:
            return JSONResponse({"error": "Not allowed"}, 401)
        try:
            body = await request.json()
        except ValueError:
            return JSONResponse({"error": "Send JSON"}, 400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "Send a JSON object"}, 400)
        status = str(body.get("status") or "completed")
        if status not in ("completed", "failed", "canceled"):
            status = "completed"
        now = time.time()
        started = float(body["started"]) if isinstance(body.get("started"), (int, float)) else now
        ended = float(body["ended"]) if isinstance(body.get("ended"), (int, float)) else now
        context = str(body.get("context") or "cli")[:100]
        message, output = str(body.get("message") or ""), str(body.get("output") or "")
        model = str(body["model"])[:200] if isinstance(body.get("model"), str) else None
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else None
        spent = body.get("spent") if isinstance(body.get("spent"), dict) else None
        entry = self.hosted.get(one["agent"])
        if entry is not None:
            run_id = await asyncio.to_thread(entry.ledger.record_cli, one["command"], context, message, output, status, model, usage, spent, started, ended)
        else:
            from dock.ledger import Ledger

            def write() -> str:
                ledger = Ledger(self.settings.state_dir / f"{one['agent']}.dock.sqlite3")
                try:
                    return ledger.record_cli(one["command"], context, message, output, status, model, usage, spent, started, ended)
                finally:
                    ledger.close()

            run_id = await asyncio.to_thread(write)
        return JSONResponse({"id": run_id})

    async def give_program(self, request: Request):
        name, data, until = self.made.get(request.path_params["secret"], ("", b"", 0))
        if not name or name != request.path_params["name"] or until < time.monotonic():
            return JSONResponse({"error": "This address is no longer valid. Make the program again"}, 404)
        return attachments.download(name, "application/octet-stream", data)

    async def take_from_harness(self, request: Request, body: dict) -> dict:
        """A skill with all its files, a subagent, or a slash command goes away."""
        agent = self.agent_of(request)
        part = str(body.get("part") or "")
        if body.get("group") == "commands" or part.startswith("commands/"):
            name = body.get("name") or part.removeprefix("commands/")
            text, version = await self.change(harness.remove_command, agent, name)
            await self.rewrite(agent, ON_PAGE, files.write, agent.directory, harness.FILE, text, version)
            return await self.harness(request, agent)
        changes = await self.change(harness.without, agent, part)
        await self.rewrite(agent, ON_PAGE, files.apply, agent.directory, changes, self.trash(agent.id))
        return await self.harness(request, agent)

    async def list_parts(self, request: Request, agent: Agent) -> dict:
        """The agents in its code, as one of them may lead the others. Nothing is run."""
        return await asyncio.to_thread(choices, Project(agent.directory), agent.entry)

    async def choose_part(self, request: Request, body: dict) -> dict:
        """Lets another agent of the same code answer."""
        agent = self.agent_of(request)
        found = await asyncio.to_thread(choices, Project(agent.directory), agent.entry)
        one = next((one for one in found["agents"] if one["entry"] == body.get("entry")), None)
        if one is None:
            raise FileProblem("There is no such agent in this code")
        await self.change(partial(self.helper.keep, entry=one["entry"]), agent)  # a repair keeps what a person chose
        now = await self.change(files.read, agent.directory, "agent.yaml")
        text = starters.with_setting(starters.with_setting(now["text"], "entry", one["entry"]), "framework", one["framework"])
        return await self.rewrite(agent, ON_PAGE, files.write, agent.directory, "agent.yaml", text, now["version"])

    # ---------- versions ----------

    async def list_versions(self, request: Request, agent: Agent) -> dict:
        origin = await self.change(newer.origin_of, agent)
        return {"versions": await self.change(versions.listed, self.settings.state_dir, agent), "origin": origin.about if origin else None}

    async def newer_code(self, request: Request, body: dict) -> dict:
        """Asks the Git address the agent came from. Nothing of what it finds is used, installed or run."""
        return (await self.repositories.newer(self.agent_of(request)))[1]

    async def take_newer(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        origin, found = await self.repositories.newer(agent)
        if not found["newer"] or found["commit"] != body.get("commit"):
            raise FileProblem("There is another commit by now. Look again", 409)
        await self.rewrite(agent, f"Newer code, commit {origin.commit[:12]}", newer.take, agent, found, body.get("shown"), origin, self.trash(agent.id))
        return {"commit": origin.commit}

    async def version(self, request: Request, agent: Agent) -> dict:
        """What going back to it would change."""
        return await self.change(versions.difference, self.settings.state_dir, agent, request.path_params["number"])

    async def go_back(self, request: Request, body: dict) -> dict:
        """The agent as it was in an earlier version. That makes a new one, so nothing is lost."""
        agent, number = self.agent_of(request), request.path_params["number"]

        def work() -> None:
            found = versions.difference(self.settings.state_dir, agent, number)
            if found["now"] != body.get("now"):
                raise FileProblem("The agent was changed meanwhile. Look again", 409)
            if not found["changes"]:
                raise FileProblem("The agent is like this already")
            files.apply(agent.directory, found["changes"], self.trash(agent.id))

        await self.rewrite(agent, f"Back to version {number}", work)
        return {"number": versions.note(self.settings.state_dir, self.agent_of(request))}

    async def size_of_recorded(self, request: Request, agent: Agent) -> dict:
        return {"size": (await self.host(agent)).ledger.size_of_recorded()}

    async def forget_recorded(self, request: Request, body: dict) -> dict:
        """Deletes what went in and out of the steps of all runs of an agent. The runs stay."""
        return {"runs": (await self.host(self.agent_of(request))).ledger.forget_recorded()}

    # ---------- repairing, and tests ----------

    async def run_of(self, agent: Agent, run_id) -> tuple[dict, str]:
        """A run, by its own id or that of its task, and what was said before it in its conversation."""
        ledger = (await self.host(agent)).ledger
        found = (ledger.details(run_id) or ledger.latest_of(run_id)) if isinstance(run_id, str) else None
        if found is None:
            raise FileProblem("There is no such run", 404)
        return found, earlier(ledger.runs_in(found["context"]), found["id"])

    async def files_of(self, agent: Agent, run: dict) -> list[dict]:
        """The files that came with the message of a run."""
        ledger, found = (await self.host(agent)).ledger, []
        for one in run["files"]:
            if one["by"] == "person":
                known = ledger.file(run["id"], one["id"])
                if known is None or not known[1].is_file():
                    raise FileProblem(f"The file {one['name']} of this message is gone", 404)
                found.append({"name": one["name"], "type": one["type"], "data": await asyncio.to_thread(known[1].read_bytes)})
        return found

    async def repair(self, request: Request, body: dict) -> dict:
        """What the coding agent has to know of a run. Nothing is sent: a person reads it first, and may change it."""
        agent, wrong = self.agent_of(request), body.get("wrong")
        if not isinstance(wrong, str | None):
            raise FileProblem("wrong must be text")
        run, before = await self.run_of(agent, body.get("run"))
        await self.change(self.helper.repair, agent, run["id"])
        return {"text": report(run, before, wrong)}

    async def trial(self, request: Request, agent: Agent) -> dict:
        job = self.trials.jobs.get(agent.id)
        return {"trial": job.for_page() if job else None}

    async def start_trial(self, request: Request, body: dict) -> dict:
        """Tries the message of a run, or all kept tests, with the agent as it is or with the change that is not saved yet. With `sides`, the tests on both of them."""
        agent, changed, run, practices, answers = self.agent_of(request), body.get("changed") is True, None, body.get("practice") is True, None
        self.helper.must_have_code(agent)
        if self.improver.running(agent.id):
            raise FileProblem(IMPROVING, 409)
        if practices and (why := practice.lacks(agent)):
            raise FileProblem(why)
        if body.get("tests") is True:
            found, _ = await asyncio.to_thread(cases.read, agent.directory)
            if (kept_back := body.get("kept_back")) is not None:  # only those that are kept back from coding agents, or only the others
                found = [one for one in found if one.kept_back is kept_back]
            if not found:
                raise FileProblem("This agent has no tests yet" if kept_back is None else "This agent has no such tests")
            if practices:
                if body.get("agents") is not None or body.get("sides") is not None:
                    raise FileProblem("A practice run says nothing about another model or agent, so it does not compare")
                if not (found := [one for one in found if one.practice]):
                    raise FileProblem("No test has answers to practice with. Open a run and press Keep as test")
            if body.get("agents") is not None:
                sides = await self.change(side_by_side, self.settings.agents_dir, agent, body["agents"])
                return {"trial": self.trials.start(agent, Job.of(found, sides, times=times_of(body.get("times")), tests=True)).for_page()}
            if body.get("sides") is not None:
                sides = await self.change(two_sides, self.settings.state_dir, agent, body["sides"], self.unsaved, self.helper.packages_of(agent), self.trials.root)
                return {"trial": self.trials.start(agent, Job.of(found, sides, times=times_of(body.get("times")), tests=True)).for_page()}
        else:
            run, before = await self.run_of(agent, body.get("run"))
            found, sent = [cases.Case(run["message"], before=before)], await self.files_of(agent, run)
            if practices:
                answers = practice.answers_of(agent, run["steps"], (await self.host(agent)).ledger.calls(run["id"]))
        changes = await self.change(self.unsaved, agent) if changed else []
        if changed and not changes:
            raise FileProblem("Nothing is changed yet")
        version = await self.change(versions.note, self.settings.state_dir, agent)
        job = Job.of(found, [Side(version, changed, tuple(changes), self.helper.packages_of(agent), run and run["model"])], practice=practices, tests=run is None, run=run and run["id"])
        if run:
            job.results[0].sent, job.results[0].answers = sent, answers
        return {"trial": self.trials.start(agent, job).for_page()}

    def unsaved(self, agent: Agent) -> list[dict]:
        """What a coding agent changed and nobody saved yet."""
        return self.helper.changes(agent)["changes"]

    async def trial_file(self, request: Request, agent: Agent, run: str, file: str) -> Response | None:
        found = (job := self.trials.jobs.get(agent.id)) and job.file(run, file)
        return attachments.download(found["name"], found["type"], found["data"]) if found else None

    async def stop_trial(self, request: Request, body: dict) -> dict:
        await self.trials.stop(self.agent_of(request).id)
        return {}

    async def tests(self, request: Request, agent: Agent) -> dict:
        about = {"judge": agent.judge.for_page() if agent.judge else None}
        try:
            found, version = await asyncio.to_thread(cases.read, agent.directory)
            return {**about, "tests": [{"has": [], "lacks": [], **one.written()} for one in found], "version": version, "problem": None}
        except FileProblem as problem:
            return {**about, "tests": [], "version": None, "problem": str(problem)}

    async def keep_test(self, request: Request, body: dict) -> dict:
        """Keeps the message of a run, or another one, as a test."""
        agent, before, sent, answers = self.agent_of(request), body.get("before"), [], []
        self.helper.must_have_code(agent)
        if (message := body.get("message")) is None:
            run, before = await self.run_of(agent, body.get("run"))
            message, sent = run["message"], await self.files_of(agent, run)
            with contextlib.suppress(FileProblem):  # a test without them is one too
                answers = practice.answers_of(agent, run["steps"], (await self.host(agent)).ledger.calls(run["id"])) if practice.lacks(agent) is None else []
        one = cases.case({**{name: body.get(name) for name in cases.KNOWN}, "message": message, "before": before, "files": None if sent else body.get("files")})
        await self.change(cases.add, agent.directory, one, sent, practice.written(answers) if answers else b"")
        return await self.tests(request, agent)

    async def practice_of(self, request: Request, agent: Agent) -> dict:
        """What models and tools answer in the practice run of a test."""
        path = await asyncio.to_thread(self.practice_file, agent, request.query_params.get("file"))
        return {"answers": await asyncio.to_thread(practice.read, agent.directory, path)}

    async def save_practice(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        answers = practice.checked(body.get("answers"))
        path = await asyncio.to_thread(self.practice_file, agent, body.get("file"))
        await self.change(practice.write, agent.directory, path, answers)
        return {"answers": await asyncio.to_thread(practice.read, agent.directory, path)}

    @staticmethod
    def practice_file(agent: Agent, path) -> str:
        if path not in {one.practice for one in cases.read(agent.directory)[0] if one.practice}:
            raise FileProblem("No test has this file", 404)
        return path

    async def save_tests(self, request: Request, body: dict) -> dict:
        agent, version = self.agent_of(request), body.get("version")
        if not isinstance(version, str | None):
            raise FileProblem("Send tests and version")
        await self.change(cases.replace, agent.directory, body.get("tests"), version, self.settings.file_bytes)
        return await self.tests(request, agent)

    async def suggested_tests(self, request: Request, agent: Agent) -> dict:
        return {"job": self.suggester.state(agent.id)}

    async def suggest_tests(self, request: Request, body: dict) -> dict:
        """Has the coding agent read the agent and think of tests. Nothing is kept: the page shows them, and a person saves some."""
        agent, wish = self.agent_of(request), body.get("wish") or ""
        if not isinstance(wish, str) or len(wish) > WISH:
            raise FileProblem(f"wish is a text of at most {WISH} characters")
        if agent.id in self.pool.leaving:
            raise FileProblem("The agent is being deleted", 409)
        self.not_reading(agent)
        return {"job": self.suggester.start(agent, wish.strip())}

    async def improvement(self, request: Request, agent: Agent) -> dict:
        return {"job": self.improver.state(agent.id)}

    async def improve(self, request: Request, body: dict) -> dict:
        """Has the coding agent change a harness in two ways, and tries each on its tests. The best one waits in the copy for a person."""
        agent, money = self.agent_of(request), body.get("money")
        if isinstance(money, bool) or not isinstance(money, int | float) or not 0 < money <= MOST_MONEY:
            raise FileProblem(f"money is an amount in US dollars, up to {MOST_MONEY:.0f}")
        if agent.id in self.pool.leaving:
            raise FileProblem("The agent is being deleted", 409)
        self.not_reading(agent)
        if (last := self.trials.jobs.get(agent.id)) and last.running:
            raise FileProblem(RUNNING, 409)
        rounds = 1 if body.get("rounds") is None else body.get("rounds")
        if isinstance(rounds, bool) or not isinstance(rounds, int):
            raise FileProblem("rounds is a whole number")
        return {"job": self.improver.start(agent, float(money), times_of(body.get("times")), rounds=rounds)}

    async def stop_improving(self, request: Request, body: dict) -> dict:
        """Ends it, or forgets how it went. What waits in the copy stays."""
        agent = self.agent_of(request)
        if self.improver.running(agent.id):
            await self.improver.stop(agent.id)
        else:
            self.improver.forget(agent.id)
        return {"job": self.improver.state(agent.id)}

    async def stop_suggesting(self, request: Request, body: dict) -> dict:
        """Ends it, or forgets what was suggested."""
        agent = self.agent_of(request)
        if self.suggester.running(agent.id):
            await self.suggester.stop(agent.id)
        else:
            self.suggester.forget(agent.id)
        return {"job": self.suggester.state(agent.id)}

    # ---------- prices ----------

    async def list_prices(self, request: Request) -> JSONResponse:
        for agent in list_agents(self.settings.agents_dir):  # so that a person can choose from the models they use
            for model in filter(None, (agent.model, *agent.models)):
                prices.of(model)
        return JSONResponse(prices.listed())

    async def set_price(self, request: Request, body: dict) -> dict:
        return await self.priced(prices.put, body.get("model"), body)

    async def remove_price(self, request: Request, body: dict) -> dict:
        return await self.priced(prices.remove, body.get("model"))

    async def priced(self, work: Callable, *args) -> dict:
        try:
            await self.change(work, *args)
        except ValueError as problem:
            raise FileProblem(str(problem)) from None
        return prices.listed()

    # ---------- other models ----------

    async def list_swaps(self, request: Request) -> JSONResponse:
        return JSONResponse({"providers": swaps.listed(), "usual": swaps.usual(self.settings.state_dir)})

    async def set_usual(self, request: Request, body: dict) -> dict:
        if not isinstance(text := body.get("usual"), str):
            raise FileProblem("Send usual")
        try:
            await self.change(swaps.set_usual, self.settings.state_dir, text)
        except ValueError as problem:
            raise FileProblem(str(problem)) from None
        return {"providers": swaps.listed(), "usual": swaps.usual(self.settings.state_dir)}

    async def set_provider(self, request: Request, body: dict) -> dict:
        try:
            await self.change(
                swaps.save_provider, self.settings.state_dir,
                str(body.get("id") or ""), str(body.get("name") or ""), str(body.get("base") or ""), body.get("variable"),
            )
        except ValueError as problem:
            raise FileProblem(str(problem)) from None
        return {"providers": swaps.listed(), "usual": swaps.usual(self.settings.state_dir)}

    async def remove_provider(self, request: Request, body: dict) -> dict:
        try:
            await self.change(swaps.remove_provider, self.settings.state_dir, str(body.get("id") or ""))
        except ValueError as problem:
            raise FileProblem(str(problem)) from None
        return {"providers": swaps.listed(), "usual": swaps.usual(self.settings.state_dir)}

    async def models_of(self, request: Request) -> JSONResponse:
        """What a provider has to choose from. Asked when a person opens the list."""
        if (one := swaps.all_answers().get(request.path_params["provider"])) is None:
            raise FileProblem("There is no such provider", 404)
        key = keys.value(one.variable) if one.variable else "none"
        if not key:
            return JSONResponse({"models": []})
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                found = await client.get(f"{one.address(request.path_params['provider'])}/models", headers={"Authorization": f"Bearer {key}", "x-api-key": key, "anthropic-version": "2023-06-01"})
            names = [str(m["id"]).removeprefix("models/") for m in found.json()["data"]]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise FileProblem(f"{one.name} did not say which models it has", 502) from None
        return JSONResponse({"models": sorted(names)[:1000]})

    # ---------- tokens for apps ----------

    async def list_skills(self, request: Request) -> JSONResponse:
        return JSONResponse({"skills": await asyncio.to_thread(knowledge.every)})

    async def skills_for(self, request: Request, agent: Agent) -> dict:
        return {"skills": await asyncio.to_thread(lambda: knowledge.every(knowledge.used_by(agent.directory, agent.framework)))}

    async def list_apps(self, request: Request) -> JSONResponse:
        return JSONResponse({"apps": self.apps.listed()})

    async def add_app(self, request: Request, body: dict) -> dict:
        """Answers with the token, which nobody can see again."""
        name, wanted, known = body.get("name"), body.get("agents"), [agent.id for agent in list_agents(self.settings.agents_dir)]
        if not isinstance(name, str) or not name.strip():
            raise FileProblem("Give the app a name", 422)
        if not isinstance(wanted, list) or not wanted or not all(one in known for one in wanted):
            raise FileProblem("Choose the agents it may talk to", 422)
        app, token = await self.change(self.apps.add, name, wanted)
        return {"id": app, "token": token}

    async def remove_app(self, request: Request, body: dict) -> dict:
        if not await self.change(self.apps.remove, request.path_params["app"]):
            raise FileProblem("There is no such app", 404)
        return {}

    # ---------- keys ----------

    async def list_keys(self, request: Request) -> JSONResponse:
        """The names of all keys, where each comes from and who uses it. Never a value."""
        users: dict[str, list[dict]] = {name: [] for name in keys.keys.saved if "/" not in name}
        listed, own = list_agents(self.settings.agents_dir), []
        names = {agent.id: agent.name for agent in listed}
        for agent in listed:
            free = agent.without()
            for name in agent.variables:
                for_it = agent.variables_for(name)
                if keys.keys.own(agent.id, name):  # it has a value of its own, or uses that of another
                    if (there := keys.keys.same_as(agent.id, name)) is None:
                        if variables.is_secret(name) or makers.maker_of(name):
                            own.append({"name": name, "maker": makers.maker_of(name), "agent": {"id": agent.id, "name": agent.name},
                                        "users": [{"id": one, "name": names[one]} for one in dict.fromkeys(one for one, _ in keys.keys.users_of(name, agent.id)) if one in names]})
                    elif not there[0]:
                        users.setdefault(there[1], []).append({"id": agent.id, "name": agent.name, "for": for_it})
                    continue
                if any(needs.book.giver(agent.id, agent.requires, one) or one in dict.fromkeys(x for need in agent.requires.values() for x in need.gives) for one in for_it):
                    continue  # filled in by what runs beside it
                if not keys.value(name) and for_it and all(one in free or one in agent.values for one in for_it):
                    continue  # nobody has to give it
                users.setdefault(name, []).append({"id": agent.id, "name": agent.name, "for": for_it})
            if agent.judge and (name := agent.judge.connection.key) not in agent.variables:
                users.setdefault(name, []).append({"id": agent.id, "name": agent.name, "for": []})
        by_agent = []
        for agent in listed:
            mine = [one for one in self.described(agent) if (one["secret"] or one["maker"]) and not one["need"] and not one["later"] and one["from"] != "code"]
            there = {one["key"] for one in mine} | {agent.key_for(name) for name in agent.env}
            # A connection, an MCP server and a judge take shared keys only.
            shared = [name for name in dict.fromkeys((*agent.variables, *([agent.judge.connection.key] if agent.judge else []))) if name not in there]
            if mine or shared:
                by_agent.append({"id": agent.id, "name": agent.name, "variables": mine, "shared": [{"name": name, "set": bool(keys.value(name))} for name in shared]})
        return JSONResponse({"by_agent": by_agent, "locked": keys.keys.locked, "makers": makers.listed(), "own": own, "keys": [{"name": name, "maker": makers.maker_of(name), "from": keys.keys.origin(name), "agents": users[name]} for name in sorted(users)]})

    async def set_key(self, request: Request, body: dict) -> dict:
        await self.change(keys.keys.put, request.path_params["name"], body.get("value"))
        self.key_changed(request.path_params["name"])
        return {}

    async def remove_key(self, request: Request, body: dict) -> dict:
        await self.change(keys.keys.remove, request.path_params["name"])
        self.key_changed(request.path_params["name"])
        return {}

    async def list_variables(self, request: Request, agent: Agent) -> dict:
        """Those of env, each with whether it has a value, and those the code reads that are not in env."""
        found = await asyncio.to_thread(self.described, agent)
        read = await asyncio.to_thread(variables.read_by_code, agent.code) if agent.framework in kinds.KINDS else []
        return {"variables": found, "suggested": [name for name in read if name not in agent.env]}

    def described(self, agent: Agent) -> list[dict]:
        """The variables of env. A secret value is never sent."""
        found, free = [], agent.without()
        for name in agent.env:
            key = agent.key_for(name)
            own, shared = keys.keys.own(agent.id, key), keys.value(key)
            secret = variables.is_secret(name) or variables.is_secret(key) or makers.maker_of(key) is not None
            giver = needs.book.giver(agent.id, agent.requires, name)
            if giver:
                own = agent.value_of(key)
            found.append({
                "name": name, "key": key, "same_as": self.said_of(keys.keys.same_as(agent.id, key)), "need": giver, "secret": secret, "maker": makers.maker_of(key),
                "from": "need" if giver else "agent" if own else keys.keys.origin(key) if shared else "file" if name in agent.values else "code" if name in free else None,
                "later": next((one.title for one in agent.requires.values() if name in one.gives), None),  # filled in once that is started
                # Only what was typed on the page: what the service was started with stays there.
                "value": None if secret else own or keys.keys.saved.get(key) or (None if shared else agent.values.get(name)),
                "default": free.get(name, ""),
            })
        return found

    def said_of(self, there: tuple[str, str] | None) -> dict | None:
        """Where a key comes from, for a person."""
        if there is None:
            return None
        other = load_agent(self.settings.agents_dir, there[0]) if there[0] else None
        return {"agent": other.name if other else there[0], "name": there[1]}

    def variable_of(self, request: Request) -> tuple[Agent, str]:
        agent, name = self.agent_of(request), request.path_params["name"]
        if name not in agent.env:
            raise FileProblem(f"{name[:100]} is not in env of agent.yaml", 404)
        return agent, agent.key_for(name)

    async def set_variable(self, request: Request, body: dict) -> dict:
        """The key of a known provider is shared by all agents that name it. Every other value is for this agent only."""
        agent, key = self.variable_of(request)
        if (same := body.get("same_as")) is not None:
            if not isinstance(same, dict) or not isinstance(same.get("name"), str) or not isinstance(same.get("agent"), str) or "/" in same["name"] or ":" in same["name"]:
                raise FileProblem("same_as needs the name of a key, and the id of its agent or nothing")
            name = request.path_params["name"]
            if variables.plain_name(name) != name and variables.plain_name(name) != variables.plain_name(same["name"]):
                raise FileProblem(f"{name} is shown to everybody who opens the pages, so it can only use a key of the same name")
            await self.change(keys.keys.use, agent.id, key, same["agent"], same["name"])
            self.changed(agent.id)
            return {}
        owner = "" if makers.maker_of(key) and body.get("only") is not True else agent.id
        await self.change(keys.keys.put, key, body.get("value"), owner)
        self.key_changed(key) if not owner else self.changed(agent.id)
        for other, _ in keys.keys.users_of(key, owner):
            self.changed(other)
        return {}

    async def remove_variable(self, request: Request, body: dict) -> dict:
        """Only the value that is for this agent. A shared one is removed under Keys and accounts."""
        agent, key = self.variable_of(request)
        await self.change(keys.keys.remove, key, agent.id)
        self.changed(agent.id)
        return {}

    async def try_key(self, request: Request, body: dict) -> dict:
        return await makers.attempt(request.path_params["name"])

    def key_changed(self, name: str) -> None:
        """New messages get the new key. What is running keeps the one it has."""
        for agent in list_agents(self.settings.agents_dir):
            if name in agent.variables or any(one == agent.id for one, _ in keys.keys.users_of(name)):
                self.changed(agent.id)
        for agent_id in list(self.helper.pool.workers):  # the coding agent there may be one with this key
            self.helper.pool.retire(agent_id)

    # ---------- coding agents on this computer ----------

    async def list_programs(self, request: Request) -> JSONResponse:
        return JSONResponse(self.programs())

    async def install_program(self, request: Request, body: dict) -> dict:
        await programs.install(request.path_params["program"])
        return self.programs()

    def programs(self) -> dict:
        return {"programs": [{**one, "signing_in": self.sign_ins.account(one["id"]), "finished": self.sign_ins.last.get(one["id"])} for one in programs.listed()]}

    async def sign_in(self, request: Request, body: dict) -> dict:
        account = body.get("account", "")
        if not isinstance(account, str):
            raise FileProblem("account must be text")
        link = await self.sign_ins.start(request.path_params["program"], account)
        return {"link": link, **self.programs()}

    async def cancel_sign_in(self, request: Request, body: dict) -> dict:
        await self.sign_ins.cancel(request.path_params["program"])
        return self.programs()

    # ---------- choosing a folder ----------

    async def list_folders(self, request: Request) -> JSONResponse:
        """Only for the forms of the page, so it goes with editing."""
        try:
            if not self.settings.edit:
                raise FileProblem("Editing is off. Start the service with DOCK_EDIT=1", 403)
            return JSONResponse(await asyncio.to_thread(folders.look, request.query_params.get("path", "").strip(), self.settings))
        except FileProblem as problem:
            return JSONResponse({"error": str(problem)}, problem.status)

    # ---------- MCP servers ----------

    async def tool_servers(self, request: Request, agent: Agent) -> dict:
        """The agent's MCP servers, and what each offers now."""
        about = await asyncio.to_thread(files.read, agent.directory, "agent.yaml")
        found = await asyncio.gather(*(self.offer(agent, server) for server in agent.mcp))
        return {"version": about["version"], "problem": agent.problem, "screen": OWN_SCREEN in agent.servers, "servers": [
            {"name": s.name, **self.written(s), "missing": s.missing(), **offer} for s, offer in zip(agent.mcp, found)
        ]}

    async def offer(self, agent: Agent, server: Server) -> dict:
        try:
            return {"problem": None, "offers": (await self.servers.look(agent.code, server))["tools"]}
        except ServerProblem as problem:
            return {"problem": str(problem), "offers": []}

    async def try_server(self, request: Request, body: dict) -> dict:
        """What a server offers, before it is saved. With a command, this runs it."""
        [server] = self.servers_in({str(body.get("name")): body.get("server")})
        agent = self.agent_of(request)
        if agent.fenced and server.command:
            server = replace(server, fenced=agent.walls)
        return {"server": self.written(server), **await self.offer(agent, server)}

    @staticmethod
    def written(server: Server) -> dict:
        return {key: list(value) if isinstance(value := getattr(server, key), tuple) else value for key in ("url", "token", "command", "env", "tools", "ask")}

    @staticmethod
    def servers_in(value) -> list[Server]:
        try:
            return read_servers(value)
        except ValueError as error:
            raise FileProblem(str(error)) from None

    async def save_servers(self, request: Request, body: dict) -> dict:
        agent, version = self.agent_of(request), body.get("version")
        if not isinstance(version, str) or not isinstance(body.get("servers"), dict):
            raise FileProblem("Send version and servers")
        found = {s.name: {key: value for key, value in self.written(s).items() if value} for s in self.servers_in(body["servers"])}
        text = starters.with_setting(await self.text(agent, "agent.yaml"), "mcp", found)
        return await self.rewrite(agent, ON_PAGE, files.write, agent.directory, "agent.yaml", text, version)

    # ---------- other agents ----------

    async def mates(self, request: Request, agent: Agent) -> dict:
        """The other agents it may ask, and those it could."""
        load = lambda agent_id: load_agent(self.settings.agents_dir, agent_id)  # noqa: E731
        found = await asyncio.to_thread(files.read, agent.directory, "agent.yaml")
        everyone = await asyncio.to_thread(list_agents, self.settings.agents_dir)
        return {
            "version": found["version"], "agents": {m.id: {"ask": m.ask, "about": m.about} for m in agent.agents},
            "others": [{"id": one.id, "name": one.name, "icon": one.icon, "framework": one.framework, "description": one.description, "circle": team.reaches(one.id, agent.id, load)} for one in everyone if one.id != agent.id],
        }

    async def save_mates(self, request: Request, body: dict) -> dict:
        agent, version = self.agent_of(request), body.get("version")
        if not isinstance(version, str) or not isinstance(body.get("agents"), dict):
            raise FileProblem("Send version and agents")
        try:
            wanted = team.read(body["agents"], agent.id)
        except ValueError as problem:
            raise FileProblem(str(problem)) from None
        value = {m.id: {**({"ask": True} if m.ask else {}), **({"about": m.about} if m.about else {})} for m in wanted}
        text = starters.with_setting(await self.text(agent, "agent.yaml"), "agents", value if any(value.values()) else list(value))
        return await self.rewrite(agent, ON_PAGE, files.write, agent.directory, "agent.yaml", text, version)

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
        agent, shown = self.agent_of(request), body.get("versions")
        action, at, values = body.get("action"), body.get("at") or "", body.get("values") or {}
        if not isinstance(action, str) or not isinstance(at, str) or not isinstance(values, dict) or not isinstance(shown, dict | None):
            raise FileProblem("Send action, at and values")

        def work() -> dict:
            editor, project = self.editor(agent)
            said = editor.apply(action, at, values)
            changes = project.changes()
            if not changes:
                raise FileProblem("Nothing is different")
            if shown is None:
                return {"note": said, "changes": changes}
            if {c["path"]: c["version"] for c in changes} != shown:
                raise FileProblem("The files were changed meanwhile", 409)
            # What the graph needs comes first, so a stop halfway leaves an agent that still works.
            for change in sorted(changes, key=lambda c: c["path"] == editor.source.path):
                change["saved"] = files.write(agent.directory, change["path"], change["after"], change["version"])["version"]
            return {"note": said, "changes": changes}

        if shown is not None:
            return await self.rewrite(agent, ON_PAGE, work)
        found = await self.change(work)
        return {**found, "note": " ".join(filter(None, (found["note"], self.left_behind(agent, (await self.host(agent)).ledger, action, at))))}

    @staticmethod
    def left_behind(agent: Agent, ledger, action: str, at: str) -> str:
        """Says how many conversations wait for an answer in what is about to go."""
        if agent.kind.waits or action not in ("remove", "remove_field", "change_field"):
            return ""
        count = sum(any(path == at or path.startswith(f"{at}:") for path in paths) if action == "remove" else True for paths in ledger.places_waiting())
        if not count:
            return ""
        one, where = count == 1, " in this node" if action == "remove" else ""
        return f"{count} conversation{'' if one else 's'} wait{'s' if one else ''} for an answer{where}, and may not go on after this change. Answer {'it' if one else 'them'} first."

    async def bring(self, request: Request, body: dict) -> dict:
        """A new agent from a folder on this computer, a Git address or a notebook that is sent. Files are copied, so a folder itself stays as it is. With `stays` the code is used where it is."""
        agent_id, name = making.free_id(self.settings.agents_dir, body.get("id")), starters.text_field(body, "name", "Name", one_line=True)
        if body.get("looked") is not None:  # from a Git address, which somebody has looked at
            pages = body.get("pages") if isinstance(body.get("pages"), str) else None
            fill = lambda folder: self.repositories.make(body["looked"], folder, agent_id, name, pages)  # noqa: E731
        elif isinstance(sent := body.get("notebook"), dict):
            fill = lambda folder: bring_notebook(sent.get("name"), sent.get("text"), folder, agent_id, name)  # noqa: E731
        else:
            place = found_folder(starters.text_field(body, "path", "Folder", one_line=True), self.settings)
            if not isinstance(stays := body.get("stays", False), bool):
                raise FileProblem("Send stays as true or false")
            fill = lambda folder: (bring_linked if stays else bring)(place, folder, agent_id, name)  # noqa: E731
        return await self.held_back(agent_id, fill)

    async def held_back(self, agent_id: str, fill: Callable[[Path], None]) -> dict:
        """A new agent of which nothing is installed or run before a person sets it up."""
        waiting.hold(self.settings.state_dir, agent_id)  # first, as the page may see the agent at once
        try:
            return await self.change(making.put_in_place, self.settings.agents_dir, agent_id, fill)
        except BaseException:
            waiting.release(self.settings.state_dir, agent_id)
            raise

    async def look_elsewhere(self, request: Request, body: dict) -> dict:
        """What an agent at an address says about itself."""
        return await kinds.a2a.look(body.get("url"), body.get("secret"))

    async def look_at_repository(self, request: Request, body: dict) -> dict:
        """Gets the code of a Git address and says what it would become. Nothing of it is installed or run."""
        return await self.repositories.look(body.get("address"), body.get("looked"), body.get("folder"))

    async def file_of_repository(self, request: Request) -> JSONResponse:
        try:
            return JSONResponse(await self.change(self.repositories.file, request.path_params["looked"], request.query_params.get("path", "")))
        except FileProblem as problem:
            return JSONResponse({"error": str(problem)}, problem.status)

    # ---------- setting up ----------

    async def set_up_state(self, request: Request, agent: Agent) -> dict:
        return {"job": self.mender.state(agent.id)}

    async def start_set_up(self, request: Request, body: dict) -> dict:
        """Loads the agent, and with `repair` has a coding agent repair a copy of it when it does not load, for at most `money` US dollars.
        With `values` also when it only lacks values, and `use` names the key of another model, when the person wants that. Big packages and models are left out, unless `whole`."""
        agent, money, repair = self.agent_of(request), body.get("money", MONEY), body.get("repair", False)
        if isinstance(money, bool) or not isinstance(money, int | float) or not 0 <= money <= 100:
            raise FileProblem("money is a number of US dollars from 0 to 100")
        if not isinstance(repair, bool):
            raise FileProblem("Send repair as true or false")
        if not isinstance(whole := body.get("whole", False), bool):
            raise FileProblem("Send whole as true or false")
        if not isinstance(values := body.get("values", False), bool):
            raise FileProblem("Send values as true or false")
        if (use := body.get("use")) is not None and (not isinstance(use, str) or makers.maker_of(use) not in makers.MODELS or not agent.value_of(use)):
            raise FileProblem("Send use as the name of a model's key that has a value")
        if agent.id in self.pool.leaving:
            raise FileProblem("The agent is being deleted", 409)
        if repair:
            self.not_reading(agent)
        self.pool.refresh(agent)  # on Windows its packages cannot change while idle processes have them
        return {"job": self.mender.start(agent, money, repair, whole, values, use)}

    async def stop_set_up(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        await self.mender.stop(agent.id)
        return {"job": self.mender.state(agent.id)}

    def not_repairing(self, agent: Agent) -> None:
        """While Set up works in the copy, or a coding agent is in it by itself, nobody else is."""
        if self.mender.repairing(agent.id):
            raise FileProblem(LOCKED, 409)
        self.not_reading(agent)

    def not_reading(self, agent: Agent) -> None:
        if self.suggester.running(agent.id):
            raise FileProblem(WORKING, 409)
        if self.improver.running(agent.id):
            raise FileProblem(IMPROVING, 409)

    # ---------- asking a coding agent ----------

    async def ask_state(self, request: Request, agent: Agent) -> dict:
        return await asyncio.to_thread(self.helper.state, agent)

    async def ask_choose(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        choice, own_setup, asks_me, model = body.get("choice"), body.get("own_setup"), body.get("asks_me"), body.get("model")
        if (not isinstance(choice, str | None) or not isinstance(own_setup, bool | None) or not isinstance(asks_me, bool | None) or not isinstance(model, str | None)
                or choice is None and own_setup is None and asks_me is None and model is None):
            raise FileProblem("Choose a coding agent, a model of it, or own_setup or asks_me as true or false")
        await self.helper.choose(agent, choice, own_setup, asks_me, model)
        return await asyncio.to_thread(self.helper.state, agent)

    async def ask_look(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        self.not_repairing(agent)
        try:
            return await self.helper.look(agent)
        except AgentError as problem:
            raise FileProblem(str(problem), 502) from problem

    async def ask_conversations(self, request: Request, agent: Agent) -> dict:
        return {"conversations": await self.helper.conversations(agent)}

    async def ask_message(self, request: Request):
        """A message to the coding agent, as to any agent. It changes files, although only copies."""
        try:
            self.may_write(request)
            sent = await read_body(request, attachments.body_limit(self.settings.file_bytes))
            agent = self.agent_of(request)
            entry = await self.helper.host(agent)
            if is_message(sent):  # stopping a try from there still works
                self.not_repairing(agent)
        except (FileProblem, Wrong) as problem:
            return JSONResponse({"error": str(problem)}, problem.status)
        return await entry.dispatcher.handle_requests(request)

    async def ask_file(self, request: Request, agent: Agent, run: str, file: str) -> Response | None:
        found = (await self.helper.host(agent)).ledger.file(run, file)
        return attachments.download(found[0]["name"], found[0]["type"], found[1]) if found and found[1].is_file() else None

    async def ask_context(self, request: Request, agent: Agent) -> dict:
        row = (await self.helper.host(agent)).ledger.context(request.path_params["context_id"])
        return {"known": row is not None, "waiting": bool(row and row["waiting_task"])}

    async def ask_conversation(self, request: Request, agent: Agent) -> dict:
        ledger, context_id = (await self.helper.host(agent)).ledger, request.path_params["context_id"]
        known = ledger.context(context_id)
        return {"runs": ledger.runs_in(context_id), "waiting": bool(known and known["waiting_task"])}

    async def ask_changes(self, request: Request, agent: Agent) -> dict:
        return await self.change(self.helper.changes, agent)

    async def ask_check(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        found = await self.warned(agent, await self.helper.check(agent))
        return {key: found.get(key) for key in ("ok", "problem", "where", "warnings")}

    async def ask_save(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        self.not_repairing(agent)
        return await self.rewrite(agent, "Changed by a coding agent", self.helper.save, agent, body.get("shown"), self.trash(agent.id))

    async def ask_mark(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        self.not_repairing(agent)
        await self.change(self.helper.mark, agent)
        return {}

    async def ask_back(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        self.not_repairing(agent)
        await self.change(self.helper.back, agent)
        return {}

    async def ask_discard(self, request: Request, body: dict) -> dict:
        agent = self.agent_of(request)
        self.not_repairing(agent)
        await self.helper.discard(agent)
        return {}

    async def create(self, request: Request, body: dict) -> dict:
        agent_id = making.free_id(self.settings.agents_dir, body.get("id"))
        return await self.change(making.create, self.settings.agents_dir, agent_id, str(body.get("kind")), body)

    async def duplicate(self, request: Request, body: dict) -> dict:
        agent, agent_id = self.agent_of(request), making.free_id(self.settings.agents_dir, body.get("id"))
        name = starters.text_field(body, "name", "Name", one_line=True)
        text = starters.with_setting(await self.text(agent, "agent.yaml"), "name", name)

        def fill(folder: Path) -> None:
            linked.whole(agent.directory, folder, not_copied)
            (folder / "agent.yaml").unlink()
            (folder / "agent.yaml").write_bytes(files.encode(text))

        if waiting.held(self.settings.state_dir, agent.id):
            return await self.held_back(agent_id, fill)
        return await self.change(making.put_in_place, self.settings.agents_dir, agent_id, fill)

    async def copy_in(self, request: Request, body: dict) -> dict:
        """The code of a linked agent becomes files of its own. The folder of the person stays as it is."""
        agent = self.agent_of(request)
        if not agent.linked:
            raise FileProblem("Its files are here already", 409)
        entry = self.hosted.get(agent.id)
        if entry is not None and entry.executor.runs or self.web.about(agent.id)["state"] in ("starting", "running"):
            raise FileProblem("The agent is working. Stop its runs and its web app first", 409)
        await self.helper.discard(agent)
        await self.pool.end(agent.id)
        await self.servers.leave(agent.code)
        await self.rewrite(agent, ON_PAGE, linked.copy_in, agent.directory, not_copied, self.settings.state_dir)
        return {}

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
            await self.mender.stop(agent.id)
            self.mender.forget(agent.id)
            await self.change(self.clis.remove, agent.id)
            for one in (self.suggester, self.improver):
                await one.stop(agent.id)
                one.forget(agent.id)
            await self.inspector.close(agent.id)
            if entry is not None:
                await entry.executor.close_questions("The agent was deleted")
            await self.trials.stop(agent.id)
            await self.web.stop(agent.id)
            await self.loader.stop(agent.id)
            await self.services.stop(agent)
            self.trials.forget(agent.id)
            self.front.doors.shut(agent.id)
            self.front.choices.forget(agent.id)
            self.front.shares.forget_all(agent.id)
            await self.helper.discard(agent)
            await self.pool.settled(agent.id)
            await self.servers.leave(agent.code)
            trash = self.trash(agent.id)
            await self.change(self.to_trash, agent, trash)
            if (entry := self.hosted.pop(agent.id, None)) is not None:
                await entry.close()
            await self.change(self.state_to_trash, agent, trash)
            limits.book.forget(agent.id)
            await self.change(forget_packages, agent)
            await self.change(keys.keys.forget, agent.id)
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
            for path in [*self.settings.state_dir.iterdir(), *self.settings.state_dir.glob("before-update/*")]:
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
            Route(f"{one}/offered", self.writes(self.offered), methods=["POST"]),
            Route(f"{one}/program", self.writes(self.make_program), methods=["POST"]),
            Route(f"{one}/program", self.reads(self.clis_of), methods=["GET"]),
            Route(f"{one}/program", self.writes(self.end_updates), methods=["DELETE"]),
            Route("/programs/latest", self.give_latest, methods=["GET"]),
            Route("/programs/runs", self.take_cli_run, methods=["POST"]),
            Route("/programs/{secret}/{name}", self.give_program, methods=["GET"]),
            Route(f"{one}/harness", self.reads(self.harness), methods=["GET"]),
            Route(f"{one}/harness", self.writes(self.switch_parts), methods=["PUT"]),
            Route(f"{one}/harness", self.writes(self.add_to_harness), methods=["POST"]),
            Route(f"{one}/harness", self.writes(self.take_from_harness), methods=["DELETE"]),
            Route(f"{one}/harness/cli", self.writes(self.scaffold_cli), methods=["POST"]),
            Route(f"{one}/harness/work", self.reads(self.harness_work), methods=["GET"]),
            Route(f"{one}/harness/work/{{path:path}}", self.reads(self.harness_work_file), methods=["GET"]),
            Route(f"{one}/parts", self.reads(self.list_parts), methods=["GET"]),
            Route(f"{one}/parts", self.writes(self.choose_part), methods=["PUT"]),
            Route(f"{one}/needs", self.reads(self.list_needs), methods=["GET"]),
            Route(f"{one}/needs", self.writes(self.start_needs), methods=["POST"]),
            Route(f"{one}/needs", self.writes(self.stop_needs), methods=["DELETE"]),
            Route(f"{one}/needs/erase", self.writes(self.erase_needs), methods=["POST"]),
            Route(f"{one}/data", self.reads(self.list_data), methods=["GET"]),
            Route(f"{one}/data", self.writes(self.load_data), methods=["POST"]),
            Route(f"{one}/data", self.writes(self.stop_data), methods=["DELETE"]),
            Route(f"{one}/needs/sign-in", self.writes(self.sign_in_need), methods=["POST"]),
            Route(f"{one}/data/files", self.writes(self.add_data, most=2 * data.LARGEST), methods=["POST"]),
            Route(f"{one}/data/files", self.writes(self.remove_data), methods=["DELETE"]),
            Route(f"{one}/data/memory", self.writes(self.save_memory), methods=["PUT"]),
            Route(f"{one}/data/memory", self.writes(self.remove_memory), methods=["DELETE"]),
            Route("/skills", self.list_skills, methods=["GET"]),
            Route(f"{one}/skills", self.reads(self.skills_for), methods=["GET"]),
            Route("/apps", self.list_apps, methods=["GET"]),
            Route("/apps", self.writes(self.add_app), methods=["POST"]),
            Route("/apps/{app}", self.writes(self.remove_app), methods=["DELETE"]),
            Route("/swaps", self.list_swaps, methods=["GET"]),
            Route("/swaps", self.writes(self.set_usual), methods=["PUT"]),
            Route("/swaps/providers", self.writes(self.set_provider), methods=["PUT"]),
            Route("/swaps/providers", self.writes(self.remove_provider), methods=["DELETE"]),
            Route("/swaps/{provider}/models", self.models_of, methods=["GET"]),
            Route("/prices", self.list_prices, methods=["GET"]),
            Route("/prices", self.writes(self.set_price), methods=["PUT"]),
            Route("/prices", self.writes(self.remove_price), methods=["DELETE"]),
            Route("/keys", self.list_keys, methods=["GET"]),
            Route("/keys/{name}", self.writes(self.set_key), methods=["PUT"]),
            Route("/keys/{name}", self.writes(self.remove_key), methods=["DELETE"]),
            Route("/keys/{name}/try", self.writes(self.try_key), methods=["POST"]),
            Route(f"{one}/variables", self.reads(self.list_variables), methods=["GET"]),
            Route(f"{one}/variables/{{name}}", self.writes(self.set_variable), methods=["PUT"]),
            Route(f"{one}/variables/{{name}}", self.writes(self.remove_variable), methods=["DELETE"]),
            Route(f"{one}/server", self.reads(self.server_state), methods=["GET"]),
            Route(f"{one}/server", self.writes(self.start_server), methods=["POST"]),
            Route(f"{one}/server", self.writes(self.stop_server), methods=["DELETE"]),
            Route(f"{one}/server/pages", self.reads(self.pages_elsewhere), methods=["GET"]),
            Route(f"{one}/server/pages", self.writes(self.bring_pages), methods=["POST"]),
            Route(f"{one}/server/said", self.reads(self.pages_said), methods=["GET"]),
            Route(f"{one}/server/has", self.reads(self.server_has), methods=["GET"]),
            Route(f"{one}/share", self.reads(self.share_state), methods=["GET"]),
            Route(f"{one}/share", self.writes(self.start_share), methods=["PUT"]),
            Route(f"{one}/share", self.writes(self.stop_share), methods=["DELETE"]),
            Route("/share-address", self.writes(self.set_share_address), methods=["PUT"]),
            Route(f"{one}/server/share", self.writes(self.share_server), methods=["PUT"]),
            Route(f"{one}/server/open", self.reads(self.open_server), methods=["POST"]),
            Route("/recent", self.recent),
            Route("/folders", self.list_folders, methods=["GET"]),
            Route("/programs", self.list_programs, methods=["GET"]),
            Route("/programs/{program}/install", self.writes(self.install_program), methods=["POST"]),
            Route("/programs/{program}/sign-in", self.writes(self.sign_in), methods=["POST"]),
            Route("/programs/{program}/sign-in/cancel", self.writes(self.cancel_sign_in), methods=["POST"]),
            Route("/elsewhere/look", self.writes(self.look_elsewhere), methods=["POST"]),
            Route(f"{one}/copy-in", self.writes(self.copy_in), methods=["POST"]),
            Route("/bring", self.writes(self.bring, most=3 * notebooks.LARGEST), methods=["POST"]),
            Route("/bring/look", self.writes(self.look_at_repository), methods=["POST"]),
            Route("/bring/{looked}/file", self.file_of_repository, methods=["GET"]),
            Route(f"{one}/set-up", self.reads(self.set_up_state), methods=["GET"]),
            Route(f"{one}/set-up", self.writes(self.start_set_up), methods=["POST"]),
            Route(f"{one}/set-up", self.writes(self.stop_set_up), methods=["DELETE"]),
            Route(f"{one}/ask", self.reads(self.ask_state), methods=["GET"]),
            Route(f"{one}/ask", self.writes(self.ask_choose), methods=["POST"]),
            Route(f"{one}/ask", self.writes(self.ask_discard), methods=["DELETE"]),
            Route(f"{one}/ask/look", self.writes(self.ask_look), methods=["POST"]),
            Route(f"{one}/ask/conversations", self.reads(self.ask_conversations)),
            Route(f"{one}/ask/a2a", self.ask_message, methods=["POST"]),
            Route(f"{one}/ask/contexts/{{context_id:path}}", self.reads(self.ask_context)),
            Route(f"{one}/ask/conversations/{{context_id:path}}", self.reads(self.ask_conversation)),
            Route(f"{one}/ask/attachments/{{run}}/{{file}}", self.downloads(self.ask_file)),
            Route(f"{one}/trial/attachments/{{run}}/{{file}}", self.downloads(self.trial_file)),
            Route(f"{one}/ask/changes", self.reads(self.ask_changes)),
            Route(f"{one}/ask/check", self.writes(self.ask_check), methods=["POST"]),
            Route(f"{one}/ask/mark", self.writes(self.ask_mark), methods=["POST"]),
            Route(f"{one}/ask/back", self.writes(self.ask_back), methods=["POST"]),
            Route(f"{one}/ask/save", self.writes(self.ask_save), methods=["POST"]),
            Route(one, self.writes(self.delete), methods=["DELETE"]),
            Route(f"{one}/duplicate", self.writes(self.duplicate), methods=["POST"]),
            Route(f"{one}/settings", self.writes(self.save_settings), methods=["PUT"]),
            Route(f"{one}/mcp", self.reads(self.tool_servers), methods=["GET"]),
            Route(f"{one}/mcp", self.writes(self.save_servers), methods=["PUT"]),
            Route(f"{one}/mates", self.reads(self.mates), methods=["GET"]),
            Route(f"{one}/mates", self.writes(self.save_mates), methods=["PUT"]),
            Route(f"{one}/mcp/try", self.writes(self.try_server), methods=["POST"]),
            Route(f"{one}/inside", self.reads(self.look)),
            Route(f"{one}/publish", self.reads(self.publish), methods=["GET"]),
            Route(f"{one}/edits", self.reads(self.edits), methods=["GET"]),
            Route(f"{one}/edits", self.writes(self.edit), methods=["POST"]),
            Route(f"{one}/repair", self.writes(self.repair), methods=["POST"]),
            Route(f"{one}/trial", self.reads(self.trial), methods=["GET"]),
            Route(f"{one}/trial", self.writes(self.start_trial), methods=["POST"]),
            Route(f"{one}/trial", self.writes(self.stop_trial), methods=["DELETE"]),
            Route(f"{one}/tests", self.reads(self.tests), methods=["GET"]),
            Route(f"{one}/tests", self.writes(self.keep_test), methods=["POST"]),
            Route(f"{one}/improve", self.reads(self.improvement), methods=["GET"]),
            Route(f"{one}/improve", self.writes(self.improve), methods=["POST"]),
            Route(f"{one}/improve", self.writes(self.stop_improving), methods=["DELETE"]),
            Route(f"{one}/tests/suggested", self.reads(self.suggested_tests), methods=["GET"]),
            Route(f"{one}/tests/suggested", self.writes(self.suggest_tests), methods=["POST"]),
            Route(f"{one}/tests/suggested", self.writes(self.stop_suggesting), methods=["DELETE"]),
            Route(f"{one}/tests/practice", self.reads(self.practice_of), methods=["GET"]),
            Route(f"{one}/tests/practice", self.writes(self.save_practice), methods=["PUT"]),
            Route(f"{one}/tests", self.writes(self.save_tests, files=True), methods=["PUT"]),
            Route(f"{one}/versions", self.reads(self.list_versions)),
            Route(f"{one}/newer", self.writes(self.newer_code), methods=["POST"]),
            Route(f"{one}/newer/take", self.writes(self.take_newer), methods=["POST"]),
            Route(f"{one}/versions/{{number:int}}", self.reads(self.version)),
            Route(f"{one}/versions/{{number:int}}/back", self.writes(self.go_back), methods=["POST"]),
            Route(f"{one}/recorded", self.reads(self.size_of_recorded), methods=["GET"]),
            Route(f"{one}/recorded", self.writes(self.forget_recorded), methods=["DELETE"]),
            Route(f"{one}/runs", self.reads(self.history)),
            Route(f"{one}/runs/totals", self.reads(self.totals)),
            Route(f"{one}/runs/{{run_id}}", self.reads(self.run)),
            Route(f"{one}/runs/{{run_id}}/trace", self.reads(self.trace)),
            Route(f"{one}/runs/{{run_id}}/state", self.reads(self.trace_state)),
            Route(f"{one}/runs/{{run_id}}/trace/{{item:path}}", self.reads(self.trace_item)),
            Route(f"{one}/conversations/{{context_id:path}}", self.reads(self.conversation)),
            Route(f"{one}/files", self.reads(self.list_files)),
            Route(f"{one}/pictures/{{path:path}}", self.picture, methods=["GET"]),
            Route(f"{one}/files/{{path:path}}", self.reads(self.read_file), methods=["GET"]),
            Route(f"{one}/files/{{path:path}}", self.writes(self.save_file), methods=["PUT"]),
            Route(f"{one}/files/{{path:path}}", self.writes(self.remove_file), methods=["DELETE"]),
        ]
