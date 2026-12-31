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
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote

import httpx
import uvicorn

from dock import keys, swaps
from dock.config import allowed_variable
from dock.limits import OUTPUT, Budget, OverBudget
from dock.translating import NoTranslator, Translator

log = logging.getLogger("dock")

MAX_BODY = 64 * 1024 * 1024
THOUGHTS_CAP = 200  # per process, in memory only; never saved or logged
END = re.compile(rb"\r?\n\r?\n")  # of an event in a stream
# What belongs to one of the two ways only, and what says who asks.
NOT_SENT = {b"host", b"authorization", b"x-goog-api-key", b"x-api-key", b"cookie", b"accept-encoding", b"content-length", b"connection", b"transfer-encoding", b"expect"}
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


def _thought_keys(tool_calls: list) -> list[tuple]:
    """By tool call ids first, then by (name, arguments) for providers that rewrite ids."""
    ids = tuple(tc["id"] for tc in tool_calls if isinstance(tc, dict) and isinstance(tc.get("id"), str) and tc["id"])
    calls = []
    for tc in tool_calls:
        if not isinstance(tc, dict) or not isinstance(fn := tc.get("function"), dict):
            continue
        if isinstance(name := fn.get("name"), str) and name:
            raw = fn.get("arguments")
            try:
                args = json.dumps(json.loads(raw) if isinstance(raw, str) else raw, sort_keys=True, ensure_ascii=False)
            except (ValueError, TypeError):
                args = str(raw or "")
            calls.append((name, args))
    return [*([("ids", ids)] if ids else []), *([("calls", tuple(calls))] if calls else [])]


class Thoughts:
    """DeepSeek's reasoning_content and Gemini 3's tool-call extra_content kept in memory for the conversation."""

    def __init__(self) -> None:
        self._items: dict[tuple, str] = {}
        self._extras: dict[tuple, dict] = {}

    def remember(self, tool_calls: list, reasoning: str) -> None:
        if not tool_calls or not reasoning:
            return
        for key in _thought_keys(tool_calls):
            self._items.pop(key, None)
            self._items[key] = reasoning
        while len(self._items) > THOUGHTS_CAP:
            self._items.pop(next(iter(self._items)))

    def remember_extra(self, tool_call: dict, extra: dict) -> None:
        if not tool_call or not extra:
            return
        for key in _thought_keys([tool_call]):
            self._extras.pop(key, None)
            self._extras[key] = extra
        while len(self._extras) > THOUGHTS_CAP:
            self._extras.pop(next(iter(self._extras)))

    def put_back(self, body: dict) -> dict:
        messages = body.get("messages")
        if not isinstance(messages, list) or (not self._items and not self._extras):
            return body
        changed, out = False, []
        for one in messages:
            if isinstance(one, dict) and one.get("role") == "assistant" and isinstance(tool_calls := one.get("tool_calls"), list) and tool_calls:
                if self._items and "reasoning_content" not in one:
                    if found := next((self._items[key] for key in _thought_keys(tool_calls) if key in self._items), None):
                        one = {**one, "reasoning_content": found}
                        changed = True
                if self._extras:
                    new_calls, calls_changed = [], False
                    for tc in tool_calls:
                        if isinstance(tc, dict) and "extra_content" not in tc:
                            if found := next((self._extras[key] for key in _thought_keys([tc]) if key in self._extras), None):
                                tc = {**tc, "extra_content": found}
                                calls_changed = True
                        new_calls.append(tc)
                    if calls_changed:
                        one = {**one, "tool_calls": new_calls}
                        changed = True
            out.append(one)
        return {**body, "messages": out} if changed else body


def _tool_call_extra(tc: dict) -> dict | None:
    """Provider-specific tool-call metadata such as Gemini 3's `extra_content.google.thought_signature`."""
    if not isinstance(tc, dict):
        return None
    if isinstance(extra := tc.get("extra_content"), dict) and extra:
        out = dict(extra)
        if isinstance(google := out.get("google"), dict):
            out["google"] = dict(google)
        return out
    sig = tc.get("thought_signature") or (tc.get("provider_specific_fields") or {}).get("thought_signature")
    return {"google": {"thought_signature": sig}} if isinstance(sig, str) and sig else None


