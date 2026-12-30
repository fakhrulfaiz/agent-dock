"""The web apps of agents, each under its agent's own address on a port beside the service: /<agent>/app/.
The page of a service that an agent needs, such as its database, is at /<agent>.<service>.<port>/app/ in the same way.

A port of its own keeps their pages away from the page of agent-dock: they are another origin, which has neither its token nor its rights.
Who comes in, what is passed on and what is not: docs/design/web-app.md.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import secrets
import socket
import sys
import time
from collections import Counter
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.websockets import WebSocket, WebSocketDisconnect

from dock import files, frontend, share
from dock.agents import Agent
from dock.apps import PREFIX, Apps
from dock.config import Settings
from dock.files import FileProblem

log = logging.getLogger("dock")

PLACE = re.compile(rb"/([a-z0-9][a-z0-9-]{0,62}(?:\.[a-z0-9-]{1,40}\.\d{1,5})?)/app(/.*)?")
# How a page of the app talks with its agent, the same as an app with a token does.
ASKED = re.compile(r"/([a-z0-9][a-z0-9-]{0,62})/app/\.dock/(invoke|ag-ui|stop|conversations/[^/]+/result|attachments/[^/]+/[^/]+)")
# The chat for other people, and what its page may ask for: less than a page of the agent itself.
CHAT = re.compile(r"/([a-z0-9][a-z0-9-]{0,62})/chat(/.*)?")
APP_ENTER = re.compile(r"/([a-z0-9][a-z0-9-]{0,62})/app/\.dock/(about|enter)")  # the password of an agent's own page
CHAT_ASKS = re.compile(r"(ag-ui|stop|conversations/[^/]+/result|attachments/[^/]+/[^/]+)")
MOST_PASSWORD = 4096  # bytes of a request to sign in
DOOR = "dock_door"
GUEST = "dock_guest"  # tells apart those who use an app that is open to all
TICKET = "dock_ticket"
DIRECT = "dock_direct"  # opens the database itself to its page, which connects to it at the root of an address
ROOT = "dock_root"  # which app is at the root of the port in this browser: pages that are a program of their own cannot live under a prefix
TOKEN = "x-dock-token"  # for a program, when the app uses Authorization itself
TICKET_SECONDS, DOOR_SECONDS = 60, 12 * 3600
LOCAL = ("localhost", "127.0.0.1", "[::1]")
# For pages that agent-dock serves itself: they load nothing from elsewhere and send nothing there.
ONLY_HERE = "default-src 'self' 'unsafe-inline' data: blob:; object-src 'none'; base-uri 'self'; form-action 'self'"
# Scripts write cookies too. Under a name with the agent in it they reach only their own app, and it alone is told of them.
COOKIES = """(() => {
  const own = Object.getOwnPropertyDescriptor(Document.prototype, "cookie"), mine = %s
  Object.defineProperty(document, "cookie", {
    configurable: true,
    get: () => own.get.call(document).split("; ").filter((one) => one.startsWith(mine)).map((one) => one.slice(mine.length)).join("; "),
    set: (one) => own.set.call(document, mine + String(one).trimStart()),
  })
  document.currentScript?.remove()
})()"""
COOKIES_AT = b"/.dock/cookies.js"
HEAD = re.compile(rb"<head(?:\s[^>]*)?>", re.IGNORECASE)
HOP = {b"connection", b"keep-alive", b"proxy-authenticate", b"proxy-authorization", b"proxy-connection", b"te", b"trailer", b"transfer-encoding", b"upgrade"}
NOT_IN = HOP | {b"host", b"cookie", b"origin", b"referer", b"forwarded", TOKEN.encode()}
# These speak for the whole host name, so also for agent-dock and whatever else is on it. Framing is said by us.
NOT_OUT = HOP | {b"set-cookie", b"location", b"x-frame-options", b"referrer-policy", b"service-worker-allowed", b"strict-transport-security",
                 b"clear-site-data", b"alt-svc", b"server", b"date"}


def listening(host: str, port: int) -> socket.socket:
    one = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET)
    try:
        if sys.platform != "win32":  # there it would let two programs have one port
            one.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        one.bind((host, port))
    except OSError:
        one.close()
        raise
    return one


class Choices:
    """What a person chose for the app of each agent. Not in agent.yaml: code from elsewhere must not open itself to others."""

    def __init__(self, state_dir: Path) -> None:
        self.path = state_dir / "web-apps.json"

    def all(self) -> dict[str, dict]:
        try:
            found = json.loads(self.path.read_text(encoding="utf-8"))
            return {agent: one for agent, one in found.items() if isinstance(one, dict)}
        except (OSError, ValueError, AttributeError):
            return {}

    def of(self, agent_id: str) -> dict:
        one = self.all().get(agent_id, {})
        return {"on": one.get("on") is True, "public": one.get("public") is True}

    def set(self, agent_id: str, **said: bool) -> None:
        found = self.all()
        found[agent_id] = self.of(agent_id) | said
        self._write(found)

    def forget(self, agent_id: str) -> None:
        if (found := self.all()).pop(agent_id, None) is not None:
            self._write(found)

    def _write(self, found: dict) -> None:
        partial = self.path.with_suffix(".tmp")
        partial.write_text(json.dumps(found), encoding="utf-8")
        partial.replace(self.path)


class NoTickets(logging.Filter):
    """The log of requests names their addresses."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(re.sub(rf"({TICKET}=)[^&\s]+", r"\1…", one) if isinstance(one, str) else one for one in record.args)
        return True


