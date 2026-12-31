"""The HTTP service."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import os
import time
import uuid
from collections import deque
from collections.abc import Callable
from pathlib import Path

from a2a.server.context import ServerCallContext
from a2a.server.routes.agent_card_routes import agent_card_to_dict
from a2a.server.routes.common import DefaultServerCallContextBuilder
from a2a.server.routes.jsonrpc_dispatcher import JsonRpcDispatcher
from a2a.server.tasks import DatabaseTaskStore
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    CancelTaskRequest,
    GetTaskRequest,
    HTTPAuthSecurityScheme,
    Message,
    Part,
    Role,
    SecurityRequirement,
    SecurityScheme,
    SendMessageRequest,
    SubscribeToTaskRequest,
    TaskState,
)
from google.protobuf.json_format import ParseDict, ParseError
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import create_async_engine
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from dock import attachments, forms, keys, limits, needs, old, versions
from dock.addon import Addon
from dock.agents import Agent, list_agents, load_agent, status_of
from dock.apps import PREFIX, Apps, may
from dock.config import Settings
from dock.connect import Connection
from dock.connections import through
from dock.sandbox import service as sandboxes
from dock.executor import DockExecutor, DockHandler
from dock.helper import Helper
from dock.kinds import KINDS, for_page
from dock.ledger import CUT_OFF, Ledger, forget_old
from dock.prices import prices
from dock.process import AgentError, Pool, offered
from dock.servers import Servers
from dock.serving import set_up
from dock.past import SOURCE, came_from
from dock.studio import Studio
from dock.team import Team
from dock.tells import Tells
from dock.traces import Traces
from dock.ways import Ways, Wrong, read_body

log = logging.getLogger("dock")

MIN_TOKEN = 32
MAX_ERRORS = 50
PAGE = Path(__file__).parent / "page"  # built from web/
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".woff2": "font/woff2", ".png": "image/png"}
# The page itself holds no data; everything it shows needs the token.
PAGE_PATHS = {"/": PAGE / "index.html"} | {f"/page/{f.name}": f for f in PAGE.iterdir() if f.suffix in TYPES}


def page_time() -> int:
    """Changes with the page. The page is read from disk, so after an update it is newer than a service that still runs."""
    try:
        return (PAGE / "page.js").stat().st_mtime_ns
    except OSError:  # it is being built
        return 0


NOWHERE = "'none'"
OPEN_PATHS = {"/healthz", *PAGE_PATHS}

# A resumed task has to lead its stream again; the SDK calls that an error.
logging.getLogger("a2a.server.agent_execution.active_task").addFilter(
    lambda record: "already exists. Ignoring task replacement" not in str(record.msg)
)


def check_token(token: str | None) -> str:
    if not token or len(token) < MIN_TOKEN:
        raise SystemExit(f"DOCK_TOKEN must be set and at least {MIN_TOKEN} characters long")
    return token


class TokenAuth:
    """Every request except GET of an open path needs the bearer token, or for talking to an agent the token of an app."""

    def __init__(self, app, token: str, apps: Apps) -> None:
        self.app, self.expected, self.apps = app, f"Bearer {token}".encode(), apps

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan" or (scope.get("method") == "GET" and scope.get("path") in OPEN_PATHS) or (scope.get("method") in ("GET", "HEAD") and scope.get("path", "").startswith("/programs/")) or (scope.get("method") == "POST" and scope.get("path") == "/programs/runs"):  # those have a secret in their address or a cli_ key
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return await send({"type": "websocket.close"})
        given = dict(scope.get("headers", [])).get(b"authorization", b"")
        if given.startswith(f"Bearer {PREFIX}".encode()) and (known := self.apps.who(given.decode("latin-1").removeprefix("Bearer "))):
            if not may(known, scope["path"]):
                return await JSONResponse({"error": "The token of an app cannot do this"}, 403)(scope, receive, send)
            return await self.app({**scope, "app_id": known["id"], "app_name": known["name"], "app_agents": known["agents"]}, receive, send)
        if not hmac.compare_digest(given, self.expected):
            response = JSONResponse({"error": "unauthorized"}, 401, {"WWW-Authenticate": "Bearer"})
            return await response(scope, receive, send)
        return await self.app(scope, receive, send)


class Contexts(DefaultServerCallContextBuilder):
    """Adds who asks, and the address under which the client reaches the service, for the addresses of files."""

    def build(self, request: Request) -> ServerCallContext:
        context = super().build(request)
        context.state[attachments.BASE] = str(request.base_url).rstrip("/")
        context.state[SOURCE] = came_from(request, "a2a")
        return context


def card_for(agent: Agent, url: str) -> AgentCard:
    description, files = agent.description or agent.name, attachments.offer(agent) if agent.framework in KINDS else {"any": False, "text": False, "types": []}
    types = ["*/*"] if files["any"] else [*(["text/*"] if files["text"] else []), *files["types"]]
    return AgentCard(
        name=agent.name,
        description=description,
        version="1",
        supported_interfaces=[AgentInterface(url=url, protocol_binding="JSONRPC", protocol_version="1.0")],
        capabilities=AgentCapabilities(streaming=True, push_notifications=False),
        security_schemes={"bearer": SecurityScheme(http_auth_security_scheme=HTTPAuthSecurityScheme(scheme="Bearer"))},
        security_requirements=[SecurityRequirement(schemes={"bearer": {}})],
        default_input_modes=list(dict.fromkeys(["application/json" if agent.takes else "text/plain", *types])),
        default_output_modes=["application/json" if agent.returns else "text/plain"],
        skills=[AgentSkill(id=agent.id, name=agent.name, description=description, tags=["agent"])],
    )


# What an app may ask over A2A, and how that is read.
ASKED = {"SendMessage": SendMessageRequest, "SendStreamingMessage": SendMessageRequest, "GetTask": GetTaskRequest, "CancelTask": CancelTaskRequest,
         "SubscribeToTask": SubscribeToTaskRequest}


async def not_its_own(request: Request, ledger: Ledger, app: str) -> Response | None:
    """Refuses an app that asks for the conversation of somebody else over A2A. Reading the body here keeps it for the handler."""
    try:
        asked = await request.json()
        if (kind := ASKED.get(asked["method"])) is None:
            return JSONResponse({"error": "The token of an app cannot do this"}, 403)
        params = ParseDict(asked["params"], kind())  # as the handler reads it: a field may be spelled in two ways, so never look at the JSON itself
        sends = kind is SendMessageRequest
        task, conversation = (params.message.task_id, params.message.context_id) if sends else (params.id, "")
        if task or not sends:
            of_task = ledger.context_of(task)
            if of_task is None or not ledger.belongs(of_task, app):
                return JSONResponse({"error": "There is no such task"}, 404)
        if sends and any(name in params.message.metadata for name in ("again", "pause", "only")):  # they name a run and its steps, and an app sees none
            return JSONResponse({"error": "The token of an app cannot do this"}, 403)
        if sends and not task and not conversation:
            return JSONResponse({"error": "Send a contextId, which names the conversation"}, 422)
        if conversation and not ledger.belongs(conversation, app, begin=True):
            return JSONResponse({"error": "This conversation belongs to somebody else. Use another id"}, 403)
    except (ValueError, KeyError, TypeError, AttributeError, ParseError):
        return JSONResponse({"error": "This is no message of A2A"}, 400)
    return None


def chat_file(path: str, status: int = 200) -> Response | None:
    """The page of a shared chat and what it is made of, for the port of the web apps. Never the page of agent-dock itself."""
    if path not in PAGE_PATHS or path == "/" or (path.endswith(".html") and path != "/page/chat.html"):
        return None
    answer = page_file(PAGE_PATHS[path])
    answer.status_code = status
    return answer


def page_file(path: Path, apps: str | None = None) -> Response:
    """Only the page's own files may run in it. `apps`: where the web apps of agents are, which it may show in a frame."""
    return Response(path.read_bytes(), media_type=TYPES[path.suffix], headers={
        "Cache-Control": "no-store",
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": (
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; font-src 'self'; img-src 'self' data: blob:; "
            f"frame-src {apps or NOWHERE}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        ),
    })