class ThoughtCollector:
    """Collects reasoning_content and tool-call extra_content from one answer (whole or streamed)."""

    def __init__(self, thoughts: Thoughts) -> None:
        self.thoughts = thoughts
        self._parts: list[str] = []
        self._calls: dict[int, dict] = {}

    def take_message(self, value) -> None:
        if not isinstance(value, dict) or not (choices := value.get("choices")) or not isinstance(choices[0], dict):
            return
        msg = choices[0].get("message")
        if isinstance(msg, dict) and isinstance(tool_calls := msg.get("tool_calls"), list):
            if isinstance(msg.get("reasoning_content"), str):
                self.thoughts.remember(tool_calls, msg["reasoning_content"])
            for tc in tool_calls:
                if extra := _tool_call_extra(tc):
                    self.thoughts.remember_extra(tc, extra)

    def take_chunk(self, value) -> None:
        if not isinstance(value, dict) or not (choices := value.get("choices")) or not isinstance(choices[0], dict):
            return
        delta = choices[0].get("delta")
        if not isinstance(delta, dict):
            return
        if isinstance(text := delta.get("reasoning_content"), str) and text:
            self._parts.append(text)
        for tc in delta.get("tool_calls") or ():
            if not isinstance(tc, dict):
                continue
            idx = tc.get("index", 0)
            entry = self._calls.setdefault(idx, {"id": "", "function": {"name": "", "arguments": ""}})
            if isinstance(tc.get("id"), str) and tc["id"]:
                entry["id"] = tc["id"]
            if isinstance(fn := tc.get("function"), dict):
                if isinstance(fn.get("name"), str) and fn["name"]:
                    entry["function"]["name"] += fn["name"]
                if isinstance(fn.get("arguments"), str) and fn["arguments"]:
                    entry["function"]["arguments"] += fn["arguments"]
            if extra := _tool_call_extra(tc):
                entry["extra_content"] = extra

    def finish(self) -> None:
        if self._calls:
            ordered = [self._calls[i] for i in sorted(self._calls)]
            if self._parts:
                self.thoughts.remember(ordered, "".join(self._parts))
            for tc in ordered:
                if isinstance(extra := tc.get("extra_content"), dict):
                    self.thoughts.remember_extra(tc, extra)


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


class Swapped(Access):
    """The same for an agent whose models others answer. Each provider that its code may ask is here, under an address of its own."""

    def __init__(self, swap: swaps.Swap, port: int, budget: Budget | None, value_of: Callable[[str], str | None], keep: tuple[Path, str] | None = None) -> None:
        self.budget, self.refused, self.swap, self.value_of, self.keep = budget, "", swap, value_of, keep
        self.key = ""  # there may be several, see `ways`
        self.token = f"dock-{secrets.token_urlsafe(32)}"
        self.asked, self.port, self.total, self.told = [], port, 0, set()
        self.thoughts = Thoughts()
        self.note: Callable[..., None] | None = None  # for a word to the person
        here = f"http://127.0.0.1:{port}/as"
        self.env = {name: self.token for one in swaps.ASKS.values() for name in one.variables} | dict.fromkeys(swap.held, self.token)
        self.env |= {name: f"{here}/{provider}" for provider, one in swaps.ASKS.items() for name in one.addresses}
        self.env["DOCK_SWAP_PROXY"] = here
        self.env["DOCK_SWAP_TOKEN"] = self.token
        if swap.every:
            self.env["DOCK_SWAP"] = swap.every.model  # for code that names no model at all
        self.env["OPENAI_AGENTS_DISABLE_TRACING"] = "1"  # it would send what is said to OpenAI

    @property
    def secrets(self) -> list[str]:
        return [value for name in {*self.swap.keys, *swaps.KEYS} if (value := self.value_of(name))]

    def say(self, text: str, fine: bool = False) -> None:
        if text not in self.told and self.note is not None:
            self.told.add(text)
            self.note(text, fine)

    def names(self, model: str | None) -> None:
        self.total += 1
        if model and self.keep and self.swap.of(model):
            with contextlib.suppress(OSError):
                swaps.note(*self.keep, model.removeprefix("models/"))


@dataclass(frozen=True)
class Way:
    """Where a request goes, and with which key."""

    name: str
    address: str
    key: str
    header: str = "Authorization"


class Quiet(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self):  # those are for the service
        yield


