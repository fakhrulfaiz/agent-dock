"""Model connections: an agent asks its model through agent-dock, which has the key and counts the tokens. See docs/design/model-connections.md.

    the agent's process -- a token of its own --> 127.0.0.1, a free port, here -- the real key --> the provider

Nothing of a request or an answer is saved or logged, except how many tokens it took.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import secrets
import socket
from dataclasses import dataclass
from urllib.parse import unquote

import httpx
import uvicorn

from dock import keys
from dock.config import allowed_variable
from dock.limits import OUTPUT, Budget, OverBudget

log = logging.getLogger("dock")

MAX_BODY = 64 * 1024 * 1024
END = re.compile(rb"\r?\n\r?\n")  # of an event in a stream
# What belongs to one of the two ways only, and what says who asks.
NOT_SENT = {b"host", b"authorization", b"x-goog-api-key", b"cookie", b"accept-encoding", b"content-length", b"connection", b"transfer-encoding", b"expect"}
NOT_RETURNED = {b"content-length", b"content-encoding", b"transfer-encoding", b"connection", b"keep-alive", b"set-cookie"}


@dataclass(frozen=True)
class Provider:
    name: str
    address: str
    variable: str  # where its libraries look for the key
    addresses: tuple[str, ...]  # where they look for the address: not all in the same place
    header: str = "Authorization"  # what has the key


PROVIDERS = {
    "deepseek": Provider("DeepSeek", "https://api.deepseek.com/v1", "DEEPSEEK_API_KEY", ("DEEPSEEK_API_BASE", "DEEPSEEK_BASE_URL")),
    "openai": Provider("OpenAI", "https://api.openai.com/v1", "OPENAI_API_KEY", ("OPENAI_BASE_URL", "OPENAI_API_BASE")),
    "gemini": Provider("Gemini", "https://generativelanguage.googleapis.com", "GOOGLE_API_KEY", ("GOOGLE_GEMINI_BASE_URL",), "x-goog-api-key"),
}


@dataclass(frozen=True)
class Connection:
    """What `connection` in agent.yaml says."""

    id: str
    key: str  # its name in dock.keys

    @property
    def provider(self) -> Provider:
        return PROVIDERS[self.id]

    @property
    def variable(self) -> str:
        return self.provider.variable


def read(text: str) -> Connection:
    """`deepseek`, or `deepseek=OTHER_KEY` for a key with another name. ValueError says what is wrong."""
    name, _, key = text.partition("=")
    if name not in PROVIDERS:
        *most, last = PROVIDERS
        raise ValueError(f"There is no connection '{name[:100]}' (use {', '.join(most)} or {last})")
    if "=" in text and not allowed_variable(key):
        raise ValueError(f"'{key[:100]}' in connection is not the name of a key")
    address_of(name)
    return Connection(name, key or PROVIDERS[name].variable)


def address_of(name: str) -> str:
    variable = f"DOCK_{name.upper()}_URL"
    address = os.environ.get(variable) or PROVIDERS[name].address
    if not re.fullmatch(r"https?://[^\s/?#]+[^\s?#]*", address):
        raise ValueError(f"{variable} must be an address that starts with http:// or https://")
    return address.rstrip("/")


def tokens_in(value) -> dict | None:
    """The token counts in an answer, or in a piece of one. Each provider has names of its own."""
    if not isinstance(value, dict):
        return None
    if isinstance(used := value.get("usageMetadata"), dict):  # Gemini
        found = (used.get("promptTokenCount"), (used.get("candidatesTokenCount") or 0) + (used.get("thoughtsTokenCount") or 0), used.get("cachedContentTokenCount"))
    else:
        inside = value.get("response")  # the last event of the newer API of OpenAI
        used = value.get("usage") or (inside.get("usage") if isinstance(inside, dict) else None)
        if not isinstance(used, dict):
            return None
        details = used.get("prompt_tokens_details") or used.get("input_tokens_details") or {}
        cached = details.get("cached_tokens") if isinstance(details, dict) else None
        found = (used.get("prompt_tokens", used.get("input_tokens")), used.get("completion_tokens", used.get("output_tokens", 0)), cached or used.get("prompt_cache_hit_tokens"))
    if not isinstance(found[0], int):
        return None
    return dict(zip(("input_tokens", "output_tokens", "cached_tokens"), (n if isinstance(n, int) else 0 for n in found)))


class Asked:
    """One request to a model that was not refused."""

    tokens: dict | None = None
    cost: float | None = None  # in US dollars, when the price of its model is known


class Access:
    """What one process of an agent has: a token that works while it lives."""

    def __init__(self, connection: Connection, port: int, budget: Budget | None = None) -> None:
        self.budget = budget  # its tokens for today, and its money for this month
        self.refused = ""  # why a request of the run it has now was refused, when that is used up
        self.provider, self.address = connection.provider, address_of(connection.id)
        self.key = keys.value(connection.key) or ""
        self.token = f"dock-{secrets.token_urlsafe(32)}"
        self.asked: list[Asked] = []  # by the run it has now
        self.port = port
        here = f"http://127.0.0.1:{port}"
        self.env = {self.provider.variable: self.token, **dict.fromkeys(self.provider.addresses, here)}

    def begin(self) -> None:
        """A run begins. What an earlier one still waits for no longer counts."""
        self.asked, self.refused = [], ""

    def tokens(self) -> dict | None:
        """Of the run so far. None when one request did not tell, rather than a number that is too low."""
        if not self.asked or any(one.tokens is None for one in self.asked):
            return None
        return {name: sum(one.tokens[name] for one in self.asked) for name in self.asked[0].tokens}

    def cost(self) -> float | None:
        """The same in money. None also when the price of one model is not known."""
        if not self.asked or any(one.cost is None for one in self.asked):
            return None
        return sum(one.cost for one in self.asked)


class Quiet(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self):  # those are for the service
        yield


class PassThrough:
    """Listens on this computer only, from the first agent with a connection on."""

    def __init__(self) -> None:
        self.open_: dict[str, Access] = {}
        self.server: Quiet | None = None
        self.port = 0
        self._starting = asyncio.Lock()

    async def open(self, connection: Connection, budget: Budget | None = None) -> Access:
        async with self._starting:
            if self.server is None:
                await self._start()
        access = Access(connection, self.port, budget)
        self.open_[access.token] = access
        return access

    def shut(self, access: Access) -> None:
        self.open_.pop(access.token, None)

    async def _start(self) -> None:
        logging.getLogger("httpx").setLevel(logging.WARNING)  # it would log each request
        listening = socket.socket()
        listening.bind(("127.0.0.1", 0))
        server = Quiet(uvicorn.Config(self, log_config=None, access_log=False, lifespan="off"))
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(None, connect=30), limits=httpx.Limits(max_connections=None))
        self._serving = asyncio.create_task(server.serve([listening]))
        while not server.started:
            if self._serving.done():
                raise RuntimeError("The model connections could not be started")
            await asyncio.sleep(0.01)
        self.server, self.port = server, listening.getsockname()[1]

    async def close(self) -> None:
        if self.server is not None:
            self.server.should_exit = self.server.force_exit = True
            await self._serving
            await self.client.aclose()
            self.server = None

    # ---------- one request ----------

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return
        headers = dict(scope["headers"])
        token = headers.get(b"x-goog-api-key") or headers.get(b"authorization", b"").removeprefix(b"Bearer ")
        access = self.open_.get(token.decode("latin-1"))
        path = scope["raw_path"].decode("latin-1")
        if access is None:
            return await refuse(send, 401, "This token is not one of a running agent")
        if scope["method"] not in ("GET", "POST"):
            return await refuse(send, 405, "Only GET and POST are passed on")
        if not path.startswith("/") or ".." in re.split(r"[/\\]", unquote(path)):
            return await refuse(send, 400, "This path is not passed on")
        body = b""
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body += message.get("body", b"")
            if len(body) > MAX_BODY:
                return await refuse(send, 413, "The request is too large")
            if not message.get("more_body"):
                break

        async def left() -> None:
            while (await receive())["type"] != "http.disconnect":
                pass

        # When the agent goes, as Stop makes it, the request to the provider ends too.
        both = [asyncio.create_task(self._pass_on(access, scope, path, body, send)), asyncio.create_task(left())]
        try:
            await asyncio.wait(both, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in both:
                task.cancel()
            await asyncio.gather(*both, return_exceptions=True)
        if not both[0].cancelled() and (error := both[0].exception()):
            raise error

    async def _pass_on(self, access: Access, scope, path: str, body: bytes, send) -> None:
        name = access.provider.name
        asked, reserved, guess = Asked(), None, 0
        if scope["method"] == "POST" and not path.endswith(":countTokens"):
            if access.budget is not None:
                guess = len(body) // 4  # about, for what is asked
                try:
                    reserved = access.budget.reserve({"input_tokens": guess, "output_tokens": longest_answer(body)}, model_of(path, body))
                except OverBudget as problem:
                    access.refused = str(problem)
                    # Not 429, as libraries would try that again and again.
                    return await refuse(send, 403, access.refused)
            access.asked.append(asked)
        run = access.asked
        body, added = with_count(path, body)
        headers = [(k, v) for k, v in scope["headers"] if k not in NOT_SENT]
        key = access.key if access.provider.header != "Authorization" else f"Bearer {access.key}"
        headers += [(access.provider.header.encode(), key.encode()), (b"accept-encoding", b"identity")]
        address = access.address + path + (f"?{query}" if (query := scope["query_string"].decode("latin-1")) else "")
        begun, received = False, 0

        def settle() -> None:
            """Before the end of the answer is sent, as the agent may ask again at once."""
            if reserved is not None and reserved.open:
                cost = reserved.settle(asked.tokens or {"input_tokens": min(guess, reserved.tokens), "output_tokens": min(received // 4, max(0, reserved.tokens - guess))})
                asked.cost = cost if asked.tokens else None

        try:
            async with self.client.stream(scope["method"], address, headers=headers, content=body) as answer:
                kind = answer.headers.get("content-type", "")
                returned = [(k.lower(), v) for k, v in answer.headers.raw if k.lower() not in NOT_RETURNED]
                start = {"type": "http.response.start", "status": answer.status_code, "headers": returned}
                if answer.status_code >= 300 or "json" in kind:
                    whole = await answer.aread()
                    received = len(whole)
                    if answer.status_code >= 300:
                        forget(run, asked)
                        guess = received = 0
                        whole = whole.replace(access.key.encode(), b"***") if access.key else whole
                    else:
                        asked.tokens = tokens_in(parsed(whole))
                    settle()
                    await send(start)
                    await send({"type": "http.response.body", "body": whole})
                    return
                begun = True
                await send(start)
                pieces = events(answer.aiter_bytes()) if "event-stream" in kind else answer.aiter_bytes()
                async for piece in pieces:
                    received += len(piece)
                    if b"sage" in piece and "event-stream" in kind:
                        value = parsed(b"".join(line[5:].strip() for line in piece.splitlines() if line.startswith(b"data:")))
                        if tokens := tokens_in(value):
                            asked.tokens = tokens  # Gemini tells the sum so far with each piece
                            if added and value.get("choices") == []:
                                continue  # the agent did not ask for it
                    await send({"type": "http.response.body", "body": piece, "more_body": True})
                settle()
                await send({"type": "http.response.body", "body": b""})
        except httpx.HTTPError as error:
            log.warning("%s could not be asked: %s", name, type(error).__name__)
            if not begun:
                forget(run, asked)
                guess = received = 0
                await refuse(send, 502, f"{name} could not be reached")
            # Else the answer just ends, unfinished: the agent's library tells that from a complete one.
        finally:  # also when the agent has gone meanwhile
            settle()


def longest_answer(body: bytes) -> int:
    """The most tokens an answer may take, as far as the request says so."""
    value = parsed(body)
    if not isinstance(value, dict):
        return OUTPUT
    inside = value.get("generationConfig")
    said = [value.get(name) for name in ("max_tokens", "max_completion_tokens", "max_output_tokens")] + [inside.get("maxOutputTokens") if isinstance(inside, dict) else None]
    return max((n for n in said if isinstance(n, int) and n > 0), default=OUTPUT)


def model_of(path: str, body: bytes) -> str | None:
    """Gemini has it in the path, the others in the request."""
    if found := re.search(r"/models/([^/:?]+):", path):
        return unquote(found[1])
    value = parsed(body)
    return value["model"] if isinstance(value, dict) and isinstance(value.get("model"), str) else None


def forget(run: list[Asked], asked: Asked) -> None:
    if asked in run:
        run.remove(asked)


def parsed(text: bytes):
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


def with_count(path: str, body: bytes) -> tuple[bytes, bool]:
    """A streamed chat request that asks for the token counts, and whether that was added. It is the only change to a request."""
    if not path.endswith("/chat/completions") or not isinstance(value := parsed(body), dict) or value.get("stream") is not True:
        return body, False
    options = value.get("stream_options") or {}
    if not isinstance(options, dict) or options.get("include_usage"):
        return body, False
    return json.dumps({**value, "stream_options": {**options, "include_usage": True}}).encode(), True


async def events(pieces):
    """A stream cut after each of its events, however it arrived."""
    rest = b""
    async for piece in pieces:
        rest += piece
        while end := END.search(rest):
            yield rest[:end.end()]
            rest = rest[end.end():]
    if rest:
        yield rest


async def refuse(send, status: int, text: str) -> None:
    body = json.dumps({"error": {"message": f"agent-dock: {text}", "type": "agent_dock"}}).encode()
    await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


through = PassThrough()  # one for the program, as the keys are
