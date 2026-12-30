"""Ways in for apps, beside A2A: a plain JSON call and AG-UI 1.0. See docs/use-from-your-app.md and docs/design/ways.md.

Both send the message through the same handler as A2A, so waiting, stopping and repeated messages work alike. A `Talk` reads its events to the end, also when
the app that asked is gone. What leaves here is named one by one: the reply, the names of steps, questions, tokens, and what `shows` in agent.yaml names. Never what steps did or prompts.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from urllib.parse import urlsplit

from a2a.server.context import ServerCallContext
from a2a.types import CancelTaskRequest, Message, Part, Role, SendMessageRequest, Task, TaskArtifactUpdateEvent, TaskState, TaskStatusUpdateEvent
from a2a.utils.errors import TaskNotCancelableError, TaskNotFoundError
from google.protobuf.json_format import MessageToDict
from sse_starlette.sse import EventSourceResponse
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from dock import attachments, forms, pages, wrote
from dock.agents import Agent
from dock.executor import BUSY, MAX_ID
from dock.past import SOURCE, came_from
from dock.tells import Tells

log = logging.getLogger("dock")

GUEST_BODY = 256 * 1024  # bytes a visitor of a shared chat may send to an agent that takes no files
NO_ANSWER = "No answer came. Try again"  # for them, as the real reason can name files and accounts

SOON = 10  # seconds a message that is to be stopped may take to begin
ENDS = {TaskState.TASK_STATE_COMPLETED: "completed", TaskState.TASK_STATE_INPUT_REQUIRED: "input_required", TaskState.TASK_STATE_FAILED: "failed",
        TaskState.TASK_STATE_REJECTED: "busy", TaskState.TASK_STATE_CANCELED: "cancelled"}
STATUS = {"completed": 200, "input_required": 200, "running": 202, "busy": 409, "failed": 502, "cancelled": 200}


class Wrong(Exception):
    """The request cannot be taken."""

    def __init__(self, text: str, status: int = 422) -> None:
        super().__init__(text)
        self.status = status


async def read_body(request: Request, most: int) -> bytes:
    """All of it, but not more than `most`. Whoever reads the request later gets the same."""
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > most:
            raise Wrong("The request is too large", 413)
    request._body = bytes(data)
    return request._body


class Talk:
    """One message and what becomes of it. Anybody may read along, from the beginning."""

    def __init__(self, conversation: str, message: str) -> None:
        self.conversation, self.message = conversation, message
        self.events: list[dict] = []
        self.more = asyncio.Condition()
        self.open: dict[str, str] = {}  # steps, by id
        self.task: asyncio.Task | None = None

    @property
    def over(self) -> bool:
        return bool(self.events) and self.events[-1]["type"] == "end"

    async def add(self, event: dict) -> None:
        async with self.more:
            self.events.append(event)
            self.more.notify_all()

    async def read(self) -> AsyncIterator[dict]:
        at = 0
        while True:
            async with self.more:
                await self.more.wait_for(lambda: len(self.events) > at)
            while at < len(self.events):
                yield self.events[at]
                at += 1
            if self.over:
                return

    async def end(self) -> dict:
        async with self.more:
            await self.more.wait_for(lambda: self.over)
        return self.events[-1]

    async def take(self, event) -> None:
        """An event of A2A, as an app may see it."""
        if isinstance(event, TaskArtifactUpdateEvent) and "file" in event.metadata:
            await self.add({"type": "file", "file": {**whole(MessageToDict(event.metadata)["file"]), "url": event.artifact.parts[0].url}})
            return
        if isinstance(event, TaskArtifactUpdateEvent):
            text = "".join(part.text for part in event.artifact.parts)
            if text or not event.append:
                await self.add({"type": "text", "text": text, "append": event.append})
            return
        if isinstance(event, Task):
            state, metadata, text = event.status.state, {}, ""
        elif isinstance(event, TaskStatusUpdateEvent):
            state, metadata = event.status.state, MessageToDict(event.metadata)
            text = "".join(part.text for part in event.status.message.parts)
        else:
            return
        if (step := metadata.get("node")) and not step.get("parent"):
            if step["state"] == "running":
                self.open[step["id"]] = step.get("name", "")
                await self.add({"type": "step", "id": step["id"], "name": step.get("name", ""), "state": "running"})
            elif (name := self.open.pop(step["id"], None)) is not None:
                await self.add({"type": "step", "id": step["id"], "name": name, "state": step["state"]})
        if "state" in metadata:
            await self.add({"type": "state", "values": whole(metadata["state"])})
        if thought := metadata.get("thought"):
            await self.add({"type": "thought", "text": thought})
        if tool := metadata.get("tool"):
            await self.add({"type": "tool", **whole(tool)})
        if state in ENDS and isinstance(event, TaskStatusUpdateEvent):
            await self.add({"type": "end", "state": ENDS[state], "text": text, "ask": metadata.get("ask"), "usage": metadata.get("usage")})


class Ways:
    def __init__(self, agent_of: Callable[[Request], Agent | None], host: Callable[[Agent], Awaitable], tells: Tells, largest: int) -> None:
        self.agent_of, self.host = agent_of, host
        self.tells = tells  # to the apps that want to know when a message is done
        self.largest = largest  # bytes of one file
        self.talks: dict[tuple[str, str, str], Talk] = {}
        self.telling: set[asyncio.Task] = set()

    async def close(self) -> None:
        tasks = [*self.telling, *(talk.task for talk in self.talks.values())]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # ---------- what every way needs ----------

    def route(self, handler):
        async def run(request: Request):
            agent = self.agent_of(request)
            if agent is None:
                return JSONResponse({"error": "no such agent"}, 404)
            try:
                if request.scope.get("guest") and not agent.accepts and request.method == "POST":
                    await read_body(request, GUEST_BODY)
                return await handler(request, agent, await self.host(agent))
            except Wrong as problem:
                return JSONResponse({"error": str(problem)}, problem.status)

        return run

    async def body(self, request: Request) -> dict:
        try:
            value = json.loads(await read_body(request, attachments.body_limit(self.largest)))
        except ValueError:
            value = None
        if not isinstance(value, dict):
            raise Wrong("Send a JSON object", 400)
        return value

    @staticmethod
    def text(value, name: str, optional: bool = True) -> str | None:
        if value is None and optional:
            return None
        if not isinstance(value, str) or not value or len(value) > MAX_ID:
            raise Wrong(f"{name} must be a text of at most {MAX_ID} characters")
        return value

    @staticmethod
    def own(request: Request, entry, conversation: str, begin: bool = False) -> None:
        """An app has only the conversations that it began."""
        if not entry.ledger.belongs(conversation, request.scope.get("app_id"), begin):
            raise Wrong("There is no such conversation" if not begin else "This conversation belongs to somebody else. Use another id", 404 if not begin else 403)

    def talk(self, agent: Agent, entry, conversation: str, message: str, text: str, model: str | None, history: str | None = None, inside: dict | None = None,
             files: list[dict] = ()) -> Talk:
        """Sends a message, or joins it when it is on its way already. `inside` is for the executor, and never comes from a client."""
        key = (agent.id, conversation, message)
        if (talk := self.talks.get(key)) is not None:
            return talk
        talk = self.talks[key] = Talk(conversation, message)
        sent = Message(message_id=message, context_id=conversation, role=Role.ROLE_USER, parts=[Part(text=text), *(Part(raw=f["data"], filename=f["name"], media_type=f["type"]) for f in files)])
        sent.metadata.update({name: value for name, value in (("model", model), ("history", history)) if value})

        async def work() -> None:
            try:
                async for event in entry.handler.on_message_send_stream(SendMessageRequest(message=sent), ServerCallContext(state=dict(inside or {}))):
                    await talk.take(event)
            except Exception as error:
                log.exception("A message to %s failed", agent.id)
                await talk.add({"type": "end", "state": "failed", "text": getattr(error, "message", None) or "agent-dock could not run this message", "ask": None, "usage": None})
            finally:
                if not talk.over:
                    await talk.add({"type": "end", "state": "failed", "text": "The message was cut off", "ask": None, "usage": None})
                self.talks.pop(key, None)

        talk.task = asyncio.create_task(work())
        return talk

    async def stop(self, request: Request, agent: Agent, entry) -> JSONResponse:
        """Stops what a conversation does, or closes its question."""
        conversation = self.text((await self.body(request)).get("conversation"), "conversation", False)
        self.own(request, entry, conversation)
        if not await self.stopped(entry, conversation):
            raise Wrong("Nothing runs in this conversation", 409)
        return JSONResponse({"state": "cancelled"})

    async def stopped(self, entry, conversation: str) -> bool:
        """False when there is nothing to stop. A message that has only just come is stopped as soon as it runs."""
        agent, end = entry.executor.agent_id, asyncio.get_running_loop().time() + SOON
        while True:
            run, known = entry.executor.busy.get(conversation), entry.ledger.context(conversation)
            coming = any(key[:2] == (agent, conversation) and not talk.over for key, talk in self.talks.items())
            task = run.task_id if run else known["waiting_task"] if known else None
            if task is None and not coming:
                return False
            if task is not None:
                try:
                    await entry.handler.on_cancel_task(CancelTaskRequest(id=task), ServerCallContext())
                    return True
                except TaskNotCancelableError:  # it ended at this very moment
                    return False
                except TaskNotFoundError:  # it runs, but was not saved yet
                    if run is None:
                        return False
            if asyncio.get_running_loop().time() > end:
                raise Wrong("It could not be stopped yet. Try again", 503)
            await asyncio.sleep(0.02)

    # ---------- plain JSON ----------

    async def invoke(self, request: Request, agent: Agent, entry) -> JSONResponse:
        body = await self.body(request)
        if extra := set(body) - {"input", "files", "conversation", "id", "model", "wait", "tell"}:
            raise Wrong(f"There is no field {sorted(extra)[0]}. Send input, and if you like files, conversation, id, model, wait and tell")
        conversation = self.text(body.get("conversation"), "conversation") or str(uuid.uuid4())
        message = self.text(body.get("id"), "id") or str(uuid.uuid4())
        given, wait, tell = body.get("input"), body.get("wait"), body.get("tell")
        if wait is not None and (not isinstance(wait, int | float) or isinstance(wait, bool) or wait < 0):
            raise Wrong("wait must be a number of seconds")
        if tell is not None:
            self.may_tell(tell)
        files = self.files(body.get("files"), agent)
        if given is None and files and not agent.takes:
            given = ""
        known = entry.ledger.context(conversation)
        answers = bool(known and known["waiting_task"])
        if not isinstance(given, str):
            if not isinstance(given, dict):
                raise Wrong("input must be a text or an object")
            if not agent.takes or answers:
                raise Wrong(f"{agent.name} takes a text as input" + (", the answer to its question" if answers else ""))
            given = json.dumps(given, ensure_ascii=False)
        if agent.takes and not answers and not agent.problem and entry.ledger.run_of(conversation, message) is None:
            try:
                forms.parsed(agent.takes, given, "input")
            except ValueError as problem:
                raise Wrong(str(problem)) from None
        self.own(request, entry, conversation, begin=True)
        model = self.text(body.get("model"), "model")
        if tell is not None:
            self.tells.promise(agent.id, conversation, message, tell)
        talk = self.talk(agent, entry, conversation, message, given, model, inside=base(request), files=files)
        if tell is not None:
            task = asyncio.create_task(self.told(talk, agent.id))
            self.telling.add(task)
            task.add_done_callback(self.telling.discard)
        try:
            async with asyncio.timeout(wait):
                end = await talk.end()
        except TimeoutError:
            end = {"state": "running"}
        found = {"conversation": conversation, "id": message, **self.outcome(agent, end, talk)}
        return JSONResponse(found, STATUS[found["state"]])

    @staticmethod
    def outcome(agent: Agent, end: dict, talk: Talk | None = None) -> dict:
        """How it ended, for an app. `text` of the end is the question or the problem."""
        state = end["state"]
        found = {"state": state}
        given = [event["file"] for event in talk.events if event["type"] == "file"] if talk else end.get("files")
        if given:
            found["files"] = [{name: file[name] for name in ("name", "type", "size", "url")} for file in given]
        if state == "completed":
            text = end.get("reply", "")
            for event in talk.events if talk else ():
                if event["type"] == "text":
                    text = text + event["text"] if event["append"] else event["text"]
            found["output"] = text
            if agent.returns:
                try:
                    found["output"] = forms.returned(agent, text)
                except ValueError:  # agent.yaml was changed since
                    pass
        elif state == "input_required":
            ask = end.get("ask") or {}
            found |= {"question": ask.get("text") or end["text"], "choices": [choice["name"] for choice in ask.get("choices") or []]}
            if ask.get("page"):
                found["page_tool"] = whole(ask["page"])
        elif state in ("failed", "busy"):
            found["problem"] = end["text"] or BUSY
        if end.get("usage"):
            found["usage"] = {name: int(count) for name, count in end["usage"].items()}
        return found

    async def result(self, request: Request, agent: Agent, entry) -> JSONResponse:
        """What became of the latest message of a conversation, for an app that lost its connection."""
        conversation = request.path_params["conversation"]
        self.own(request, entry, conversation)
        found = self.became(agent, entry, conversation, base(request)[attachments.BASE])
        if request.scope.get("guest") and found["state"] == "failed":
            found["problem"] = NO_ANSWER
        return JSONResponse({"conversation": conversation, **found})

    def became(self, agent: Agent, entry, conversation: str, address: str, message: str | None = None) -> dict:
        """Of the latest message, or of the one that is asked for."""
        runs = entry.ledger.runs_in(conversation) if message is None else [run for run in [entry.ledger.run_for(conversation, message)] if run]
        going = conversation in entry.executor.busy or any(key[:2] == (agent.id, conversation) for key in self.talks)
        if not runs and not going:
            raise Wrong("There is no such conversation", 404)
        run = runs[-1] if runs else None
        if (going and message is None) or run is None or run["status"] == "running":
            busy = entry.executor.busy.get(conversation)
            steps = [step for step in (busy.steps.values() if busy else ()) if not step.get("parent")]
            return {"state": "running", "steps": [{"name": s["name"], "state": s["state"]} for s in steps]}
        given = [{**file, "url": attachments.address(address, agent.id, run["id"], file)} for file in run["files"] if file["by"] == "agent"]
        end = {"files": given, "state": run["status"], "reply": run["output"] or "", "text": run["output"] or "", "ask": run["ask"], "usage": run["usage"]}
        question = {"question_id": run["id"]} if run["status"] == "input_required" else {}  # the interruptId for AG-UI
        return {**self.outcome(agent, end), **question, "steps": [{"name": s["name"], "state": s["state"]} for s in run["steps"] if not s.get("parent")]}

    # ---------- files ----------

    def files(self, given, agent: Agent) -> list[dict]:
        """`files` of a plain JSON call: a list with `name`, `data` in base64, and `type` if you like."""
        if given is None:
            return []
        if not isinstance(given, list) or not all(isinstance(f, dict) and isinstance(f.get("name"), str) and isinstance(f.get("data"), str) and isinstance(f.get("type"), str | None) for f in given):
            raise Wrong("files must be a list, each with a name and with data in base64")
        try:
            files = [attachments.made(f["name"], f.get("type") or "", base64.b64decode(f["data"], validate=True)) for f in given]
            attachments.total(files, self.largest)
            if not agent.problem:
                attachments.check(agent, files)
        except attachments.Refused as problem:
            raise Wrong(str(problem)) from None
        except ValueError:
            raise Wrong("data of a file must be base64") from None
        return files

    async def file(self, request: Request, agent: Agent, entry):
        """A file of a run. It is always sent to be saved, and never as something a browser would open."""
        run, found = request.path_params["run"], None
        if known := entry.ledger.details(run):
            self.own(request, entry, known["context"])
            found = entry.ledger.file(run, request.path_params["file"])
        if found is None or not found[1].is_file() or (found[0]["by"] == wrote.BY and request.scope.get("app_id")):  # those are for the owner
            raise Wrong("There is no such file any more", 404)
        return attachments.download(found[0]["name"], found[0]["type"], found[1])

    # ---------- telling an app ----------

    def may_tell(self, address) -> None:
        try:
            parts = urlsplit(address if isinstance(address, str) else "")
            host = parts.hostname or ""
        except ValueError:
            parts, host = urlsplit(""), ""
        if parts.scheme not in ("http", "https") or not host or parts.username is not None:
            raise Wrong("tell must be an address with http or https")
        if host.lower() not in self.tells.hosts:
            raise Wrong(f"agent-dock may not call {host}. Add it to DOCK_TELL_HOSTS where it is started", 403)

    async def told(self, talk: Talk, agent_id: str) -> None:
        self.tells.done(agent_id, talk.conversation, talk.message, (await talk.end())["state"])

    # ---------- AG-UI ----------

    async def ag_ui(self, request: Request, agent: Agent, entry):
        body = await self.body(request)
        thread, run_id = self.text(body.get("threadId"), "threadId", False), self.text(body.get("runId"), "runId", False)
        messages, resume, extra = body.get("messages") or [], body.get("resume") or [], body.get("forwardedProps") or {}
        if not isinstance(messages, list) or not all(isinstance(m, dict) for m in messages) or not isinstance(resume, list) or not isinstance(extra, dict):
            raise Wrong("messages and resume must be lists, and forwardedProps an object", 400)
        model = None if request.scope.get("guest") else self.text(extra.get("model"), "forwardedProps.model")
        self.own(request, entry, thread, begin=True)
        has = {**base(request, "ag-ui"), pages.OFFERS: {"tools": [tool["name"] for tool in body.get("tools") or [] if isinstance(tool, dict) and isinstance(tool.get("name"), str)], "failed": False, "state": {}}}
        problem, talk, history, left = None, None, None, []
        try:
            has[pages.OFFERS]["state"], misfit = pages.from_page(agent, body.get("state")), None
        except ValueError as error:
            misfit = str(error)
        done = next((m for m in reversed(messages) if m.get("role") == "tool" and m.get("toolCallId") == self.wanted(entry, thread)), None)
        if done is None and messages and not resume and messages[-1].get("role") == "tool":  # the same once more, or too late
            done = messages[-1]
        if done is not None:
            sent = f"answer-{done.get('toolCallId')}"[:MAX_ID]
            if done.get("toolCallId") == self.wanted(entry, thread) or entry.ledger.run_of(thread, sent) or (agent.id, thread, sent) in self.talks:
                has[pages.OFFERS]["failed"] = bool(done.get("error"))
                talk = self.talk(agent, entry, thread, sent, words(done.get("content")) or str(done.get("error") or "Done"), model, inside=has)
            else:
                problem = "The agent does not wait for this tool any more"
            if done is not messages[-1] and talk:  # and the person has written more since
                await talk.end()
                talk = None
        elif self.wanted(entry, thread) and not resume:  # the page went on without doing it
            await self.stopped(entry, thread)
        known = entry.ledger.context(thread)
        open_id = entry.ledger.question_of(thread)
        if talk or problem:
            pass
        elif misfit:
            problem = misfit
        elif resume:
            [answer, *more] = resume
            identity = answer.get("interruptId") if isinstance(answer, dict) else None
            sent = f"answer-{identity}"
            if more or not isinstance(identity, str) or (identity != open_id and entry.ledger.run_of(thread, sent) is None and (agent.id, thread, sent) not in self.talks):
                problem = "This question is no longer open"
            elif answer.get("status") == "cancelled":
                await self.stopped(entry, thread)
            elif (text := answered(answer.get("payload"))) is None:
                problem = "The answer must be a text"
            else:
                talk = self.talk(agent, entry, thread, sent, text, model, inside=has)
        else:
            new = next((m for m in reversed(messages) if m.get("role") == "user"), None)
            text = words(new.get("content")) if new else ""
            files, left = self.sent(new.get("content"), agent) if new else ([], [])
            if left and not agent.takes:  # the agent should not talk as if nothing had been sent
                text = "\n\n".join(filter(None, (text, *(f"(A file did not reach you: {one['name']}. {one['reason']})" for one in left))))
            identity = new.get("id") if new else None
            if not (text or files) or not isinstance(identity, str) or not 0 < len(identity) <= MAX_ID:
                raise Wrong("messages needs a user message with an id and a text", 400)
            repeated = entry.ledger.run_of(thread, identity) is not None or (agent.id, thread, identity) in self.talks
            if open_id and not repeated:
                problem = "Answer the open question first, with resume"
            else:
                if known is None and (before := [m for m in messages if m is not new and m.get("role") in ("user", "assistant") and words(m.get("content"))]):
                    history = "\n".join(f"{'Person' if m['role'] == 'user' else 'Agent'}: {words(m['content'])}" for m in before)
                talk = self.talk(agent, entry, thread, identity, text if agent.takes else text + pages.about(body.get("context")), model, history, inside=has, files=files)
        events = written(agent, entry, talk, problem, thread, run_id, messages, left, bool(request.scope.get("guest")))
        return EventSourceResponse(({"data": json.dumps(event, ensure_ascii=False)} async for event in events), sep="\n", ping=15, headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    def sent(self, content, agent: Agent) -> tuple[list[dict], list[dict]]:
        """The files in a message of AG-UI: parts such as image or document with a source, and the older binary. Then those the agent
        cannot use, with the reason: AG-UI wants the run to go on without them."""
        given, found, left = [], [], []
        for part in content if isinstance(content, list) else []:
            source = part.get("source") if isinstance(part, dict) and part.get("type") != "text" else None
            if isinstance(part, dict) and part.get("type") == "binary":
                source = {"type": "data" if part.get("data") else "url", "value": part.get("data"), "mimeType": part.get("mimeType")}
            if not isinstance(source, dict):
                continue
            kind, about = str(source.get("mimeType") or ""), part.get("metadata") if isinstance(part.get("metadata"), dict) else {}
            name = str(part.get("filename") or about.get("filename") or about.get("name") or f"file-{len(given) + len(left) + 1}{attachments.kinds.guess_extension(kind) or ''}")
            try:
                if source.get("type") != "data":
                    raise Wrong("Send the file itself, not its address")
                one = {"name": name, "type": kind, "data": source.get("value")}
                found = self.files([*given, one], agent)
                given.append(one)
            except Wrong as problem:
                left.append({"name": name, "reason": str(problem)})
        return found, left

    @staticmethod
    def wanted(entry, thread: str) -> str | None:
        """The id of the tool that this page has to carry out now."""
        if not entry.ledger.question_of(thread):
            return None
        return ((entry.ledger.runs_in(thread)[-1]["ask"] or {}).get("page") or {}).get("id")

    def routes(self) -> list[Route]:
        one = "/agents/{agent_id}"
        return [
            Route(f"{one}/invoke", self.route(self.invoke), methods=["POST"]),
            Route(f"{one}/ag-ui", self.route(self.ag_ui), methods=["POST"]),
            Route(f"{one}/stop", self.route(self.stop), methods=["POST"]),
            Route(f"{one}/attachments/{{run}}/{{file}}", self.route(self.file), methods=["GET"]),
            Route(f"{one}/conversations/{{conversation}}/result", self.route(self.result), methods=["GET"]),
        ]


def base(request: Request, way: str = "json") -> dict:
    """What the executor has to know about a request."""
    return {attachments.BASE: str(request.base_url).rstrip("/"), SOURCE: came_from(request, way)}


def whole(value):
    """The values of a message of A2A, which has only one kind of number."""
    if isinstance(value, dict):
        return {key: whole(one) for key, one in value.items()}
    if isinstance(value, list):
        return [whole(one) for one in value]
    return int(value) if isinstance(value, float) and value.is_integer() else value


def words(content) -> str:
    """The text of a message of AG-UI. Parts that are no text are skipped, as its rules say."""
    if isinstance(content, str):
        return content
    parts = content if isinstance(content, list) else []
    return "\n".join(p["text"] for p in parts if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str))


def answered(payload) -> str | None:
    """An answer, as apps send it: a text, yes or no, or one of these in an object."""
    if isinstance(payload, dict):
        payload = next((payload[name] for name in ("answer", "approved") if name in payload), None)
    if isinstance(payload, bool):
        return "yes" if payload else "no"
    return payload if isinstance(payload, str) and payload.strip() else None


async def written(agent: Agent, entry, talk: Talk | None, problem: str | None, thread: str, run_id: str, messages: list[dict], left: list[dict], guest: bool = False) -> AsyncIterator[dict]:
    """The events of AG-UI 1.0 for one run."""
    reply, said, writing, steps, thinking = str(uuid.uuid4()), "", False, {}, None
    calls: dict[str, list[dict]] = {}  # the messages that uses of tools add to the conversation

    def event(kind: str, **more) -> dict:
        return {"type": kind, "timestamp": int(datetime.now(UTC).timestamp() * 1000), **more}

    yield event("RUN_STARTED", threadId=thread, runId=run_id, protocolVersion="1.0")
    if problem:
        yield event("RUN_ERROR", message=problem)
        return
    for one in left:
        yield event("CUSTOM", name="file_left_out", value=one)
    if talk is None:  # the question was closed without an answer
        yield event("RUN_FINISHED", threadId=thread, runId=run_id, outcome={"type": "cancelled"})
        return
    def begun(call: dict) -> list[dict]:
        given = json.dumps(call.get("arguments") or {}, ensure_ascii=False)
        calls[call["id"]] = [{"id": call["id"], "role": "assistant", "toolCalls": [{"id": call["id"], "type": "function", "function": {"name": call["name"], "arguments": given}}]}]
        return [event("TOOL_CALL_START", toolCallId=call["id"], toolCallName=call["name"]), event("TOOL_CALL_ARGS", toolCallId=call["id"], delta=given),
                event("TOOL_CALL_END", toolCallId=call["id"])]

    def thought() -> list[dict]:
        return [event("REASONING_MESSAGE_END", messageId=thinking), event("REASONING_END", messageId=thinking)]

    async for one in talk.read():
        if thinking and one["type"] not in ("thought", "state", "file"):
            for more in thought():
                yield more
            thinking = None
        if one["type"] == "thought":
            if writing:  # what comes after it is a message of its own
                writing = False
                yield event("TEXT_MESSAGE_END", messageId=reply)
                reply = str(uuid.uuid4())
            if not thinking:
                thinking = str(uuid.uuid4())
                yield event("REASONING_START", messageId=thinking)
                yield event("REASONING_MESSAGE_START", messageId=thinking, role="reasoning")
            yield event("REASONING_MESSAGE_CONTENT", messageId=thinking, delta=one["text"])
        elif one["type"] == "step":  # a name may be open only once, and several nodes can share one
            name = one["name"] or "Step"
            before = steps.get(name, 0)
            steps[name] = before + (1 if one["state"] == "running" else -1)
            if one["state"] == "running" and not before:
                yield event("STEP_STARTED", stepName=name)
            elif one["state"] != "running" and before == 1:
                yield event("STEP_FINISHED", stepName=name)
        elif one["type"] == "file":
            yield event("CUSTOM", name="file", value={name: one["file"][name] for name in ("name", "type", "size", "url")})
        elif one["type"] == "state":
            yield event("STATE_SNAPSHOT", snapshot=one["values"])
        elif one["type"] == "tool":
            if one["id"] not in calls and "name" in one:
                if writing:  # what comes after it is a message of its own
                    writing = False
                    yield event("TEXT_MESSAGE_END", messageId=reply)
                    reply = str(uuid.uuid4())
                for more in begun(one):
                    yield more
            if "result" in one and len(calls.get(one["id"], ())) == 1:
                answer = {"id": str(uuid.uuid4()), "role": "tool", "toolCallId": one["id"], "content": one["result"]}
                calls[one["id"]].append(answer)
                yield event("TOOL_CALL_RESULT", messageId=answer["id"], toolCallId=one["id"], content=one["result"], role="tool")
        elif one["type"] == "text" and (one["append"] or not said):
            if not one["text"]:
                continue
            if not writing:
                writing = True
                yield event("TEXT_MESSAGE_START", messageId=reply, role="assistant")
            said += one["text"]
            yield event("TEXT_MESSAGE_CONTENT", messageId=reply, delta=one["text"])
        elif one["type"] == "text":  # the reply is another one than what came in pieces
            said = one["text"]
            if writing:
                writing = False
                yield event("TEXT_MESSAGE_END", messageId=reply)
            yield event("MESSAGES_SNAPSHOT", messages=[*messages, *(m for made in calls.values() for m in made), {"id": reply, "role": "assistant", "content": said}])
    if writing:
        yield event("TEXT_MESSAGE_END", messageId=reply)
    for name, count in steps.items():
        if count > 0:
            yield event("STEP_FINISHED", stepName=name)
    found = Ways.outcome(agent, one, talk)
    usage = {"usage": [{"inputTokens": u["input_tokens"], "outputTokens": u["output_tokens"], "totalTokens": u["input_tokens"] + u["output_tokens"],
                        **({"cachedInputTokens": u["cached_tokens"]} if "cached_tokens" in u else {})}]} if (u := found.get("usage")) else {}
    if one["state"] in ("failed", "busy"):
        yield event("RUN_ERROR", message=NO_ANSWER if guest and one["state"] == "failed" else found["problem"], **usage)
        return
    more = {}
    if one["state"] == "input_required" and "page_tool" in found:
        for made in begun(found["page_tool"]):
            yield made
        outcome = {"type": "success", "pendingToolCallIds": [found["page_tool"]["id"]]}
    elif one["state"] == "input_required":
        choices = found["choices"]
        interrupt = {"id": entry.ledger.question_of(thread) or "", "reason": "input_required", "message": found["question"],
                     "responseSchema": {"type": "string", **({"enum": choices} if choices else {})}}
        outcome = {"type": "interrupt", "interrupts": [interrupt]}
    elif one["state"] == "cancelled":
        outcome = {"type": "cancelled"}
    else:
        outcome, more = {"type": "success"}, {"result": found["output"]} if agent.returns else {}
    yield event("RUN_FINISHED", threadId=thread, runId=run_id, outcome=outcome, **more, **usage)