class PassThrough:
    """Listens on this computer only, from the first agent with a connection on."""

    def __init__(self) -> None:
        self.open_: dict[str, Access] = {}
        self.inner: dict[str, tuple[Swapped, swaps.Target]] = {}  # a token for each request that is being translated
        self.translator = Translator()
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

    async def swapped(self, agent, state_dir: Path | None = None) -> Swapped:
        async with self._starting:
            if self.server is None:
                await self._start()
        access = Swapped(agent.swap, self.port, agent.budget, agent.value_of, (state_dir, agent.id) if state_dir else None)
        self.open_[access.token] = access
        if self.translator.installed:  # most agents need it, and it takes seconds to start
            self._warming = asyncio.create_task(self._warm())
        return access

    async def _warm(self) -> None:
        try:
            await self.translator.ready()
        except (NoTranslator, OSError) as problem:
            log.warning("%s", problem)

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
        await self.translator.close()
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
        token = (headers.get(b"x-goog-api-key") or headers.get(b"x-api-key") or headers.get(b"authorization", b"").removeprefix(b"Bearer ")).decode("latin-1")
        access, to = self.inner.get(token, (self.open_.get(token), None))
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
        work = self._translated(access, to, body, send) if to else self._swap(access, scope, path, body, send) if isinstance(access, Swapped) else self._pass_on(access, scope, path, body, send)
        both = [asyncio.create_task(work), asyncio.create_task(left())]
        try:
            await asyncio.wait(both, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in both:
                task.cancel()
            await asyncio.gather(*both, return_exceptions=True)
        if not both[0].cancelled() and (error := both[0].exception()):
            raise error

    # ---------- one whose model is another ----------

    async def _swap(self, access: Swapped, scope, path: str, body: bytes, send) -> None:
        """Finds out who is asked and who answers."""
        _, _, provider, *rest = path.split("/", 3)
        if (asks := swaps.ASKS.get(provider)) is None:
            return await refuse(send, 404, "This path is not passed on")
        path = "/" + "/".join(rest)
        form, value = swaps.form_of(path), parsed(body) if body else None
        model = swaps.model_in(path, value)
        to = access.swap.of(model, form) if form and isinstance(value, dict) else None
        if to is None:
            return await self._as_asked(access, provider, asks, scope, path, body, model, send)
        access.names(model)
        if form == "embeddings":
            answers = to.answers
            key = access.value_of(answers.variable) if answers.variable else "none"
            if not key:
                return await refuse(send, 403, f"{to} needs {answers.variable}")
            emb_scope = {"method": "POST", "headers": [(b"content-type", b"application/json")], "query_string": b""}
            return await self._pass_on(access, emb_scope, "/embeddings", json.dumps({**value, "model": to.model}).encode(), send, Way(answers.name, answers.address(to.provider), key))
        same = to.provider == provider and form in (asks.form, "responses" if provider == "openai" else "")
        if same and form != "chat":  # in its own form, with another name
            path = re.sub(r"/models/[^/:?]+:", f"/models/{quote(to.model, safe='')}:", path)
            body = body if form == "gemini" else json.dumps({**value, "model": to.model}).encode()
            return await self._as_asked(access, provider, asks, scope, path, body, to.model, send)
        value, gone = swaps.left_out(form, value)
        for one in gone:
            access.say(f"{one} was left out: only {swaps.ANSWERS[provider].name} has this tool, and {to} answers")
        if form == "chat":
            return await self._translated(access, to, json.dumps(value).encode(), send)
        await self._translate(access, to, form, path, value, send)

    async def _as_asked(self, access: Swapped, provider: str, asks: swaps.Asks, scope, path: str, body: bytes, model: str | None, send) -> None:
        """To the provider that the code asks, for what has no swap, such as embeddings."""
        name = swaps.ANSWERS[provider].name
        key = next((value for one in asks.variables if (value := access.value_of(one))), None)
        if key is None:
            what = "embeddings" if "embed" in path.lower() else f"the model {model}" if model else path[:100]
            text = f"This agent also asks {name} for {what}, which the model you chose does not replace. Set {asks.variables[0]}"
            access.say(text)
            return await refuse(send, 403, text)
        if provider in PROVIDERS:
            address = address_of(provider)
        else:
            address = (os.environ.get(f"DOCK_{provider.upper()}_URL") or swaps.ANSWERS[provider].base).rstrip("/")
        for end in ("/openai/v1", "/v1"):  # some libraries say it too
            if address.endswith(end) and path.startswith(f"{end}/"):
                path = path.removeprefix(end)
        await self._pass_on(access, scope, path, body, send, Way(name, address, key, asks.header))

    async def _translated(self, access: Swapped, to: swaps.Target, body: bytes, send) -> None:
        """A chat request to the provider that answers."""
        answers, value = to.answers, parsed(body)
        if not isinstance(value, dict):
            return await refuse(send, 400, "This request cannot be read")
        key = access.value_of(answers.variable) if answers.variable else "none"
        if not key:
            return await refuse(send, 403, f"{to} needs {answers.variable}")
        if to.provider in ("deepseek", "gemini"):
            value = access.thoughts.put_back(value)
        collect = ThoughtCollector(access.thoughts) if to.provider in ("deepseek", "gemini") else None
        scope = {"method": "POST", "headers": [(b"content-type", b"application/json")], "query_string": b""}
        await self._pass_on(access, scope, "/chat/completions", json.dumps(swaps.fitted(value, to)).encode(), send, Way(answers.name, answers.address(to.provider), key), collect)

    async def _translate(self, access: Swapped, to: swaps.Target, form: str, path: str, value: dict, send) -> None:
        """Through LiteLLM, which asks us with a token for this request only."""
        translator, token = self.translator, f"dock-{secrets.token_urlsafe(32)}"
        if not translator.installed:
            access.say("Installing LiteLLM, which translates between model providers. This is done once", fine=True)
        begun = False
        try:
            address = await translator.ready()
        except (NoTranslator, OSError) as problem:
            access.say(str(problem))
            return await refuse(send, 502, str(problem))
        stream = value.get("stream") is True or path.endswith(":streamGenerateContent")
        wanted = {"form": form, "stream": stream, "model": to.model, "body": value, "to": {"address": f"http://127.0.0.1:{self.port}", "token": token}}
        self.inner[token] = (access, to)
        translator.open += 1
        try:
            async with self.client.stream("POST", address, headers={"authorization": f"Bearer {translator.token}"}, content=json.dumps(wanted).encode()) as answer:
                begun = True
                await send({"type": "http.response.start", "status": answer.status_code, "headers": [(b"content-type", answer.headers.get("content-type", "application/json").encode())]})
                async for piece in answer.aiter_bytes():
                    await send({"type": "http.response.body", "body": piece, "more_body": True})
                await send({"type": "http.response.body", "body": b""})
        except httpx.HTTPError as error:
            log.warning("The translation failed: %s", type(error).__name__)
            if not begun:
                await refuse(send, 502, "The translation between model providers failed; see the service log")
        finally:
            translator.open -= 1
            translator.used = time.monotonic()
            del self.inner[token]

    # ---------- to a provider ----------

    async def _pass_on(self, access: Access, scope, path: str, body: bytes, send, way: Way | None = None, collect: ThoughtCollector | None = None) -> None:
        way = way or Way(access.provider.name, access.address, access.key, access.provider.header)
        name = way.name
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
        key = way.key if way.header != "Authorization" else f"Bearer {way.key}"
        headers += [(way.header.encode(), key.encode()), (b"accept-encoding", b"identity")]
        address = way.address + path + (f"?{query}" if (query := scope["query_string"].decode("latin-1")) else "")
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
                        whole = whole.replace(way.key.encode(), b"***") if way.key else whole
                    else:
                        body_val = parsed(whole)
                        asked.tokens = tokens_in(body_val)
                        if collect is not None:
                            collect.take_message(body_val)
                    settle()
                    await send(start)
                    await send({"type": "http.response.body", "body": whole})
                    return
                begun = True
                await send(start)
                pieces = events(answer.aiter_bytes()) if "event-stream" in kind else answer.aiter_bytes()
                async for piece in pieces:
                    received += len(piece)
                    if "event-stream" in kind and (b"sage" in piece or (collect is not None and (b"reasoning_content" in piece or b"tool_calls" in piece or b"extra_content" in piece))):
                        value = parsed(b"".join(line[5:].strip() for line in piece.splitlines() if line.startswith(b"data:")))
                        if collect is not None:
                            collect.take_chunk(value)
                        if b"sage" in piece and (tokens := tokens_in(value)):
                            asked.tokens = tokens  # Gemini tells the sum so far with each piece
                            if added and value.get("choices") == []:
                                continue  # the agent did not ask for it
                    await send({"type": "http.response.body", "body": piece, "more_body": True})
                if collect is not None:
                    collect.finish()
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