async def forget_forever(settings: Settings, places: list[tuple[Path, dict]]) -> None:
    """Deletes what went in and out of steps when it is old, also of agents that nobody uses any more.
    And what dock.old does. `places`: the state folders, each with its agents that are in use."""
    while True:
        if settings.record_days:
            await asyncio.to_thread(forget_old, settings.state_dir, time.time() - settings.record_days * 86400)
        if settings.keep_days > 0:
            for state_dir, hosted in places:
                await old.forget_unused(state_dir, hosted, time.time() - settings.keep_days * 86400)
        if settings.trash_days > 0:
            await asyncio.to_thread(old.empty_old, settings.state_dir, time.time() - settings.trash_days * 86400)
        await asyncio.sleep(6 * 3600)


class Hosted:
    """The A2A handler of one agent, with its stores."""

    def __init__(self, settings: Settings, pool: Pool, agent: Agent, on_error: Callable[[str, dict], None], load: Callable = load_agent, traces: Traces | None = None) -> None:
        state = settings.state_dir
        self.ledger = Ledger(state / f"{agent.id}.dock.sqlite3", traces.of(agent.id, lambda: (load(settings.agents_dir, agent.id) or agent).name) if traces else None)
        self.engine = create_async_engine(URL.create("sqlite+aiosqlite", database=str(state / f"{agent.id}.tasks.sqlite3")), connect_args={"timeout": 30})  # a slow computer with several runs needs more than 5 s
        self.store = DatabaseTaskStore(self.engine)
        note = (lambda agent: versions.note(state, agent)) if load is load_agent else (lambda agent: None)  # a copy has no versions of its own
        self.executor = DockExecutor(agent.id, settings, pool, self.ledger, on_error, self.fail_task, load, note)
        self.handler = DockHandler(self.executor, self.store, card_for(agent, f"/agents/{agent.id}/a2a"))
        self.dispatcher = JsonRpcDispatcher(request_handler=self.handler, context_builder=Contexts())
        self.waits = agent.framework in KINDS and agent.kind.waits

    async def prepare(self) -> None:
        """Creates the task table, and marks runs an earlier service process never finished as failed."""
        await self.store.initialize()  # here, or two first messages at once both try it
        for task_id in self.ledger.fail_unfinished():
            await self.fail_task(task_id, CUT_OFF)
        for task_id in self.ledger.questions(held=not self.waits):  # the process that asked is gone
            text = "agent-dock stopped before anybody answered"
            self.ledger.close_question(task_id, "failed", text)
            await self.fail_task(task_id, text)

    async def fail_task(self, task_id: str, text: str = "") -> None:
        context = ServerCallContext()
        task = await self.store.get(task_id, context)
        if task is not None:
            task.status.Clear()
            task.status.state = TaskState.TASK_STATE_FAILED
            if text:
                task.status.message.CopyFrom(Message(message_id=str(uuid.uuid4()), role=Role.ROLE_AGENT, parts=[Part(text=text)],
                                                     task_id=task_id, context_id=task.context_id))
            await self.store.save(task, context)

    async def close(self) -> None:
        for question in self.executor.questions.values():
            question.timer.cancel()
        await self.handler.aclose()
        await self.engine.dispose()
        self.ledger.close()