logging.getLogger("uvicorn.access").addFilter(NoTickets())


class Doors:
    """Who may come in: a person whom the page of agent-dock sent here with a ticket, which works once and becomes a cookie of that app only."""

    def __init__(self) -> None:
        self.tickets: dict[str, tuple[str, str | None, float]] = {}
        self.open: dict[str, tuple[str, str | None, float]] = {}

    @staticmethod
    def _new(where: dict, agent_id: str, page: str | None, seconds: float) -> str:
        now = time.monotonic()
        for old in [key for key, (_, _, until) in where.items() if until < now]:
            del where[old]
        secret = secrets.token_urlsafe(32)
        where[_hash(secret)] = (agent_id, page, now + seconds)
        return secret

    def ticket(self, agent_id: str, page: str | None) -> str:
        """`page`: the origin of agent-dock's page, which may show the app in a frame."""
        return self._new(self.tickets, agent_id, page, TICKET_SECONDS)

    def swap(self, ticket: str, agent_id: str) -> str | None:
        found = self.tickets.pop(_hash(ticket), None)
        if found is None or found[0] != agent_id or found[2] < time.monotonic():
            return None
        return self._new(self.open, agent_id, found[1], DOOR_SECONDS)

    def who(self, secret: str | None, agent_id: str) -> tuple[bool, str | None]:
        """Whether the cookie opens this app, and the page that may show it."""
        found = self.open.get(_hash(secret)) if secret else None
        if found is None or found[0] != agent_id or found[2] < time.monotonic():
            return False, None
        return True, found[1]

    def shut(self, agent_id: str) -> None:
        for where in (self.tickets, self.open):
            for key in [key for key, one in where.items() if one[0].split(".")[0] == agent_id]:
                del where[key]


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


