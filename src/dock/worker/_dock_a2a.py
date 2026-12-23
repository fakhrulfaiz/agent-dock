"""An agent that runs somewhere else: passes messages on to its address, over the Agent2Agent protocol (A2A).

The other side keeps the conversation. Here is only which one it is there, and the task that waits for an answer.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import mimetypes
import os
import re
import sqlite3
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
from a2a.client import ClientConfig, ClientFactory
from a2a.client.client import ClientCallContext
from a2a.types.a2a_pb2 import AgentCard, CancelTaskRequest, GetTaskRequest, Message, Part, Role, SendMessageRequest, Task, TaskState
from google.protobuf.json_format import MessageToDict

import dock_tools
from _dock_card import Problem, base_of, card_of, explained, origin

OVER = {TaskState.TASK_STATE_COMPLETED, TaskState.TASK_STATE_FAILED, TaskState.TASK_STATE_CANCELED, TaskState.TASK_STATE_REJECTED, TaskState.TASK_STATE_INPUT_REQUIRED, TaskState.TASK_STATE_AUTH_REQUIRED}
LARGEST = 20 * 1024 * 1024  # of a file that it gives; the service has a limit of its own
SILENT = 600  # seconds without a word before the connection counts as lost
TRIES = 5  # to ask for a task after the connection was lost


def signed(card: AgentCard, token: str) -> dict[str, str]:
    """The header its card asks for; else as most do it."""
    kinds = [(scheme.WhichOneof("scheme"), scheme) for scheme in card.security_schemes.values()]
    if not any(kind == "http_auth_security_scheme" for kind, _ in kinds):
        for kind, scheme in kinds:
            if kind == "api_key_security_scheme" and scheme.api_key_security_scheme.location == "header":
                return {scheme.api_key_security_scheme.name: token}
    return {"Authorization": f"Bearer {token}"}


def text_in(parts) -> str:
    said = []
    for part in parts:
        kind = part.WhichOneof("content")
        if kind == "text":
            said.append(part.text)
        elif kind == "data":
            said.append(json.dumps(MessageToDict(part.data), ensure_ascii=False))
    return "\n\n".join(filter(None, said))


def number(value) -> float | None:
    return value if isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value < math.inf else None


class Answer:
    """What came so far for one message."""

    def __init__(self) -> None:
        self.texts: dict[str, str] = {}  # by artifact
        self.streamed = ""
        self.files: set[str] = set()
        self.words = ""  # of the last status
        self.state, self.task, self.context = None, "", ""
        self.usage: dict | None = None
        self.ask: dict | None = None
        self.steps: dict[str, bool] = {}  # by id: still open
        self.last = ""  # what it was doing, when it only says so in words

    @property
    def reply(self) -> str:
        return "\n\n".join(filter(None, self.texts.values()))


class Adapter:
    async def load(self, config: dict) -> dict:
        self.name, about = config["name"], config["options"]
        self.address, token = base_of(about["url"]), os.environ.get(about["token"] or "", "")
        self.host = urlsplit(self.address).netloc
        self.db = sqlite3.connect(config["checkpoint"], isolation_level=None)
        self.db.execute("CREATE TABLE IF NOT EXISTS talks (context TEXT PRIMARY KEY, there TEXT, task TEXT)")
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(30, read=SILENT), headers={"A2A-Version": "1.0"})
        if token:
            self.http.headers["Authorization"] = f"Bearer {token}"
        async with asyncio.timeout(30):
            card = await card_of(self.http, self.address)
        if token:
            if any(origin(one.url) != origin(self.address) for one in card.supported_interfaces):
                raise Problem(f"The card of this agent sends messages to another address than {self.host}, so the token is not used. Write that address in url")
            del self.http.headers["Authorization"]
            self.http.headers.update(signed(card, token))
        try:
            self.client = ClientFactory(ClientConfig(httpx_client=self.http, supported_protocol_bindings=["JSONRPC", "HTTP+JSON"])).create(card)
        except ValueError as error:
            raise Problem(f"{self.host} only speaks in a way that agent-dock does not know. It needs JSON-RPC or HTTP+JSON") from error
        return {
            "input": "message", "output": "the reply", "inputs": ["message"], "outputs": ["text"],
            "abilities": ["stream", "steps", "ask", "keeps", "shared", "usage"],
        }

    async def run(self, request: dict, emit) -> None:
        context, answer = request["context"], Answer()
        there, waiting = self.db.execute("SELECT there, task FROM talks WHERE context=?", (context,)).fetchone() or ("", "")
        message = Message(message_id=f"dock-{uuid.uuid4()}", role=Role.ROLE_USER, context_id=there or "", task_id=waiting if request.get("resume") and waiting else "")
        earlier = [f"Earlier in this conversation:\n{request['history']}"] if request.get("history") and not there else []
        message.parts.append(Part(text="\n\n".join([*earlier, *(m["text"] for m in request["messages"])])))
        for file in dock_tools.files():
            message.parts.append(Part(raw=await asyncio.to_thread(Path(file["path"]).read_bytes), filename=file["name"], media_type=file["type"]))
        try:
            await self.follow(message, answer, emit)
        except asyncio.CancelledError:
            if answer.task:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(self.client.cancel_task(CancelTaskRequest(id=answer.task)), 3)
            raise
        finally:
            if answer.context:
                waits = answer.task if answer.state == TaskState.TASK_STATE_INPUT_REQUIRED else ""
                self.db.execute("INSERT INTO talks VALUES (?,?,?) ON CONFLICT (context) DO UPDATE SET there=excluded.there, task=excluded.task", (context, answer.context, waits))
        self.end(answer, emit)

    async def follow(self, message: Message, answer: Answer, emit) -> None:
        try:
            async for event in self.client.send_message(SendMessageRequest(message=message)):
                await self.take(event, answer, emit)
        except (Exception, TimeoutError) as error:
            if not answer.task or answer.state in OVER:
                raise Problem(explained(error, self.host)) from error
        failed = 0
        while answer.state is not None and answer.state not in OVER:  # it works on without us, or the connection was lost
            await asyncio.sleep(1)
            try:
                task = await self.client.get_task(GetTaskRequest(id=answer.task), context=ClientCallContext(timeout=30))
                failed = 0
            except Exception as error:
                if (failed := failed + 1) >= TRIES:
                    raise Problem(explained(error, self.host)) from error
                continue
            await self.whole(task, answer, emit)

    async def take(self, event, answer: Answer, emit) -> None:
        kind = event.WhichOneof("payload")
        if kind == "message":  # an answer without a task
            answer.context, answer.state = event.message.context_id or answer.context, TaskState.TASK_STATE_COMPLETED
            await self.parts("message", event.message.parts, False, answer, emit)
        elif kind == "task":
            await self.whole(event.task, answer, emit)
        elif kind == "status_update":
            one = event.status_update
            self.known(one.task_id, one.context_id, answer)
            self.told(one.status, MessageToDict(one.metadata), answer, emit)
        elif kind == "artifact_update":
            one = event.artifact_update
            self.known(one.task_id, one.context_id, answer)
            await self.parts(one.artifact.artifact_id, one.artifact.parts, one.append, answer, emit)

    @staticmethod
    def known(task: str, context: str, answer: Answer) -> None:
        answer.task, answer.context = task or answer.task, context or answer.context
        answer.state = answer.state or TaskState.TASK_STATE_SUBMITTED

    async def whole(self, task: Task, answer: Answer, emit) -> None:
        self.known(task.id, task.context_id, answer)
        for artifact in task.artifacts:
            await self.parts(artifact.artifact_id, artifact.parts, False, answer, emit)
        self.told(task.status, MessageToDict(task.metadata), answer, emit)

    def told(self, status, about: dict, answer: Answer, emit) -> None:
        answer.state = status.state or answer.state
        answer.words = text_in(status.message.parts)
        node = about.get("node")
        if isinstance(node, dict) and isinstance(node.get("id"), str):  # another agent-dock says what it does
            self.step(node, "step" in about, answer, emit)
        elif status.state == TaskState.TASK_STATE_WORKING and answer.words and answer.words != answer.last:
            answer.last = answer.words
            for key in [key for key, still in answer.steps.items() if still]:
                answer.steps[key] = False
                emit({"type": "node", "id": key, "state": "done"})
            key = f"step-{len(answer.steps) + 1}"
            answer.steps[key] = True
            emit({"type": "step", "node": " ".join(answer.words.split())[:200], "id": key, "path": key, "state": "running"})
        if isinstance(used := about.get("usage"), dict):
            answer.usage = {name: int(number(used.get(name)) or 0) for name in ("input_tokens", "output_tokens", "cached_tokens")}
        if isinstance(cost := (about.get("spent") or {}).get("cost") if isinstance(about.get("spent"), dict) else None, dict):
            if number(cost.get("amount")) is not None and isinstance(cost.get("currency"), str) and 0 < len(cost["currency"]) <= 20:
                emit({"type": "spent", "cost": {"amount": cost["amount"], "currency": cost["currency"]}, "context": None})
        if isinstance(ask := about.get("ask"), dict) and isinstance(ask.get("text"), str) and isinstance(ask.get("choices"), list):
            choices = [{"name": c["name"], "kind": ""} for c in ask["choices"] if isinstance(c, dict) and isinstance(c.get("name"), str)]
            answer.ask = {"text": ask["text"], "choices": choices, "step": None}

    @staticmethod
    def step(node: dict, shown: bool, answer: Answer, emit) -> None:
        key, state = f"there-{node['id']}", node.get("state")
        if state == "running" and key not in answer.steps:
            answer.steps[key] = True
            name = str(node.get("name") or "Working")[:200]
            parent = {"parent": f"there-{node['parent']}"} if isinstance(node.get("parent"), str) else {}
            emit({"type": "step" if shown else "node", "node": name, "id": key, "path": str(node.get("path") or name)[:300], "state": "running", **parent})
        elif state in ("done", "failed", "waiting", "refused") and answer.steps.get(key):
            answer.steps[key] = False
            emit({"type": "node", "id": key, "state": state})

    async def parts(self, key: str, parts, more: bool, answer: Answer, emit) -> None:
        for i, part in enumerate(parts):
            if part.WhichOneof("content") in ("raw", "url"):
                await self.file(f"{key}/{i}/{part.filename}", part, answer, emit)
        text = "".join(p.text for p in parts if p.WhichOneof("content") == "text") if more else text_in(parts)
        if not text:
            return
        before = answer.texts.get(key, "")
        answer.texts[key] = before + text if more else text
        # What was said cannot be taken back, so only what is new is passed on. The whole reply comes at the end.
        new = text if more else text[len(before):] if text.startswith(before) else ""
        if new:
            new = new if before or not answer.streamed else f"\n\n{new}"
            answer.streamed += new
            emit({"type": "token", "text": new})

    async def file(self, key: str, part, answer: Answer, emit) -> None:
        if key in answer.files:
            return
        answer.files.add(key)
        kind = part.WhichOneof("content")
        name = part.filename or (Path(urlsplit(part.url).path).name if kind == "url" else "") or f"file{mimetypes.guess_extension(part.media_type or '') or ''}"
        if kind == "url" and origin(where := urljoin(f"{self.address}/", part.url)) != origin(self.address):
            # Nobody asked us to open other addresses, so the person gets the link.
            answer.texts[key] = f"[{re.sub(r'[\[\]]', '', name)}]({part.url})" if urlsplit(part.url).scheme in ("http", "https") else name
            return
        data = part.raw if kind == "raw" else await self.fetched(where)
        with tempfile.TemporaryDirectory() as folder:
            place = Path(folder) / "file"
            await asyncio.to_thread(place.write_bytes, data)
            await dock_tools.give_file(place, name)

    async def fetched(self, address: str) -> bytes:
        data = b""
        try:
            async with self.http.stream("GET", address) as response:
                response.raise_for_status()
                async for piece in response.aiter_bytes():
                    data += piece
                    if len(data) > LARGEST:
                        raise Problem(f"{self.name} gave a file that is too large")
        except httpx.HTTPError as error:
            raise Problem(f"{self.name} gave a file that could not be fetched") from error
        return data

    def end(self, answer: Answer, emit) -> None:
        state = answer.state
        if state == TaskState.TASK_STATE_INPUT_REQUIRED:
            question = answer.words or answer.reply or f"{self.name} needs an answer"
            return emit({"type": "interrupt", "question": question, "usage": answer.usage, **({"ask": answer.ask} if answer.ask else {})})
        if state in (TaskState.TASK_STATE_FAILED, TaskState.TASK_STATE_REJECTED):
            raise Problem(answer.words or f"{self.name} failed and did not say why")
        if state == TaskState.TASK_STATE_CANCELED:
            raise Problem(f"{self.name} was stopped where it runs")
        if state == TaskState.TASK_STATE_AUTH_REQUIRED:
            raise Problem(f"{self.name} needs somebody to sign in where it runs{f': {answer.words}' if answer.words else ''}")
        if state is None:
            raise Problem(f"{self.host} closed the connection without an answer")
        for key in [key for key, still in answer.steps.items() if still]:
            emit({"type": "node", "id": key, "state": "done"})
        emit({"type": "done", "reply": answer.reply or answer.words, "streamed": answer.streamed, "usage": answer.usage})