async def set_up_all(settings: Settings) -> None:
    """In a container the tables of a new database are not there yet, and nobody is there to press Start."""
    for agent in list_agents(settings.agents_dir):
        if agent.setup and not agent.problem:
            try:
                await set_up(agent, settings.state_dir, lambda line, name=agent.id: log.info("%s: %s", name, line))
            except (AgentError, OSError) as problem:
                log.error("Agent %s could not be set up: %s", agent.id, problem)


def create_app(settings: Settings, token: str):
    check_token(token)
    settings.prepare_state()
    claimed = settings.claim_state()
    keys.keys.open(settings.state_dir, token)
    needs.book.open(settings.state_dir)
    limits.book.open(settings.state_dir)
    prices.open(settings.state_dir)
    from dock import swaps

    swaps.load_providers(settings.state_dir)
    through.translator.home = settings.state_dir / "litellm"
    servers = Servers(settings.idle_seconds, lambda agent_id: load_agent(settings.agents_dir, agent_id))
    pool = Pool(settings.state_dir, settings.idle_seconds, settings.crew_processes, servers)
    hosted: dict[str, Hosted] = {}
    traces = Traces.from_env()
    creating = asyncio.Lock()
    recent_errors: deque[dict] = deque(maxlen=MAX_ERRORS)

    def on_error(agent_id: str, error: dict) -> None:
        recent_errors.appendleft({"time": time.time(), "agent": agent_id, **error})

    def agent_of(request: Request) -> Agent | None:
        return load_agent(settings.agents_dir, request.path_params["agent_id"])

    async def host(agent: Agent) -> Hosted:
        async with creating:
            if agent.id not in hosted:
                entry = Hosted(settings, pool, agent, on_error, traces=traces)
                await entry.prepare()
                hosted[agent.id] = entry
            return hosted[agent.id]

    def not_found():
        return JSONResponse({"error": "no such agent"}, 404)

    helper = Helper(settings, Hosted, on_error, servers)
    started_with = page_time()
    connection = Connection(settings)
    tells = Tells(settings.state_dir, settings.agents_dir, settings.tell_hosts, host)
    ways = Ways(agent_of, host, tells, settings.file_bytes)
    studio = Studio(settings, pool, hosted, host, helper, servers, ways)
    addon = Addon(settings, host, ways)
    servers.team = Team(servers.load, host, ways)

    async def page(request):
        return page_file(PAGE_PATHS[request.url.path], studio.front.base(request))

    async def runs(request):
        rows = [
            {"agent": agent_id, "task": run.task_id, "context": run.context_id, "state": run.state,
             "step": run.step, "caller": run.caller, "started": run.started, "message": run.message[:200],
             "steps": [{k: v for k, v in step.items() if k != "work"} for step in run.steps.values()]}
            for agent_id, entry in hosted.items() for run in entry.executor.runs.values()
        ]
        # Questions that hold a process: until one is answered or stopped, other messages to that agent may wait.
        questions = [
            {"agent": agent_id, "task": q.task_id, "context": context_id, "question": q.text[:200], "message": q.message[:200], "started": q.started}
            for agent_id, entry in hosted.items() for context_id, q in entry.executor.questions.items()
        ]
        return JSONResponse({"runs": sorted(rows, key=lambda row: row["started"]), "questions": questions, "asks": helper.working()})

    async def errors(request):
        return JSONResponse({"errors": list(recent_errors)})

    async def healthz(request):
        return JSONResponse({"ok": True})

    async def agents(request):
        rows = []
        for agent in list_agents(settings.agents_dir):
            state, problem = status_of(settings.state_dir, agent)
            rows.append({
                "id": agent.id, "name": agent.name, "description": agent.description,
                "framework": agent.framework, "icon": agent.icon, "linked": str(agent.code) if agent.linked else None, "state": state, "problem": problem,
                "warning": agent.warning if agent.framework in KINDS and not agent.problem else None,
                "model": agent.model, "models": agent.models, "offers": offered(settings.state_dir, agent), "version": agent.fingerprint(), "takes": forms.names(agent.takes), "returns": forms.names(agent.returns), "fields": forms.fields(agent.takes),
                "files": attachments.offer(agent) if agent.framework in KINDS else None,
                "app": studio.web.about(agent.id)["state"] == "running" and ("pages" if studio.web.about(agent.id)["pages"] else "api") or None,
                "account": KINDS[agent.framework].own_account(agent) if agent.framework in KINDS else None,
            })
        return JSONResponse({"agents": rows, "edit": settings.edit, "agents_dir": str(settings.agents_dir.resolve()), "updated": page_time() != started_with, "file_bytes": settings.file_bytes, **for_page()})

    async def card(request):
        agent = agent_of(request)
        if agent is None:
            return not_found()
        url = f"{str(request.base_url).rstrip('/')}/agents/{agent.id}/a2a"
        return JSONResponse(agent_card_to_dict(card_for(agent, url)))

    async def rpc(request):
        agent = agent_of(request)
        if agent is None:
            return not_found()
        try:
            await read_body(request, attachments.body_limit(settings.file_bytes))
        except Wrong as problem:
            return JSONResponse({"error": str(problem)}, problem.status)
        entry = await host(agent)
        if app_id := request.scope.get("app_id"):
            if problem := await not_its_own(request, entry.ledger, app_id):
                return problem
        return await entry.dispatcher.handle_requests(request)

    async def context_info(request):
        agent = agent_of(request)
        if agent is None:
            return not_found()
        row = (await host(agent)).ledger.context(request.path_params["context_id"])
        return JSONResponse({"known": row is not None, "waiting": bool(row and row["waiting_task"])})

    @contextlib.asynccontextmanager
    async def lifespan(app):
        if os.environ.get("DOCK_SETUP") == "1":
            await set_up_all(settings)
        reapers = [asyncio.create_task(one.reap_forever()) for one in (pool, helper.pool, servers)]
        if settings.record_days or settings.keep_days > 0 or settings.trash_days > 0:
            places = [(settings.state_dir, hosted), (helper.settings.state_dir, helper.hosted)]
            reapers.append(asyncio.create_task(forget_forever(settings, places)))
        if traces:
            reapers.append(asyncio.create_task(traces.send_forever()))
        reapers.append(asyncio.create_task(tells.forever()))
        reapers.append(asyncio.create_task(studio.start_chosen()))
        reapers.append(asyncio.create_task(studio.services.rest_forever(settings.idle_seconds, studio.in_use)))
        try:
            async with connection.run(app):
                yield
        finally:
            for reaper in reapers:
                reaper.cancel()
            await studio.mender.close()  # first, as it stops its own messages
            await studio.suggester.close()
            await studio.improver.close()
            await ways.close()
            tells.close()
            await helper.close()
            for entry in hosted.values():
                await entry.close()
            await studio.sign_ins.close()
            await studio.front.close()
            await studio.loader.close()
            await studio.web.close()
            await studio.services.close()
            await studio.trials.close()
            await studio.inspector.close()
            await pool.close()
            await servers.close()
            await through.close()
            await sandboxes.close()
            limits.book.close()
            claimed.close()

    app = Starlette(
        routes=[
            *(Route(path, page) for path in PAGE_PATHS),
            Route("/healthz", healthz),
            Route("/runs", runs),
            Route("/errors", errors),
            Route("/agents", agents, methods=["GET"]),
            Route("/agents/{agent_id}/.well-known/agent-card.json", card),
            Route("/agents/{agent_id}/a2a", rpc, methods=["POST"]),
            Route("/agents/{agent_id}/contexts/{context_id:path}", context_info),
            *ways.routes(),
            *addon.routes(),
            *studio.routes(),
            Route("/mcp", connection),
        ],
        lifespan=lifespan,
    )
    studio.front.inner, studio.front.page_file = app, chat_file
    return TokenAuth(app, token, Apps(settings.state_dir))