class Front:
    def __init__(self, settings: Settings, port_of: Callable[[str], int | None], folder_of: Callable[[str], tuple[Path, str] | None], direct_of: Callable[[str], int | None],
                 pages_of: Callable[[str], tuple[int | None, frontend.Pages] | None] = lambda _: None,
                 agent_of: Callable[[str], Agent | None] = lambda _: None) -> None:
        """`port_of`: the port of an agent's server, when it answers. `folder_of`: its pages, when they are only files. `direct_of`: the port of the
        database behind a page that connects to it from the browser. `pages_of`: the port of the pages that run beside an agent's server."""
        self.settings, self.port_of, self.folder_of, self.direct_of = settings, port_of, folder_of, direct_of
        self.pages_of, self.agent_of = pages_of, agent_of
        self.shares = share.Shares(settings.state_dir)
        self.page_file = None  # gives a file of agent-dock's own page, for the chat with other people
        self.sockets: Counter[str] = Counter()  # open connections, by place
        self.inner = None  # the service itself, for `ask`
        self.apps, self.choices, self.doors = Apps(settings.state_dir), Choices(settings.state_dir), Doors()
        self.port: int | None = None
        self.problem = ""
        self.way = httpx.AsyncHTTPTransport(trust_env=False, limits=httpx.Limits(max_connections=None))  # not a client: that follows, remembers cookies and logs
        self.narrow: dict[str, httpx.AsyncHTTPTransport] = {}
        self.server = self.task = None
        self.opening = asyncio.Lock()

    # ---------- its port ----------

    async def listen(self) -> None:
        """Opens the port when the first app starts, so that without one there is none."""
        import uvicorn

        async with self.opening:
            if self.port is not None:
                return
            try:
                sock = listening(self.settings.host, self.settings.web_port)
            except OSError:
                self.problem = f"Port {self.settings.web_port} is taken. Choose another with DOCK_WEB_PORT"
                raise FileProblem(self.problem, 409) from None
            self.server = uvicorn.Server(uvicorn.Config(self, log_config=None, lifespan="off", server_header=False, timeout_graceful_shutdown=2, ws_max_size=64 * 1024 * 1024))
            self.server.capture_signals = contextlib.nullcontext  # those are for the service itself
            self.task = asyncio.create_task(self.server.serve(sockets=[sock]))
            self.port, self.problem = sock.getsockname()[1], ""

    async def close(self) -> None:
        if self.server is not None:
            self.server.should_exit = True
            await asyncio.gather(self.task, return_exceptions=True)
        for way in (self.way, *self.narrow.values()):
            await way.aclose()

    @property
    def web_url(self) -> str:
        return self.settings.web_url or self.shares.address()

    def base(self, request: Request) -> str | None:
        """Where the person who asks reaches the port: what DOCK_WEB_URL says, or the same host. Behind https nobody can know."""
        host = request.url.hostname or ""
        if not re.fullmatch(r"[A-Za-z0-9.:_-]+", host):  # it goes into a header too
            return None
        host = f"[{host}]" if ":" in host else host
        if host not in LOCAL and self.web_url:
            return self.web_url
        port = self.port or self.settings.web_port  # the page is told before the port opens
        return f"http://{host}:{port}" if request.url.scheme == "http" and port else None

    def address(self, request: Request, agent_id: str) -> str | None:
        return f"{base}/{agent_id}/app/" if (base := self.base(request)) else None

    # ---------- a request ----------

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            request = Request(scope, receive)
            if (found := ASKED.fullmatch(scope["path"])) and self.may(request, found[1])[0]:
                return await self.ask(request, found[1], found[2], send)
            if (found := APP_ENTER.fullmatch(scope["path"])) and (shared := self.shares.of(share.page_of(found[1]))) and not self.may(request, found[1])[0]:
                return await (await self.to_app(request, found[1], shared, found[2]))(scope, receive, send)
            if found := CHAT.fullmatch(scope["path"]):
                return await self.chat(request, found[1], found[2], send)
            answer = await self.answer(request)
            await answer(scope, receive, send)
        elif scope["type"] == "websocket":
            await self.socket(WebSocket(scope, receive, send))

    async def answer(self, request: Request) -> Response:
        path = request.scope["raw_path"].partition(b"?")[0]
        found = PLACE.fullmatch(path)
        if found is None and request.method == "GET" and (own := self.page_file(request.url.path)):  # what the chat's page is made of
            return own
        if found is None:
            return self.back(request, path) or await self.at_root(request, path) or JSONResponse({"error": "There is nothing here"}, 404)
        agent_id, rest = found[1].decode(), found[2]
        query = request.url.query
        if rest is None:
            return RedirectResponse(f"/{agent_id}/app/" + (f"?{query}" if query else ""), 307)
        if TICKET in request.query_params and request.method == "GET":
            return self.enter(request, agent_id, path.decode("latin-1"))
        inside, page = self.may(request, agent_id)
        if not inside:
            return self.refused(request, agent_id)
        if (folder := self.folder_of(agent_id)) is not None:
            return await self.file(request, agent_id, folder, page)
        if (beside := self.pages_of(agent_id)) and request.method in ("GET", "HEAD") and not self.app_of(request, agent_id):
            inner = beside[1].for_api(rest.decode("latin-1"))
            if inner is None:
                return self.to_root(request, agent_id, rest, page)
        port = self.port_of(agent_id)
        if port is None:
            return JSONResponse({"error": "This app is not running"}, 503)
        return await self.pass_on(request, agent_id, port, rest, page)

    def to_root(self, request: Request, agent_id: str, rest: bytes, page: str | None) -> Response:
        """Puts the pages of this app at the root of the port, for this browser."""
        inside = self.doors.who(request.cookies.get(DOOR), agent_id)[0]
        query = request.url.query
        there = "/" + rest.decode("latin-1").lstrip("/\\")  # never the address of another site
        answer = RedirectResponse(there + (f"?{query}" if query else ""), 303, {"cache-control": "no-store", "referrer-policy": "no-referrer"})
        secret = self.doors._new(self.doors.open, agent_id, page, DOOR_SECONDS) if inside else ""
        answer.set_cookie(ROOT, f"{agent_id}.{secret}", max_age=DOOR_SECONDS, path="/", secure=request.url.scheme == "https", httponly=True, samesite="lax")
        return answer

    def rooted(self, request: Request | WebSocket) -> tuple[str, frontend.Pages, int | None, bool, str | None] | None:
        """The app at the root in this browser: its name, what is said of its pages, their port, whether the person may come in, and the page that may show it."""
        agent_id, _, secret = request.cookies.get(ROOT, "").partition(".")
        beside = self.pages_of(agent_id) if agent_id else None
        if beside is None:
            return None
        inside, page = self.doors.who(secret, agent_id)
        return agent_id, beside[1], beside[0], inside or self.choices.of(agent_id)["public"], page

    async def at_root(self, request: Request, path: bytes) -> Response | None:
        if (found := self.rooted(request)) is None:
            return None
        agent_id, pages, port, may, page = found
        if not may:
            return self.refused(request, agent_id)
        if "service-worker" in request.headers:  # it would sit in front of every app of this port
            return JSONResponse({"error": "No service workers here"}, 403)
        if path == COOKIES_AT:
            return Response(COOKIES % json.dumps(f"dock.{agent_id}."), headers={"content-type": "text/javascript", "cache-control": "no-store"})
        inner = pages.for_api(path.decode("latin-1"))
        if inner is not None:
            port = self.port_of(agent_id)
        if port is None:
            return JSONResponse({"error": "This app is not running"}, 503)
        place = frontend.API if inner is not None and inner != path.decode("latin-1") else ""
        return await self.pass_on(request, agent_id, port, path if inner is None else inner.encode("latin-1"), page, place, root=True)

    async def file(self, request: Request, agent_id: str, folder: tuple[Path, str], page: str | None) -> Response:
        if request.method not in ("GET", "HEAD"):
            return JSONResponse({"error": "These are only files"}, 405)
        path = request.scope["path"].removeprefix(f"/{agent_id}/app/")
        try:
            kind, data = await asyncio.to_thread(files.page, folder[0], f"{folder[1]}/{path}" + ("index.html" if path == "" or path.endswith("/") else ""))
        except FileProblem:
            return JSONResponse({"error": "There is no such file"}, 404)
        answer = Response(data, headers={"content-type": kind, "cache-control": "no-cache", "x-content-type-options": "nosniff", "referrer-policy": "same-origin",
                                       "content-security-policy": f"{ONLY_HERE}; {framed(page)}"})
        if not self.doors.who(request.cookies.get(DOOR), agent_id)[0] and len(request.cookies.get(GUEST, "")) < 32:
            answer.set_cookie(GUEST, secrets.token_urlsafe(32), max_age=30 * 24 * 3600, path=f"/{agent_id}/app", secure=request.url.scheme == "https", httponly=True, samesite="lax")
        return answer

    async def ask(self, request: Request, agent_id: str, way: str, send) -> None:
        """A page talks with its own agent and no other, as an app that sees only the conversations begun behind the same door."""
        scope, origin = request.scope, request.headers.get("origin")
        if request.method != "GET" and (origin is None or urlsplit(origin).netloc != request.headers.get("host")) and not self.app_of(request, agent_id):
            return await JSONResponse({"error": "This request comes from another page"}, 403)(scope, request.receive, send)
        path = f"/agents/{agent_id}/{way}"
        kept = [(name, value) for name, value in scope["headers"] if name not in (b"cookie", b"authorization", TOKEN.encode())]
        app, guest = self.app_of(request, agent_id), request.cookies.get(GUEST, "")
        secret = request.cookies.get(DOOR) if self.doors.who(request.cookies.get(DOOR), agent_id)[0] else guest if len(guest) >= 32 else None
        if app is None and secret is None:
            return await JSONResponse({"error": "Open the page of this app first"}, 401)(scope, request.receive, send)
        who = app["id"] if app else f"web-{_hash(secret)[:32]}"
        await self.inner({**scope, "path": path, "raw_path": path.encode(), "headers": kept, "app_id": who, "app_name": app["name"] if app else "Its app", "app_agents": [agent_id]}, request.receive, send)

    # ---------- the chat for other people ----------

    async def chat(self, request: Request, agent_id: str, rest: str | None, send) -> None:
        scope, receive = request.scope, request.receive
        if rest is None:
            return await RedirectResponse(f"/{agent_id}/chat/", 307)(scope, receive, send)
        shared, agent = self.shares.of(agent_id), self.agent_of(agent_id)
        if shared is None or agent is None or share.hindrance(agent, shared["who"]):
            answer = self.page_file("/page/chat.html", 404) if rest == "/" else JSONResponse({"error": "This chat is not open"}, 404)
            return await answer(scope, receive, send)
        way = rest.removeprefix("/.dock/")
        origin = request.headers.get("origin")
        if request.method != "GET" and (origin is None or urlsplit(origin).netloc != request.headers.get("host")):
            return await JSONResponse({"error": "This request comes from another page"}, 403)(scope, receive, send)
        visitor = self.shares.visitor(shared, request.cookies.get(share.COOKIE))
        if rest == "/" and request.method == "GET":
            answer = self.page_file("/page/chat.html")
            if visitor is None and shared["who"] == "anyone":
                self.known(request, answer, shared)
            return await answer(scope, receive, send)
        if rest == "/.dock/about" and request.method == "GET":
            answer = JSONResponse({"name": agent.name, "inside": visitor is not None, "files": bool(agent.accepts) and visitor is not None}, headers={"cache-control": "no-store"})
            return await answer(scope, receive, send)
        if rest == "/.dock/enter" and request.method == "POST" and shared["who"] == "password":
            return await (await self.with_password(request, shared, lambda answer: self.known(request, answer, shared)))(scope, receive, send)
        if not CHAT_ASKS.fullmatch(way) or way == rest:
            return await JSONResponse({"error": "There is nothing here"}, 404)(scope, receive, send)
        if visitor is None:
            return await JSONResponse({"error": "Sign in first"}, 401)(scope, receive, send)
        if way == "ag-ui" and request.method == "POST" and (full := await asyncio.to_thread(self.shares.count, shared, visitor)):
            return await JSONResponse({"error": full}, 429)(scope, receive, send)
        path = f"/agents/{agent_id}/{way}"
        kept = [(name, value) for name, value in scope["headers"] if name not in (b"cookie", b"authorization", TOKEN.encode())]
        await self.inner({**scope, "path": path, "raw_path": path.encode(), "headers": kept, "app_id": f"chat-{visitor}", "app_name": "Shared chat", "app_agents": [agent_id], "guest": True}, receive, send)

    async def to_app(self, request: Request, agent_id: str, shared: dict, way: str) -> Response:
        """The password of an agent's own page. Who has it comes in by the same door as the person here."""
        if way == "about":
            agent = self.agent_of(agent_id)
            return JSONResponse({"name": agent.name if agent else agent_id, "inside": False, "files": False, "app": True}, headers={"cache-control": "no-store"})
        origin = request.headers.get("origin")
        if request.method != "POST" or origin is None or urlsplit(origin).netloc != request.headers.get("host"):
            return JSONResponse({"error": "This request comes from another page"}, 403)

        def let_in(answer: Response) -> None:
            answer.set_cookie(DOOR, self.doors._new(self.doors.open, agent_id, None, DOOR_SECONDS), max_age=DOOR_SECONDS, path=f"/{agent_id}/app", secure=request.url.scheme == "https", httponly=True, samesite="lax")

        return await self.with_password(request, shared, let_in)

    def refused(self, request: Request, agent_id: str) -> Response:
        if "." in agent_id or "text/html" not in request.headers.get("accept", "") or self.shares.of(share.page_of(agent_id)) is None:
            return refused(request)
        if request.scope["path"] == f"/{agent_id}/app/":
            return self.page_file("/page/chat.html", 401)
        return RedirectResponse(f"/{agent_id}/app/", 303, {"cache-control": "no-store"})

    async def with_password(self, request: Request, shared: dict, let_in: Callable[[Response], None]) -> Response:
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > MOST_PASSWORD:
                return JSONResponse({"error": "The request is too large"}, 413)
        try:
            given = json.loads(data)["password"]
        except (ValueError, KeyError, TypeError):
            given = None
        if not isinstance(given, str):
            return JSONResponse({"error": "Send the password"}, 400)
        admitted = await asyncio.to_thread(self.shares.admits, shared, given, request.client.host if request.client else "")
        if not admitted:
            return JSONResponse({"error": "Too many tries. Wait a quarter of an hour" if admitted is None else "This password is wrong"}, 429 if admitted is None else 401)
        answer = JSONResponse({"inside": True})
        let_in(answer)
        return answer

    def known(self, request: Request, answer: Response, shared: dict) -> None:
        answer.set_cookie(share.COOKIE, self.shares.pass_for(shared), max_age=share.COOKIE_SECONDS, path=f"/{shared['agent']}/chat", secure=request.url.scheme == "https", httponly=True, samesite="lax")

    def back(self, request: Request, path: bytes) -> Response | None:
        """An app that writes /login/ for its own page means the one under its address. Its page says in Referer which app it is."""
        came = urlsplit(request.headers.get("referer", ""))
        found = PLACE.fullmatch(came.path.encode("latin-1", "replace")) if came.netloc == request.headers.get("host") else None
        if found is None:
            return None
        query = request.scope["query_string"]
        return Response(status_code=307, headers={"location": (b"/" + found[1] + b"/app" + path + (b"?" + query if query else b"")).decode("latin-1"), "cache-control": "no-store"})

    def enter(self, request: Request, agent_id: str, path: str) -> Response:
        secret = self.doors.swap(request.query_params[TICKET], agent_id)
        if secret is None and not self.may(request, agent_id)[0]:
            return self.refused(request, agent_id)
        left = urlencode([(key, value) for key, value in parse_qsl(request.url.query, keep_blank_values=True) if key != TICKET])
        answer = RedirectResponse(path + (f"?{left}" if left else ""), 303, {"cache-control": "no-store", "referrer-policy": "no-referrer"})
        if secret is not None:
            answer.set_cookie(DOOR, secret, max_age=DOOR_SECONDS, path=f"/{agent_id}/app", secure=request.url.scheme == "https", httponly=True, samesite="lax")
            if self.direct_of(agent_id) is not None:
                answer.set_cookie(DIRECT, self.doors._new(self.doors.open, agent_id, None, DOOR_SECONDS), max_age=DOOR_SECONDS, path="/", secure=request.url.scheme == "https", httponly=True, samesite="strict")
        return answer

    def may(self, request: Request | WebSocket, agent_id: str) -> tuple[bool, str | None]:
        inside, page = self.doors.who(request.cookies.get(DOOR), agent_id)
        if inside or self.choices.of(agent_id)["public"]:
            return True, page
        return self.app_of(request, agent_id) is not None, None

    def app_of(self, request: Request | WebSocket, agent_id: str) -> dict | None:
        app = self.apps.who(request.headers.get(TOKEN) or request.headers.get("authorization", "").removeprefix("Bearer "))
        return app if app is not None and agent_id in app["agents"] else None

    # ---------- passing on ----------

    def inwards(self, request: Request | WebSocket, agent_id: str, port: int, root: bool = False) -> list[tuple[bytes, bytes]]:
        """The headers for the app. It sees itself at 127.0.0.1, as most only answer there, and only its own cookies."""
        host, own = request.headers.get("host", ""), f"http://127.0.0.1:{port}"
        kept = [(name, value) for name, value in request.headers.raw
                if name not in NOT_IN and not name.startswith(b"x-forwarded-") and not (name == b"authorization" and value.startswith(f"Bearer {PREFIX}".encode()))]
        kept.append((b"host", f"127.0.0.1:{port}".encode()))
        if origin := request.headers.get("origin"):
            kept.append((b"origin", (own if urlsplit(origin).netloc == host else origin).encode("latin-1")))
        came = urlsplit(request.headers.get("referer", ""))
        if came.netloc == host and (found := PLACE.fullmatch(came.path.encode("latin-1", "replace"))):
            kept.append((b"referer", own.encode() + (found[2] or b"/") + (f"?{came.query}" if came.query else "").encode("latin-1")))
        elif root and came.netloc == host:
            kept.append((b"referer", (own + came.path + (f"?{came.query}" if came.query else "")).encode("latin-1", "replace")))
        mine = f"dock.{agent_id}."
        cookies = [part.strip().removeprefix(mine) for line in request.headers.getlist("cookie") for part in line.split(";") if part.strip().startswith(mine)]
        if cookies:
            kept.append((b"cookie", "; ".join(cookies).encode("latin-1")))
        if root:  # it sees one address of its own everywhere, as some compare them
            return kept
        scheme = {"ws": "http", "wss": "https"}.get(request.url.scheme, request.url.scheme)
        return [*kept, (b"x-forwarded-prefix", f"/{agent_id}/app".encode()), (b"x-forwarded-proto", scheme.encode()), (b"x-forwarded-host", host.encode("latin-1"))]

    def way_to(self, place: str) -> httpx.AsyncHTTPTransport:
        """A service such as Neo4j has few threads for its page and gets stuck when a browser asks for everything at once, which it does over HTTP/2. So it
        gets no more connections than a browser would open to it."""
        if "." not in place:
            return self.way
        if place not in self.narrow:
            self.narrow[place] = httpx.AsyncHTTPTransport(trust_env=False, limits=httpx.Limits(max_connections=6))
        return self.narrow[place]

    async def pass_on(self, request: Request, agent_id: str, port: int, rest: bytes, page: str | None, place: str | None = None, root: bool = False) -> Response:
        """`place`: what its own addresses begin with here."""
        place = f"/{agent_id}/app" if place is None else place
        query = request.scope["query_string"]
        has_body = "content-length" in request.headers or "transfer-encoding" in request.headers
        headers = self.inwards(request, agent_id, port, root)
        shown = root and "text/html" in request.headers.get("accept", "")
        if shown:  # a line is added to it
            headers = [(name, value) for name, value in headers if name != b"accept-encoding"] + [(b"accept-encoding", b"identity")]
        asked = httpx.Request(request.method, httpx.URL(scheme="http", host="127.0.0.1", port=port, raw_path=rest + (b"?" + query if query else b"")),
                              headers=headers, content=request.stream() if has_body else None, extensions={"timeout": {"connect": 10}})
        try:
            got = await self.way_to(agent_id).handle_async_request(asked)
        except httpx.TransportError as error:
            log.info("The app of %s did not answer: %s", agent_id, error)
            return JSONResponse({"error": "This app did not answer"}, 502)

        async def body() -> AsyncIterator[bytes]:
            try:
                async for part in got.aiter_raw():
                    yield part
            finally:
                await got.aclose()

        page_of_it = shown and "text/html" in got.headers.get("content-type", "") and not got.headers.get("content-encoding")
        answer = StreamingResponse(with_cookies(body()) if page_of_it else body(), got.status_code)
        answer.raw_headers = outwards(got.headers.raw, agent_id, port, request.url.scheme == "https", page, place, root)
        if page_of_it:
            answer.raw_headers = [(name, value) for name, value in answer.raw_headers if name != b"content-length"]
        return answer

    async def socket(self, here: WebSocket) -> None:
        import websockets.asyncio.client as client
        from websockets.exceptions import ConnectionClosed, WebSocketException

        found = PLACE.fullmatch(here.scope["raw_path"].partition(b"?")[0])
        agent_id = found[1].decode() if found else ""
        origin = here.headers.get("origin")
        port = self.port_of(agent_id) if found and self.may(here, agent_id)[0] else None
        if here.scope["path"] == "/" and origin is not None and (one := self.doors.open.get(_hash(here.cookies.get(DIRECT, "")))) and one[2] > time.monotonic():
            agent_id, port = one[0], self.direct_of(one[0])
        rooted = self.rooted(here) if port is None and not found else None
        rest = found and found[2] or b"/"
        if rooted and rooted[3]:
            path = here.scope["raw_path"].partition(b"?")[0].decode("latin-1")
            inner = rooted[1].for_api(path)
            agent_id, port, rest = rooted[0], rooted[2] if inner is None else self.port_of(rooted[0]), (path if inner is None else inner).encode("latin-1")
        if port is None or (origin is not None and urlsplit(origin).netloc != here.headers.get("host")):  # another site must not use the person's cookie
            return await here.close()
        query = here.scope["query_string"]
        address = f"ws://127.0.0.1:{port}" + (rest + (b"?" + query if query else b"")).decode("latin-1")
        headers = [(name.decode("latin-1"), value.decode("latin-1")) for name, value in self.inwards(here, agent_id, port, bool(rooted))
                   if name != b"host" and not name.startswith(b"sec-websocket-")]
        try:
            there = await client.connect(address, additional_headers=headers, subprotocols=here.scope.get("subprotocols") or None, max_size=64 * 1024 * 1024, proxy=None, open_timeout=10, user_agent_header=None)
        except (OSError, TimeoutError, WebSocketException):
            return await here.close()

        async def out() -> None:
            while (one := await here.receive())["type"] == "websocket.receive":
                await there.send(one["text"] if one.get("text") is not None else one["bytes"])

        async def back() -> None:
            async for one in there:
                await (here.send_text(one) if isinstance(one, str) else here.send_bytes(one))

        async with there:
            self.sockets[agent_id] += 1
            await here.accept(there.subprotocol)
            ways = {asyncio.create_task(out()), asyncio.create_task(back())}
            try:
                await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
            finally:
                self.sockets[agent_id] -= 1
                for way in ways:
                    way.cancel()
                for ended in await asyncio.gather(*ways, return_exceptions=True):
                    if isinstance(ended, Exception) and not isinstance(ended, ConnectionClosed):
                        log.info("The connection to the app of %s ended: %r", agent_id, ended)
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):  # the browser closed it first
            await here.close(there.close_code if there.close_code in (1000, 1001) or (there.close_code or 0) >= 3000 else 1000)


