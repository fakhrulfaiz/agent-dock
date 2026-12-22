"""The HTTP service."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging

from a2a.server.context import ServerCallContext
from a2a.server.routes.agent_card_routes import agent_card_to_dict
from a2a.server.routes.jsonrpc_dispatcher import JsonRpcDispatcher
from a2a.server.tasks import DatabaseTaskStore
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    HTTPAuthSecurityScheme,
    SecurityRequirement,
    SecurityScheme,
    TaskState,
)
from sqlalchemy.ext.asyncio import create_async_engine
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from dock.agents import Agent, list_agents, load_agent, status_of
from dock.config import Settings
from dock.executor import DockExecutor, DockHandler
from dock.ledger import Ledger
from dock.process import Pool

log = logging.getLogger("dock")

MIN_TOKEN = 32

# A resumed task has to lead its stream again; the SDK calls that an error.
logging.getLogger("a2a.server.agent_execution.active_task").addFilter(
    lambda record: "already exists. Ignoring task replacement" not in str(record.msg)
)


def check_token(token: str | None) -> str:
    if not token or len(token) < MIN_TOKEN:
        raise SystemExit(f"DOCK_TOKEN must be set and at least {MIN_TOKEN} characters long")
    return token


class TokenAuth:
    """Every request except GET /healthz needs the bearer token."""

    def __init__(self, app, token: str) -> None:
        self.app, self.expected = app, f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan" or (scope.get("method") == "GET" and scope.get("path") == "/healthz"):
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return await send({"type": "websocket.close"})
        given = dict(scope.get("headers", [])).get(b"authorization", b"")
        if not hmac.compare_digest(given, self.expected):
            response = JSONResponse({"error": "unauthorized"}, 401, {"WWW-Authenticate": "Bearer"})
            return await response(scope, receive, send)
        return await self.app(scope, receive, send)


def card_for(agent: Agent, url: str) -> AgentCard:
    description = agent.description or agent.name
    return AgentCard(
        name=agent.name,
        description=description,
        version="1",
        supported_interfaces=[AgentInterface(url=url, protocol_binding="JSONRPC", protocol_version="1.0")],
        capabilities=AgentCapabilities(streaming=True, push_notifications=False),
        security_schemes={"bearer": SecurityScheme(http_auth_security_scheme=HTTPAuthSecurityScheme(scheme="Bearer"))},
        security_requirements=[SecurityRequirement(schemes={"bearer": {}})],
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[AgentSkill(id=agent.id, name=agent.name, description=description, tags=["agent"])],
    )


class Hosted:
    """The A2A handler of one agent, with its stores."""

    def __init__(self, settings: Settings, pool: Pool, agent: Agent) -> None:
        state = settings.state_dir
        self.ledger = Ledger(state / f"{agent.id}.dock.sqlite3")
        self.engine = create_async_engine(f"sqlite+aiosqlite:///{state / f'{agent.id}.tasks.sqlite3'}")
        self.store = DatabaseTaskStore(self.engine)
        executor = DockExecutor(agent.id, settings, pool, self.ledger)
        self.handler = DockHandler(executor, self.store, card_for(agent, f"/agents/{agent.id}/a2a"))
        self.dispatcher = JsonRpcDispatcher(request_handler=self.handler)

    async def prepare(self) -> None:
        """Creates the task table, and marks runs an earlier service process never finished as failed."""
        await self.store.initialize()  # here, or two first messages at once both try it
        context = ServerCallContext()
        for task_id in self.ledger.fail_unfinished():
            task = await self.store.get(task_id, context)
            if task is not None:
                task.status.Clear()
                task.status.state = TaskState.TASK_STATE_FAILED
                await self.store.save(task, context)

    async def close(self) -> None:
        await self.handler.aclose()
        await self.engine.dispose()
        self.ledger.close()


def create_app(settings: Settings, token: str):
    check_token(token)
    settings.prepare_state()
    pool = Pool(settings.state_dir, settings.idle_seconds)
    hosted: dict[str, Hosted] = {}
    creating = asyncio.Lock()

    def agent_of(request: Request) -> Agent | None:
        return load_agent(settings.agents_dir, request.path_params["agent_id"])

    async def host(agent: Agent) -> Hosted:
        async with creating:
            if agent.id not in hosted:
                entry = Hosted(settings, pool, agent)
                await entry.prepare()
                hosted[agent.id] = entry
            return hosted[agent.id]

    def not_found():
        return JSONResponse({"error": "no such agent"}, 404)

    async def healthz(request):
        return JSONResponse({"ok": True})

    async def agents(request):
        rows = []
        for agent in list_agents(settings.agents_dir):
            state, problem = status_of(settings.state_dir, agent)
            rows.append({
                "id": agent.id, "name": agent.name, "description": agent.description,
                "framework": agent.framework, "state": state, "problem": problem,
                "model": agent.model, "models": agent.models,
            })
        return JSONResponse({"agents": rows})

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
        return await (await host(agent)).dispatcher.handle_requests(request)

    async def context_info(request):
        agent = agent_of(request)
        if agent is None:
            return not_found()
        row = (await host(agent)).ledger.context(request.path_params["context_id"])
        return JSONResponse({"known": row is not None, "waiting": bool(row and row["waiting_task"])})

    @contextlib.asynccontextmanager
    async def lifespan(app):
        reaper = asyncio.create_task(pool.reap_forever())
        try:
            yield
        finally:
            reaper.cancel()
            for entry in hosted.values():
                await entry.close()
            await pool.close()

    app = Starlette(
        routes=[
            Route("/healthz", healthz),
            Route("/agents", agents),
            Route("/agents/{agent_id}/.well-known/agent-card.json", card),
            Route("/agents/{agent_id}/a2a", rpc, methods=["POST"]),
            Route("/agents/{agent_id}/contexts/{context_id:path}", context_info),
        ],
        lifespan=lifespan,
    )
    return TokenAuth(app, token)