def outwards(headers: list[tuple[bytes, bytes]], agent_id: str, port: int, secure: bool, page: str | None, place: str, root: bool = False) -> list[tuple[bytes, bytes]]:
    kept = [(name.lower(), value) for name, value in headers if name.lower() not in NOT_OUT]
    for name, value in headers:
        if name.lower() == b"set-cookie":
            kept += [(b"set-cookie", one.encode("latin-1")) for one in cookies_of(value.decode("latin-1"), agent_id, secure, root)]
        elif name.lower() == b"location":
            kept.append((b"location", under(value.decode("latin-1"), place, port).encode("latin-1")))
    # A page in a frame of agent-dock is wanted, in one of anybody else not. The Referer is what `back` reads.
    kept.append((b"content-security-policy", framed(page).encode("latin-1")))
    kept.append((b"referrer-policy", b"same-origin"))
    if root:  # another app may be at the same address in a minute
        said = b"; ".join(value for name, value in kept if name == b"cache-control").lower()
        if b"immutable" not in said:
            kept = [(name, value) for name, value in kept if name != b"cache-control"] + [(b"cache-control", b"no-store" if b"no-store" in said else b"no-cache")]
    return kept


async def with_cookies(parts: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    """The page with COOKIES before its own scripts."""
    line, held, looking = b'<script src="' + COOKIES_AT + b'"></script>', b"", True
    async for part in parts:
        if not looking:
            yield part
            continue
        held += part
        if (head := HEAD.search(held)) or len(held) > 65536:
            yield held[: head.end()] + line + held[head.end():] if head else held
            looking = False
    if looking:
        yield held


def framed(page: str | None) -> str:
    return f"frame-ancestors 'self'{f' {page}' if page else ''}"


def under(address: str, place: str, port: int) -> str:
    """An address of the app itself as one under its place here."""
    parts = urlsplit(address)
    if parts.netloc in (f"127.0.0.1:{port}", f"localhost:{port}"):
        address = address.split(parts.netloc, 1)[1] or "/"
        address = address if address.startswith("/") else f"/{address}"
    elif not address.startswith("/") or address.startswith("//"):
        return address
    return address if address == place or address.startswith(f"{place}/") else place + address


def cookies_of(line: str, agent_id: str, secure: bool, root: bool = False) -> list[str]:
    """A browser sends the cookies of a host name to all its ports, so an app would get those of agent-dock's neighbours, and could name its own like
    theirs. So a cookie carries the agent's name and stays under its place, and only those are passed on. A script of the app may read
    the ones that are not HttpOnly by their own name: it gets a copy, which nobody reads back. At the root COOKIES makes that copy needless."""
    pair, *said = [part.strip() for part in line.split(";")]
    if "=" not in pair:
        return []
    flags = {name.strip().lower(): value.strip() for name, _, value in (part.partition("=") for part in said)}
    same = flags.get("samesite", "").capitalize()
    after = [f"Path={'/' if root else f'/{agent_id}/app'}", *(f"{shown}={flags[key]}" for key, shown in (("max-age", "Max-Age"), ("expires", "Expires")) if key in flags),
             f"SameSite={same if same in ('Lax', 'Strict') or (same == 'None' and secure) else 'Lax'}", *(["Secure"] if secure else [])]
    if root:
        return ["; ".join([f"dock.{agent_id}.{pair}", *after, *(["HttpOnly"] if "httponly" in flags else [])])]
    return ["; ".join([f"dock.{agent_id}.{pair}", *after, "HttpOnly"]), *([] if "httponly" in flags else ["; ".join([pair, *after])])]


def refused(request: Request) -> Response:
    if "text/html" in request.headers.get("accept", ""):
        return HTMLResponse("<!doctype html><meta name=viewport content='width=device-width'><title>Agent dock</title>"
                            "<body style='font:16px system-ui;display:grid;place-items:center;height:90vh;color-scheme:light dark'>Open this app from Agent dock.", 401,
                            {"cache-control": "no-store", "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'"})
    return JSONResponse({"error": "Open this app from agent-dock, or send the token of an app"}, 401)
