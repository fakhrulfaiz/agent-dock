"""The A2A side of one agent: turns requests into runs and runs into A2A events."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.context import ServerCallContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.types import (
    Artifact,
    Message,
    Part,
    Role,
    Task,
    TaskArtifactUpdateEvent,
    TaskState,
    TaskStatus,
    TaskStatusUpdateEvent,
)
from a2a.utils.errors import UnsupportedOperationError
from google.protobuf.json_format import MessageToDict, ParseDict
from google.protobuf.struct_pb2 import Value

from dock import attachments, forms, tracing, wrote
from dock.agents import Agent, load_agent
from dock.checks import Checking
from dock.config import Settings
from dock.ledger import Ledger
from dock.limits import cost_of, too_long
from dock.pages import OFFERS, PAGE, to_page
from dock.past import SOURCE
from dock.process import AgentError, Pool, Worker
from dock.team import ATTENDED, CALLER, CHAIN, TEAM, Below, Team, files_of, identity, message_of, with_given

log = logging.getLogger("dock")

BUSY = "This conversation is busy with an earlier message"
UNFINISHED = "The earlier message was already received and its run did not finish"
MAX_ID = 512
MAX_STEPS = 500  # kept of one run
MAX_SHOWN = 4000  # characters of what a tool would get, in a question
MAX_KEPT = 20_000  # characters of what went in or out of one step
MAX_WORK = 1_000_000  # characters kept of what the steps of one run did
MAX_PAUSED = 1000  # conversations whose check waits for the answer of a person


ENDING: set[asyncio.Task] = set()  # what is being stopped, so that it is not forgotten meanwhile
CHOICES = [
    {"name": "Allow once", "kind": "allow_once"},
    {"name": "Allow in this conversation", "kind": "allow_always"},
    {"name": "Do not allow", "kind": "reject_once"},
]


SITE_CHOICES = [{"name": "Allow", "kind": "allow_once"}, {"name": "Do not allow", "kind": "reject_once"}]  # of the fence


def site_chosen(answer: str) -> bool | None:
    answer = " ".join(answer.split()).casefold().rstrip(".!")
    return True if answer in ("1", "allow", "yes") else False if answer in ("2", "do not allow", "no") else None


def chosen(answer: str) -> str | None:
    """The kind of choice an answer names: its number, its name, or a plain yes or no. None when that is not clear."""
    answer = " ".join(answer.split()).casefold().rstrip(".!")
    for number, choice in enumerate(CHOICES, 1):
        if answer in (str(number), choice["name"].casefold()):
            return choice["kind"]
    return {"yes": "allow_once", "no": "reject_once"}.get(answer)


class Work:
    """A run in the agent's process. It goes on while a person is asked about a tool, over several messages."""

    def __init__(self, run_id: str, events: asyncio.Queue, message: str) -> None:
        self.id, self.events, self.message = run_id, events, message
        self.run = run_id  # it stays the same when a check asks for another answer, which has an id of its own in the process
        self.checking: Checking | None = None
        self.sent: list[dict] = []  # the files of its message, as the process gets them
        self.earlier: list[dict] = []  # what was said before in its conversation, when that is kept here
        self.asks: list[dict] = []  # tools it wants to use, that a person has to allow
        self.calls: set[asyncio.Task] = set()  # tools it is using
        self.said = ""  # all of the reply so far
        self.files: list[dict] = []  # that came with the message or that it gave, each with its `path`
        self.told = 0  # how much of that was in the replies to earlier messages
        self.cost: dict | None = None  # what it cost in earlier messages
        self.steps: list[dict] = []  # still open when it stopped to ask
        self.chain: tuple[str, ...] = ()  # the agents that wait for it
        self.below: dict[str, Below] = {}  # other agents it asked, by the id of the call
        self.team: Team | None = None
        self.context = ""  # its conversation
        self.attended = False  # a person is there
        self.folder: wrote.Look | None = None  # its folder before it began, to see what its code writes there
        self.trace = run_id  # the run of a person or an app that all this belongs to
        self.shows: tuple[str, ...] = ()  # tools whose details a page may see
        self.ending: set[asyncio.Task] = set()

    def end(self) -> None:
        for call in self.calls:
            call.cancel()
        for ask in self.asks:
            if ask.get("type") == "site" and not ask["answered"].done():
                ask["answered"].set_result(False)
        for key in list(self.below):
            self.leave(key)

    def leave(self, key: str) -> None:
        """Nobody waits for the answer of another agent any more."""
        if below := self.below.pop(key, None):
            task = asyncio.create_task(self.team.stop(below))
            self.ending.add(task)
            ENDING.add(task)
            task.add_done_callback(ENDING.discard)

    async def ended(self) -> None:
        """Ends it, and waits for the other agents it asked."""
        self.end()
        if self.ending:
            for problem in await asyncio.gather(*self.ending, return_exceptions=True):
                if isinstance(problem, Exception):
                    log.error("An agent that was asked could not be stopped", exc_info=problem)


class Run:
    def __init__(self, task_id: str, context_id: str) -> None:
        self.id = str(uuid.uuid4())
        self.task_id = task_id
        self.context_id = context_id
        self.worker = None
        self.accepted = False
        self.started = time.time()
        self.step: str | None = None
        self.steps: dict[str, dict] = {}  # by the id of the piece of work
        self.record = False  # whether what goes in and out of them is kept
        self.kept: dict[str, dict] = {}  # that, by step. Apart from the steps, as those are sent to clients
        self.calls = tracing.Calls()  # of models and tools, for the page only
        self.message = ""
        self.files: list[dict] = []  # as dock.attachments keeps them
        self.base = ""  # the address the service was asked under
        self.caller: dict | None = None  # the agent that asked for it
        self.source: tuple[str, str | None] | None = None  # who sent the message, when it was no agent
        self.chain: tuple[str, ...] = ()
        self.page: dict | None = None  # with AG-UI: `tools` that the page has, and whether the last one `failed`
        self.values: dict | None = None  # of the state, as a page has them
        self.attended = False  # a person waits, so the fence may ask
        self.alone = False  # it is known that nobody does, so there is nobody to ask what to do
        self.only = False  # it is one node by itself
        self.blocked: list[str] = []  # what the fence refused
        self.work: Work | None = None
        self.spent: dict | None = None  # what this answer cost so far, when the agent says so
        self.over: list[tuple[dict | None, dict | None]] = []  # tokens and cost of what came to its end: answers, and a judge
        self.closed = False  # the answer under way is among them
        self.cancelled = False
        self.stopping = asyncio.Event()
        self.cancel_sent = asyncio.Event()
        self.released = asyncio.Event()

    @property
    def state(self) -> str:
        return "stopping" if self.cancelled else "running" if self.accepted else "waiting"

    def keep(self, step: str, **kept: str) -> None:
        kept = {k: text if len(text) <= MAX_KEPT else f"{text[:MAX_KEPT]}\n… (the rest was not kept)" for k, text in kept.items()}
        self.kept[step] = self.kept.get(step, {}) | kept

    def note(self, event: dict) -> dict:
        """Takes in the start or the end of a step; returns it as clients see it."""
        now, when = time.time(), event.get("when")
        if isinstance(when, float) and now - 60 < when < now:
            now = when
        if self.record and len(self.steps) < MAX_STEPS and (kept := {k: event[k] for k in ("got", "gave") if event.get(k)}):
            self.keep(event["id"], **kept)
        step, work = self.steps.get(event["id"]), {k: event[k] for k in ("work", "about", "parent", "tries", "at") if event.get(k) or k == "at" and k in event}
        if isinstance(event.get("again"), bool):
            work["again"] = event["again"]
        if event["state"] == "running":
            started = step["started"] if step and step["state"] == "running" else now
            step = {"id": event["id"], "path": event["path"], "name": event["node"], "state": "running", "started": started, **work}
            if len(self.steps) < MAX_STEPS:
                self.steps[event["id"]] = step
            return step
        if step is None:
            return {"id": event["id"], "state": event["state"]}
        step |= {**work, "state": event["state"], "seconds": round(now - step["started"], 3)}
        return step

    def spend(self, event: dict) -> None:
        cost, before = event.get("cost"), self.work.cost if self.work else None
        if cost and before and before["currency"] == cost["currency"]:  # the agent counts from the start of its run
            cost = {**cost, "amount": round(cost["amount"] - before["amount"], 9)}
        self.spent = {"cost": cost, "context": event.get("context")}

    def close(self, usage: dict | None, cost: dict | None) -> None:
        """An answer is there, or a judge has said something."""
        self.over.append((usage, cost))
        self.closed = True
        if self.spent:
            self.spent = {**self.spent, "cost": None}

    def usage(self, now: dict | None = None) -> dict | None:
        """The tokens of all of it. `now`: those of an answer that is not there yet. None when nobody knows a part, rather than a number that is too low."""
        found = [usage for usage, _ in self.over] + ([] if self.closed or self.over and now is None else [now])
        if len(found) < 2 or None in found:
            return found[0] if len(found) == 1 else None
        return {name: sum(one.get(name) or 0 for one in found) for name in dict.fromkeys(name for one in found for name in one)}

    @property
    def whole(self) -> dict | None:
        """The same of what it cost."""
        spent = self.spent or {}
        found = [cost for _, cost in self.over] + ([spent["cost"]] if spent.get("cost") else [])
        if len(found) > 1:
            known = None not in found and len({one["currency"] for one in found}) == 1
            found = [{"amount": round(sum(one["amount"] for one in found), 9), "currency": found[0]["currency"]}] if known else [None]
        cost, context = found[0] if found else None, spent.get("context")
        return {"cost": cost, "context": context} if cost or context else None

    def costs(self) -> dict:
        return {"spent": self.whole} if self.whole else {}

    def spend_rest(self) -> None:
        """What was told and nobody has read yet."""
        while self.work is not None and not self.work.events.empty():
            if (event := self.work.events.get_nowait())["type"] == "spent":
                self.spend(event)

    def end_steps(self, state: str) -> list[dict]:
        """The steps, those still open closed with `state`."""
        for step in self.steps.values():
            if step["state"] == "running":
                step |= {"state": state, "seconds": round(time.time() - step["started"], 3)}
        size, kept = 0, []
        for step in self.steps.values():
            io = self.kept.get(step["id"], {})
            size += len(json.dumps(step.get("work"))) + sum(map(len, io.values()))
            kept.append({**step, **io} if size < MAX_WORK else {k: v for k, v in step.items() if k != "work"})
        return kept


@dataclass
class Question:
    """A question that holds the process of its run, for kinds that wait."""

    task_id: str
    worker: Worker
    text: str
    message: str
    started: float = field(default_factory=time.time)
    timer: asyncio.Task | None = None
    work: Work | None = None  # when it is about a tool, and the run goes on after the answer


class Reply:
    """Publishes the events of one task."""

    def __init__(self, queue: EventQueue, task_id: str, context_id: str) -> None:
        self.queue, self.task_id, self.context_id = queue, task_id, context_id
        self.artifact_id = str(uuid.uuid4())
        self.started = False

    def message(self, text: str) -> Message:
        return Message(
            message_id=str(uuid.uuid4()), role=Role.ROLE_AGENT, parts=[Part(text=text)],
            task_id=self.task_id, context_id=self.context_id,
        )

    async def status(self, state, text: str | None = None, metadata: dict | None = None) -> None:
        status = TaskStatus(state=state)
        status.timestamp.GetCurrentTime()
        if text is not None:
            status.message.CopyFrom(self.message(text))
        event = TaskStatusUpdateEvent(task_id=self.task_id, context_id=self.context_id, status=status)
        if metadata:
            event.metadata.update(metadata)
        await self.queue.enqueue_event(event)

    async def text(self, text: str, *, append: bool, last: bool = False, data: dict | None = None) -> None:
        await self.queue.enqueue_event(
            TaskArtifactUpdateEvent(
                task_id=self.task_id, context_id=self.context_id, append=append, last_chunk=last,
                artifact=Artifact(artifact_id=self.artifact_id, name="reply", parts=[Part(text=text), *([] if data is None else [Part(data=ParseDict(data, Value()))])]),
            )
        )

    async def file(self, entry: dict, address: str, run: str) -> None:
        """A file of the agent, as an artifact of its own. It names where the file is, so that saved tasks stay small."""
        event = TaskArtifactUpdateEvent(
            task_id=self.task_id, context_id=self.context_id, last_chunk=True,
            artifact=Artifact(artifact_id=entry["id"], name=entry["name"], parts=[Part(url=address, filename=entry["name"], media_type=entry["type"])]),
        )
        event.metadata.update({"file": attachments.shown(entry, run)})
        await self.queue.enqueue_event(event)

    async def chunk(self, text: str) -> None:
        await self.text(text, append=self.started)
        self.started = True


def user_messages(message: Message) -> tuple[list[dict], str | None, str | None]:
    """(messages oldest first, history, model) from a request."""
    if any(part.WhichOneof("content") == "url" for part in message.parts):
        raise AgentError("Send the file itself, not its address")
    metadata = MessageToDict(message.metadata)
    batch = metadata.get("messages")
    if batch is None:
        batch = [{"id": message.message_id, "text": "\n\n".join(json.dumps(MessageToDict(p.data), ensure_ascii=False) if p.WhichOneof("content") == "data" else p.text for p in message.parts if p.WhichOneof("content") != "raw")}]
    if not isinstance(batch, list) or not batch or not all(
        isinstance(m, dict) and isinstance(m.get("id"), str) and 0 < len(m["id"]) <= MAX_ID
        and isinstance(m.get("text"), str)
        for m in batch
    ):
        raise AgentError("metadata.messages must be a list of {id, text}")
    unique = list({m["id"]: {"id": m["id"], "text": m["text"]} for m in batch}.values())
    history, model = metadata.get("history"), metadata.get("model")
    if history is not None and not isinstance(history, str):
        raise AgentError("metadata.history must be text")
    if model is not None and not isinstance(model, str):
        raise AgentError("metadata.model must be text")
    return unique, history, model


def again_from(message: Message) -> tuple[str, str, dict | None] | None:
    """(run, step, changes) when a message asks to run the rest of an earlier run again: from that step, or with changes in the state from after it."""
    again = MessageToDict(message.metadata).get("again")
    if again is None:
        return None
    if not isinstance(again, dict) or not all(isinstance(again.get(name), str) for name in ("run", "step")):
        raise AgentError("metadata.again must be {run, step}")
    return again["run"], again["step"], values_of(again.get("state"), "state in metadata.again")


def only_from(message: Message) -> dict | None:
    """The one node that a message asks to run, with what it begins with: values, and the step of an earlier run whose state they are put in."""
    only = MessageToDict(message.metadata).get("only")
    if only is None:
        return None
    begun = only.get("from") if isinstance(only, dict) else None
    if not isinstance(only, dict) or not isinstance(only.get("node"), str) or begun is not None and not (isinstance(begun, dict) and all(isinstance(begun.get(name), str) for name in ("run", "step"))):
        raise AgentError("metadata.only must be {node, state, from: {run, step}}")
    state = only.get("state")
    return {"node": only["node"], "from": begun, "state": values_of(state, "state in metadata.only") if state not in ({}, "{}") else None}


def values_of(given, where: str) -> dict | None:
    """Fields with their values: an object, or its JSON, since the metadata of a message has no whole numbers."""
    if isinstance(given, str):
        try:
            given = json.loads(given)
        except ValueError:
            raise AgentError(f"{where} is no JSON") from None
    if given is not None and (not isinstance(given, dict) or not given):
        raise AgentError(f"{where} must be an object with at least one field")
    return given


def pause_from(message: Message) -> dict[str, list[str]] | None:
    """Before and after which steps a run waits, when a message asks for that."""
    pause = MessageToDict(message.metadata).get("pause")
    if not pause:
        return None
    if not isinstance(pause, dict) or set(pause) - {"before", "after"} or not all(isinstance(names, list) and all(isinstance(one, str) for one in names) for names in pause.values()):
        raise AgentError("metadata.pause must be {before, after}, each a list of steps")
    return {when: names for when, names in pause.items() if names} or None


def settings_from(message: Message) -> dict:
    """How a coding agent does this message: how hard it thinks, and whether it makes a plan first."""
    settings = MessageToDict(message.metadata).get("settings")
    if not settings:
        return {}
    if not isinstance(settings, dict) or set(settings) - {"effort", "plan"} or not isinstance(settings.get("effort", ""), str) or not isinstance(settings.get("plan", False), bool):
        raise AgentError("metadata.settings must be {effort, plan}: a word, and true or false")
    return settings


class DockExecutor(AgentExecutor):
    def __init__(self, agent_id: str, settings: Settings, pool: Pool, ledger: Ledger,
                 on_error: Callable[[str, dict], None], fail_task: Callable[[str, str], Awaitable[None]],
                 load: Callable = load_agent, note: Callable[[Agent], int | None] = lambda agent: None) -> None:
        self.agent_id, self.settings, self.pool, self.ledger = agent_id, settings, pool, ledger
        self.on_error, self.fail_task, self.load, self.note = on_error, fail_task, load, note
        self.path = agent_id  # where its files are fetched, below /agents/
        self.files = ledger.files  # the folder with those of its runs
        self.runs: dict[str, Run] = {}  # task id -> run, those waiting for an earlier one to stop included
        self.busy: dict[str, Run] = {}  # context id -> its one run
        self.questions: dict[str, Question] = {}  # by context id
        self.paused: dict[str, Checking] = {}  # by context id, while the agent waits for the answer to its question
        self.allowed: set[tuple[str, str]] = set()  # (context id, tool) a person allowed for a whole conversation

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        reply = Reply(event_queue, context.task_id, context.context_id)
        # A stream must start with the task.
        if context.current_task is None:
            task = Task(id=context.task_id, context_id=context.context_id, history=[context.message])
            task.status.state = TaskState.TASK_STATE_SUBMITTED
        else:
            task = Task()
            task.CopyFrom(context.current_task)
            task.status.Clear()
            task.status.state = TaskState.TASK_STATE_WORKING
        await event_queue.enqueue_event(task)

        context_id = context.context_id
        run = self.runs[context.task_id] = Run(context.task_id, context_id)
        inside = context.call_context.state
        run.caller, run.chain, run.page, run.base = inside.get(CALLER), inside.get(CHAIN, ()), inside.get(OFFERS), inside.get(attachments.BASE, "")
        run.source = inside.get(SOURCE)
        # Only the chat of our page has a person for sure. An agent that was asked has the one of who asked.
        run.alone = inside.get(ATTENDED) is False
        run.attended = inside[ATTENDED] if ATTENDED in inside else bool(run.source) and run.source[0] == "page"
        try:
            while earlier := self.busy.get(context_id):
                if not earlier.cancelled:
                    await reply.status(TaskState.TASK_STATE_REJECTED, BUSY)
                    return
                await earlier.released.wait()  # it is being stopped
            self.busy[context_id] = run
            if not run.cancelled:
                await self._run(run, context.message, reply, inside.get(attachments.KEY) or [])
        except Exception as error:
            if not isinstance(error, AgentError):
                log.exception("Run of %s failed", self.agent_id)
            if not run.cancelled:
                text = (str(error).splitlines() or [type(error).__name__])[0]
                await self._fail(run, reply, text, getattr(error, "where", None))
        finally:
            self._release(run)
            if run.cancelled:
                # cancel() publishes the end; returning first would close the stream without it.
                await run.cancel_sent.wait()

    # ---------- questions that hold a process ----------

    def _hold(self, run: Run, text: str, work: Work | None = None) -> None:
        if work is None:
            run.worker.forget(run.work.id)
        question = self.questions[run.context_id] = Question(run.task_id, run.worker, text, run.message, work=work)
        question.timer = asyncio.create_task(self._nobody_answers(run.context_id))
        run.worker = None  # not to be released with the run

    async def _nobody_answers(self, context_id: str) -> None:
        await asyncio.sleep(self.settings.answer_seconds)
        await self.close_question(context_id, "Nobody answered")

    def _held(self, context_id: str) -> Question | None:
        """The question this message answers."""
        question = self.questions.pop(context_id, None)
        if question is None:
            return None
        question.timer.cancel()
        if question.worker.alive:
            return question
        self.pool.release(question.worker)
        text = f"{question.worker.agent.name} ended while it waited for an answer. Send a new message"
        self.ledger.close_question(question.task_id, "failed", text)
        raise AgentError(text)

    async def close_question(self, context_id: str, text: str | None) -> None:
        """Ends the process without an answer, so what it asked for does not happen. Without `text` it was stopped."""
        question = self.questions.pop(context_id, None)
        if question is None:
            return
        if question.timer is not asyncio.current_task():
            question.timer.cancel()
        self.ledger.close_question(question.task_id, "failed" if text else "cancelled", text)
        try:
            if question.work is None:
                await question.worker.kill()
            else:  # other conversations may be in the same process
                await question.work.ended()
                await question.worker.cancel(question.work.id)
                question.worker.forget(question.work.id)
        finally:
            self.pool.release(question.worker)
        if text:
            await self.fail_task(question.task_id, text)

    async def stop_question(self, task_id: str) -> None:
        for context_id, question in list(self.questions.items()):
            if question.task_id == task_id:
                await self.close_question(context_id, None)

    async def close_questions(self, text: str) -> None:
        for context_id in list(self.questions):
            await self.close_question(context_id, text)

    def _release(self, run: Run) -> None:
        if run.worker is not None:
            if run.work is not None:
                run.work.end()
                run.worker.forget(run.work.id)
            self.pool.release(run.worker)
            run.worker = None
        if self.busy.get(run.context_id) is run:
            del self.busy[run.context_id]
        if self.runs.get(run.task_id) is run:
            del self.runs[run.task_id]
        run.released.set()

    def _pay(self, run: Run) -> None:
        """What a program said a run cost that did not come to its end."""
        if run.worker and run.worker.access is None and (cost := (run.spent or {}).get("cost")):
            run.worker.agent.budget.count(None, cost=cost)

    async def _fail(self, run: Run, reply: Reply, text: str, where: dict | None = None) -> None:
        if run.accepted:
            self._pay(run)
            self.ledger.finish(run.id, "failed", text, run.usage(run.worker.counted() if run.worker else None), steps=run.end_steps("failed"), where=where, spent=run.whole, calls=run.calls.end("failed"))
        elif run.message:
            self.ledger.refuse(run.id, run.context_id, run.task_id, run.message, text, where, run.caller, run.source)
        log.warning("Message to %s failed: %s", self.agent_id, text)
        if not run.only:  # a person gave it the state, which may lack something
            self.on_error(self.agent_id, {"message": text, "where": where, "run": run.id if run.message else None})
        self._release(run)  # free before the client can see the end
        await reply.status(TaskState.TASK_STATE_FAILED, text, {**({"where": where} if where else {}), **run.costs()} or None)

    async def _run(self, run: Run, message: Message, reply: Reply, files: list[dict] | attachments.Refused) -> None:
        if len(run.context_id) > MAX_ID:
            raise AgentError("contextId is too long")
        messages, history, model = user_messages(message)
        if isinstance(files, attachments.Refused):
            raise AgentError(str(files))
        if files and not messages[-1]["text"].strip():
            messages[-1]["text"] = ", ".join(file["name"] for file in files)
        earlier = {m["id"]: self.ledger.run_of(run.context_id, m["id"]) for m in messages}
        new = [m for m in messages if earlier[m["id"]] is None]
        if not new:
            await self._replay(run, reply, earlier[messages[-1]["id"]])
            return

        origin, first = self._origin(run, again) if (again := again_from(message)) else (None, "")
        if origin:  # what the agent was told is in its state
            new = new[-1:]
            new[0]["text"] = first
        known = self.ledger.context(run.context_id)
        only = only_from(message)
        if only:
            if again:
                raise AgentError("metadata has both again and only. Send one of them")
            if known:
                raise AgentError("Running one node needs a new conversation")
            origin, _ = self._origin(run, (only["from"]["run"], only["from"]["step"], only["state"])) if only["from"] else ({}, "")
            only = {"node": only["node"], "state": only["state"], **({"from": {"context": origin["context"], "step": only["from"]["step"]}} if origin else {})}
            origin = {**origin, "only": only["node"]}
            new = new[-1:]
            new[0]["text"] = f"Only {only['node']}"
        elif known and known["waiting_task"] and (last := self.ledger.runs_in(run.context_id)) and (last[-1]["origin"] or {}).get("only"):
            only, origin = {"node": last[-1]["origin"]["only"]}, last[-1]["origin"]  # it goes on after a question, and still ends after this node
        run.only = only is not None
        run.message = "\n\n".join(m["text"] for m in new)
        agent = self.load(self.settings.agents_dir, self.agent_id)
        if agent is None:
            raise AgentError("This agent no longer exists")
        if agent.problem:
            raise AgentError(agent.problem)
        run.record = agent.record
        if needs := agent.needs():
            raise AgentError(needs)
        if model is not None and not agent.offers(model):
            choices = ", ".join(agent.models) or "none"
            raise AgentError(f"{agent.name} does not offer the model '{model[:100]}' (choices: {choices})")
        agent = agent.choosing(model)

        if not agent.takes and any(part.WhichOneof("content") == "data" for part in message.parts):
            raise AgentError("This agent takes text only")
        if files and origin:
            raise AgentError("Files cannot come with this. The agent still has those of the first message")
        if files and known and known["waiting_task"]:
            raise AgentError("Answer the question first. Files can come with the message after it")
        try:
            attachments.check(agent, files)
        except attachments.Refused as problem:
            raise AgentError(str(problem)) from None
        try:
            data = {} if origin or known and known["waiting_task"] else forms.taken(agent, run.message)
        except ValueError as problem:
            raise AgentError(str(problem)) from None

        most = agent.limits.effective()
        if problem := agent.budget.problem():
            raise AgentError(problem)

        question = self._held(run.context_id)
        told = replace(agent, shows=replace(agent.shows, tools=(*agent.shows.tools, *agent.check.names))) if agent.check and agent.check.names else agent
        run.worker = question.worker if question else await self.pool.acquire(told)
        if question and question.work:
            run.work = question.work
        elif run.cancelled:  # stopped while the agent was starting
            return
        if only and "only" not in run.worker.info["abilities"]:
            raise AgentError(f"{agent.name} cannot run one node alone")
        if again and "again" not in run.worker.info["abilities"]:
            raise AgentError(f"{agent.name} cannot run again from a step")
        if again and again[2] is not None and "fork" not in run.worker.info["abilities"]:
            raise AgentError(f"The state of {agent.name} cannot be changed")
        pause = pause_from(message)
        if pause and "pause" not in run.worker.info["abilities"]:
            raise AgentError(f"{agent.name} cannot pause at a step")
        more = values_of(MessageToDict(message.metadata).get("more"), "metadata.more")
        if more and "more" not in run.worker.info["abilities"]:
            raise AgentError(f"{agent.name} takes only the message")
        settings = settings_from(message)
        if settings and "settings" not in run.worker.info["abilities"]:
            raise AgentError(f"{agent.name} has no such settings")
        if run.alone and "settings" in run.worker.info["abilities"]:
            settings = {**settings, "alone": True}
        version = await asyncio.to_thread(self.note, agent)
        if files:
            run.files = await asyncio.to_thread(attachments.save, self.files / run.id, files, "person")
        self.ledger.accept(run.id, run.context_id, run.task_id, [m["id"] for m in new], run.message, model or agent.model, version, run.caller, run.files, origin, run.source)
        run.accepted = True
        if files:
            log.info("%s gets %s files with %s bytes", self.agent_id, len(files), sum(len(file["data"]) for file in files))
            new[-1]["files"] = [
                attachments.for_process(entry, await run.worker.place(self.files / run.id / entry["stored"]), file["data"]) for entry, file in zip(run.files, files)
            ]
        kept_here = "history" in run.worker.info["abilities"]
        if run.work:
            await self._answered(run, reply, run.message)
        elif kept_here and history and not known:
            self.ledger.remember(run.context_id, "user", f"Earlier in this conversation:\n{history}")
        earlier_said = self.ledger.conversation(run.context_id) if kept_here and not run.work else []
        before = await asyncio.to_thread(wrote.look, agent.code) if run.record and not run.work and not agent.folder else None
        run.work = run.work or Work(run.id, run.worker.run(
            run.id, context=run.context_id, messages=new, model=model or agent.model, attended=run.attended,
            resume=bool(known and known["waiting_task"]), history=None if known else history, **data,
            **({"again": {"context": origin["context"], "step": again[1], **({"state": again[2]} if again[2] is not None else {})}} if again else {}),
            **({"only": only} if only else {}),
            **({"pause": pause} if pause else {}),
            **({"more": more} if more and not origin else {}),
            **({"settings": settings} if settings else {}),
            **({"page": run.page["state"]} if run.page and run.page["state"] and not origin else {}),
            **({"earlier": earlier_said} if kept_here else {}),
        ), run.message)
        work, worker = run.work, run.worker
        paused = self.paused.pop(run.context_id, None)
        if not question:
            work.folder = before
            work.sent, work.earlier = new[-1].get("files") or [], earlier_said
            if known and known["waiting_task"] and paused:
                paused.asked(known["question"] or "", run.message)
            work.checking = paused if known and known["waiting_task"] and paused else None if only else Checking.of(agent, run.message)
        checking = work.checking
        work.attended = worker.attended[work.id] = run.attended
        work.files += [{**entry, "path": self.files / run.id / entry["stored"]} for entry in run.files]
        work.shows = agent.shows.tools
        if not work.chain:
            work.chain, work.team, work.context = (*run.chain, identity(agent)), worker.servers and worker.servers.team, run.context_id
            work.trace = (run.caller or {}).get("trace") or work.id
        until = time.monotonic() + most.minutes * 60 if most.minutes else None

        while True:
            while work.asks and work.asks[0]["id"] in worker.given_up:
                work.leave(work.asks.pop(0)["id"])
            if work.asks and not run.cancelled:
                await self._ask(run, reply)
                return
            try:
                async with asyncio.timeout(until and until - time.monotonic()):
                    await asyncio.sleep(0)  # so that the time also ends while there is always more to read
                    event = await work.events.get()
            except TimeoutError:
                event = await self._stop_late(run, too_long(agent.name, most.minutes))
            if event["type"] == "asks":  # another agent has a question, which is in work.asks
                continue
            if event["type"] == "site":  # the fence asks; what else comes meanwhile waits
                work.asks.append(event)
                continue
            if event["type"] == "fenced":
                await self._fenced(run, reply, event["text"], event.get("fine") is True)
                continue
            if event["type"] == "spent":
                run.spend(event)
                if not run.cancelled:
                    continue
            if run.cancelled:
                await run.cancel_sent.wait()  # the conversation stays busy until the work has stopped
                return
            kind = event["type"]
            if kind in ("done", "interrupt", "error") and work.folder is not None:
                await self._wrote(run, reply, agent)
            if checking:
                checking.note(event)
            if kind == "step":
                run.step = event["node"]
                await reply.status(
                    TaskState.TASK_STATE_WORKING, f"{event['node']}", {"step": event["node"], "node": run.note(event)}
                )
            elif kind == "node":
                await reply.status(TaskState.TASK_STATE_WORKING, metadata={"node": run.note(event)})
            elif kind == "trace":
                if run.record:
                    run.calls.take(event)
            elif kind == "changed":
                if run.record:
                    run.calls.change(event)
            elif kind == "plan":
                await reply.status(TaskState.TASK_STATE_WORKING, metadata={"plan": event["entries"]})
            elif kind == "call":
                self._tool(run, event)
            elif kind in ("file", "passed"):
                if (problem := await self._file(run, reply, event)) and "id" not in event:
                    await self._stop_late(run, problem)
                    await self._fail(run, reply, problem)
                    return
            elif kind == "thought":
                if event["text"] and (agent.shows.reasoning or run.source and run.source[0] == "page"):  # whoever is on our own page may see all of the agent
                    await reply.status(TaskState.TASK_STATE_WORKING, metadata={"thought": event["text"]})
            elif kind == "state":
                if (values := to_page(agent, event["values"])) != run.values:
                    run.values = values
                    await reply.status(TaskState.TASK_STATE_WORKING, metadata={"state": run.values})
            elif kind == "used":
                if event.get("name", agent.shows.tools[0] if agent.shows.tools else None) in agent.shows.tools:
                    about = {name: event[name] for name in ("name", "arguments", "result") if name in event}
                    await reply.status(TaskState.TASK_STATE_WORKING, metadata={"tool": {"id": f"{work.id[:8]}-{event['id']}", **about}})
            elif kind == "token":
                if checking is None:  # else nobody gets it before it is looked at
                    work.said += event["text"]
                    await reply.chunk(event["text"])
            elif kind == "error":
                access, text, where = worker.access, event["message"], event.get("where")
                if access and access.refused and (not agent.kind.shared or access.refused in text):  # said in the words of its library
                    text, where = access.refused, None
                text = f"{text}. {run.blocked[0]}" if run.blocked else text
                if checking is None or checking.answer is None:
                    await self._fail(run, reply, text, where)
                    return
                # There is an answer already, which is better than none.
                self._pay(run)
                run.close(worker.counted(), (run.spent or {}).get("cost") or worker.paid())
                checking.stop(text)
                kind = "done"
                break
            else:
                self._count(run, event, model or agent.model)
                if kind == "interrupt" or checking is None:
                    break
                await self._check(run, reply, event["reply"], until)
                if run.cancelled:
                    await run.cancel_sent.wait()
                    return
                if not checking.goes_on:
                    break
                self._another(run, model or agent.model)

        usage = run.usage()
        metadata = {**({"usage": usage} if usage else {}), **run.costs(), **({"check": checking.about()} if checking and kind == "done" else {})} or None
        if kind == "interrupt":
            if checking:
                self.paused[run.context_id] = checking
                if len(self.paused) > MAX_PAUSED:
                    del self.paused[next(iter(self.paused))]
            self.ledger.finish(
                run.id, "input_required", event["question"], usage, run.end_steps("waiting"), ask=event.get("ask"), spent=run.whole, calls=run.calls.end("waiting"),
                said=(work.message, event["question"]) if kept_here else None,
            )
            if run.worker.agent.kind.waits:
                self._hold(run, event["question"])
            self._release(run)
            ask = {"ask": event["ask"]} if event.get("ask") else {}
            await reply.status(TaskState.TASK_STATE_INPUT_REQUIRED, event["question"], {**(metadata or {}), **ask} or None)
            return
        text, streamed = (checking.answer, None) if checking else (event["reply"], event["streamed"])
        answer = text
        try:
            value = json.loads(text) if only else forms.returned(agent, text)
        except ValueError as problem:
            await self._fail(run, reply, str(problem))
            return
        if value is not None:
            text = json.dumps(value, ensure_ascii=False)
        elif checking:
            text = checking.told(text)
        if work.told and text.startswith(work.said[:work.told]):  # the rest was in the reply to an earlier message
            text, streamed = text[work.told:].lstrip("\n"), streamed[work.told:].lstrip("\n")
        self.ledger.finish(run.id, "completed", text, usage, run.end_steps("done"), (work.message, answer) if kept_here else None, spent=run.whole, calls=run.calls.end("done"))
        self._release(run)
        given = any(entry["by"] == "agent" for entry in run.files)  # then the whole reply comes last, for clients that show only the latest artifact
        if reply.started and streamed == text and not work.told and not given:
            await reply.text("", append=True, last=True, data=value)
        elif text or reply.started:
            # Not streamed, or what streamed differs from the reply: this replaces it.
            await reply.text(text, append=False, last=True, data=value)
        await reply.status(TaskState.TASK_STATE_COMPLETED, metadata=metadata)

    @staticmethod
    def _count(run: Run, event: dict, model: str | None) -> None:
        """What an answer used, or a question."""
        worker, told = run.worker, (run.spent or {}).get("cost")
        usage = event.get("usage") or worker.counted()
        if worker.access is None:
            cost = worker.agent.budget.count(usage, model, told)
        else:  # it was counted with each request
            cost = told or worker.paid() or cost_of(usage, model)
        run.close(usage, cost)

    async def _check(self, run: Run, reply: Reply, answer: str, until: float | None) -> None:
        """Looks at an answer. What comes of it is in the `checking` of its work."""
        checking = run.work.checking
        step = checking.begins(run)
        run.step = step["name"]
        await reply.status(TaskState.TASK_STATE_WORKING, step["name"], {"step": step["name"], "node": dict(step)})
        looking = asyncio.create_task(checking.look(run.worker.agent, run.worker, answer))
        stopped = asyncio.create_task(run.stopping.wait())
        try:
            await asyncio.wait([looking, stopped], timeout=until and max(0, until - time.monotonic()), return_when=asyncio.FIRST_COMPLETED)
            if looking.done():
                for usage, cost in looking.result():
                    run.close(usage, cost)
            elif not run.cancelled:
                checking.why = f"This answer could not be checked: {too_long(run.worker.agent.name, run.worker.agent.limits.effective().minutes)}"
        finally:
            looking.cancel()
            stopped.cancel()
        if not run.cancelled:
            await reply.status(TaskState.TASK_STATE_WORKING, metadata={"node": dict(checking.ends(run))})

    @staticmethod
    def _another(run: Run, model: str | None) -> None:
        """Asks for another answer, in the same conversation and the same process."""
        work, worker = run.work, run.worker
        text = work.checking.again()
        worker.forget(work.id)
        work.id, work.cost, run.closed, run.spent = str(uuid.uuid4()), None, False, {**run.spent, "cost": None} if run.spent else None
        message = {"id": work.id, "text": text, **({"files": work.sent} if work.sent and "keeps" not in worker.info["abilities"] else {})}
        work.events = worker.run(work.id, context=run.context_id, messages=[message], model=model, attended=run.attended, resume=False, history=None, **({"earlier": work.earlier} if work.earlier else {}))

    def _origin(self, run: Run, again: tuple[str, str, dict | None]) -> tuple[dict, str]:
        """The run and the step that a message goes on from, and the message that run began with."""
        found = self.ledger.details(again[0])
        if found is None:
            raise AgentError("This run is no longer kept")
        step = next((step for step in found["steps"] if step["id"] == again[1]), None)
        if step is None:
            raise AgentError("This run has no such step")
        if not step.get("again", not step.get("parent")):
            raise AgentError("This step cannot run again by itself. Choose the one it is in")
        if self.ledger.context(run.context_id):
            raise AgentError("Running again from a step needs a new conversation")
        # The message of a run that went on after a question is the answer. That of the one which asked first is meant.
        first = found
        for one in reversed(self.ledger.runs_in(found["context"])):
            if one["started"] < first["started"]:
                if one["status"] != "input_required":
                    break
                first = one
        return {"run": found["id"], "context": found["context"], "step": step["name"], **({"changed": list(again[2])} if again[2] is not None else {})}, first["message"]

    async def _stop_late(self, run: Run, text: str) -> dict:
        """Its time is over: stops the work, and only then says so."""
        await run.work.ended()
        await run.worker.cancel(run.work.id)
        run.spend_rest()
        return {"type": "error", "message": text}

    async def _file(self, run: Run, reply: Reply, event: dict) -> str | None:
        """The agent gives a file: keeps a copy and tells the client. Returns why not, when that is so."""
        worker, work, largest = run.worker, run.work, self.settings.file_bytes
        try:
            already = sum(entry["by"] == "agent" for entry in run.files)
            if event["type"] == "file":
                file = await worker.given(event, already, largest)
            elif already < attachments.MOST:
                file = event["file"]  # by another agent that it asked
            else:
                raise attachments.Refused(f"An agent can give at most {attachments.MOST} files with one reply")
            [entry] = await asyncio.to_thread(attachments.save, self.files / run.id, [file], "agent")
        except attachments.Refused as problem:
            if "id" in event:
                worker.answer(work.id, event["id"], False, str(problem))
            return str(problem)
        run.files.append(entry)
        work.files.append({**entry, "path": self.files / run.id / entry["stored"]})
        self.ledger.keep_files(run.id, run.files)
        await reply.file(entry, attachments.address(run.base, self.path, run.id, entry), run.id)
        if "id" in event:
            worker.answer(work.id, event["id"], True, entry["name"])
        return None

    async def _wrote(self, run: Run, reply: Reply, agent: Agent) -> None:
        """What its code wrote into its folder, for the owner."""
        try:
            kept, run.work.folder = await asyncio.to_thread(wrote.taken, agent, run.work.folder, run.files, self.files / run.id, self.settings.file_bytes)
        except OSError:
            log.exception("The files that %s wrote could not be kept", agent.id)
            return
        if not kept:
            return
        run.files += kept
        self.ledger.keep_files(run.id, run.files)
        if run.source and run.source[0] == "page":
            await reply.status(TaskState.TASK_STATE_WORKING, metadata={"files": [attachments.shown(entry, run.id) for entry in kept]})

    async def _fenced(self, run: Run, reply: Reply, text: str, fine: bool = False) -> None:
        """What the fence refused, as a step of the run."""
        if not fine:
            run.blocked.append(text)
        key = f"fence-{uuid.uuid4().hex[:12]}"
        step = run.steps[key] = {"id": key, "path": key, "name": text, "state": "done" if fine else "failed", "started": time.time(), "seconds": 0}
        await reply.status(TaskState.TASK_STATE_WORKING, metadata={"node": step})

    # ---------- tools of MCP servers ----------

    def _tool(self, run: Run, event: dict) -> None:
        """The agent wants to use a tool: at once, or when a person allows it."""
        worker, work = run.worker, run.work
        tool, arguments = worker.tools.get(event.get("name")), event.get("arguments")
        if tool is None or not isinstance(arguments, dict):
            worker.answer(work.id, event["id"], False, "There is no such tool" if tool is None else "The arguments must be an object")
        elif tool.server is PAGE:
            if run.page is None:
                problem = "This works only on a web page that talks to the agent over AG-UI"
            elif tool.name not in run.page["tools"]:
                problem = f"The page has no tool {tool.name} at the moment"
            else:
                problem = forms.wrong(tool.schema, arguments)
            if problem:
                worker.answer(work.id, event["id"], False, problem)
            else:
                work.asks.append(event)
        elif tool.asks and (run.context_id, tool.name) not in self.allowed:
            work.asks.append(event)
        else:
            self._use(worker, work, event)

    @staticmethod
    def _answer(worker: Worker, work: Work, event: dict, ok: bool, text: str, pictures: list[dict] = ()) -> None:
        worker.answer(work.id, event["id"], ok, text, pictures)
        if event["name"] in work.shows:
            work.events.put_nowait({"type": "used", "id": event["id"], "name": event["name"], "result": text if ok else f"Error: {text}"})

    def _use(self, worker: Worker, work: Work, event: dict, said: str | None = None) -> None:
        """`said` is the person's answer to a question of the agent that is asked."""
        if work.checking:
            work.checking.use(event["name"], worker.tools[event["name"]].original)
        if said is None and event["name"] in work.shows:
            work.events.put_nowait({"type": "used", "id": event["id"], "name": event["name"], "arguments": event["arguments"]})

        async def use() -> None:
            if worker.tools[event["name"]].server is TEAM:
                await self._ask_agent(worker, work, event, said)
                return
            answer = await worker.servers.call(worker.agent.code, worker.tools[event["name"]], event["arguments"])
            self._answer(worker, work, event, *answer)

        def ended(task: asyncio.Task) -> None:
            work.calls.discard(task)
            if not task.cancelled() and (error := task.exception()):
                log.error("The tool %s of %s failed", event["name"], self.agent_id, exc_info=error)
                self._answer(worker, work, event, False, "The tool failed; see the service log")

        task = asyncio.create_task(use())
        work.calls.add(task)
        task.add_done_callback(ended)

    async def _ask_agent(self, worker: Worker, work: Work, event: dict, said: str | None) -> None:
        key, tool = event["id"], worker.tools[event["name"]]
        if (other := work.team.load(tool.original)) is None:
            self._answer(worker, work, event, False, f"There is no agent {tool.original} any more")
            return
        if said is None:
            try:
                said = message_of(other, event["arguments"])
            except ValueError as problem:
                self._answer(worker, work, event, False, str(problem))
                return
        try:
            files = files_of(other, event, work.files) if key not in work.below else []
        except ValueError as problem:
            self._answer(worker, work, event, False, str(problem))
            return
        below = work.below.setdefault(key, Below(tool.original, f"asked-{uuid.uuid4()}"))
        caller = {"agent": self.agent_id, "name": worker.agent.name, "context": work.context, "run": work.run, "trace": work.trace}
        end = await work.team.ask(below, said, work.chain, caller, files, work.attended)
        if end["state"] == "input_required":
            work.asks.append({**event, "question": end["question"], "choices": end["choices"], "of": other.name})
            work.events.put_nowait({"type": "asks"})
            return
        work.below.pop(key, None)
        if end["state"] == "completed":
            output, given = end["output"], end.get("given") or []
            for file in given:
                work.events.put_nowait({"type": "passed", "id": f"passed-{key}", "file": file})
            output = output if isinstance(output, str) else json.dumps(output, ensure_ascii=False)
            self._answer(worker, work, event, True, with_given(other, output, given))
        else:
            self._answer(worker, work, event, False, f"{other.name} could not answer: {end.get('problem') or 'it was stopped'}")

    async def _ask(self, run: Run, reply: Reply) -> None:
        """Ends this message with a question. The agent's run goes on in its process, and waits for the tool."""
        work, event = run.work, run.work.asks[0]
        if event.get("type") == "site":
            text = f"{run.worker.agent.name} wants to reach **{event['host']}:{event['port']}**, which is not on its list of sites."
            await self._wait(run, reply, text, SITE_CHOICES, {"tool": "fence"})
            return
        tool = run.worker.tools[event["name"]]
        choices = CHOICES
        shown = json.dumps(event["arguments"], ensure_ascii=False, indent=2) if event["arguments"] else ""
        if len(shown) > MAX_SHOWN:
            shown = f"{shown[:MAX_SHOWN]}\n… and {len(shown) - MAX_SHOWN} more characters"
        fence = "`" * max(3, 1 + max((len(part) for part in re.findall("`+", shown)), default=0))
        shown = f"\n\n{fence}json\n{shown}\n{fence}" if shown else ""
        if "question" in event:  # of the agent that was asked
            text, choices = f"**{event['of']}** asks:\n\n{event['question']}", [{"name": name, "kind": ""} for name in event["choices"]]
        elif tool.server is PAGE:
            text, choices, shown = f"{run.worker.agent.name} waits until the web page has done **{tool.original}**{shown and ':'}{shown}", [], ""
        elif tool.server is TEAM:
            text = f"{run.worker.agent.name} wants to ask **{getattr(work.team.load(tool.original), 'name', tool.original)}**:{shown}"
        else:
            text = f"{run.worker.agent.name} wants to use **{tool.original}** of {tool.server.name}:{shown}"
        about = {"tool": tool.name}
        if tool.server is PAGE:
            about["page"] = {"id": f"page-{uuid.uuid4()}", "name": tool.original, "arguments": event["arguments"]}
        await self._wait(run, reply, text, choices, about)

    async def _wait(self, run: Run, reply: Reply, text: str, choices: list[dict], about: dict) -> None:
        """Ends this message with `text` as a question. The run stays in its process."""
        work = run.work
        question = "\n\n".join([text, *(["\n".join(f"{i}. {choice['name']}" for i, choice in enumerate(choices, 1))] if choices else [])])
        ask = {"text": text, "choices": choices, "step": None, **about}
        work.steps = [dict(step) for step in run.steps.values() if step["state"] == "running"]
        work.told = len(work.said)
        if (cost := (run.spent or {}).get("cost")):
            before = work.cost["amount"] if work.cost and work.cost["currency"] == cost["currency"] else 0
            work.cost = {**cost, "amount": round(before + cost["amount"], 9)}
        self._pay(run)
        self.ledger.finish(run.id, "input_required", question, run.usage() if run.over else None, run.end_steps("waiting"), ask=ask, spent=run.whole, calls=run.calls.end("waiting"))
        self._hold(run, question, work)
        self._release(run)
        await reply.status(TaskState.TASK_STATE_INPUT_REQUIRED, question, {**run.costs(), "ask": ask})

    async def _go_on(self, run: Run, reply: Reply) -> None:
        """The steps that were open when the question was asked."""
        for step in run.work.steps:
            run.steps[step["id"]] = step = {**step, "started": time.time()}
            await reply.status(TaskState.TASK_STATE_WORKING, metadata={"node": step, **({} if step.get("parent") else {"step": step["name"]})})
        run.work.steps = []

    async def _answered(self, run: Run, reply: Reply, said: str) -> None:
        """Goes on with a run that waited for a person."""
        work, worker, choice = run.work, run.worker, chosen(said)
        event = work.asks[0]
        if event.get("type") == "site":
            if (yes := site_chosen(said)) is None and not event["answered"].done():
                return  # not clear, so the same question comes again
            await self._go_on(run, reply)
            work.asks.pop(0)
            if not event["answered"].done():  # else it gave up meanwhile
                event["answered"].set_result(bool(yes) and not run.cancelled)
            return
        of_page = worker.tools[event["name"]].server is PAGE
        if choice is None and not of_page and "question" not in event and event["id"] not in worker.given_up:
            return  # not clear, so the same question comes again
        await self._go_on(run, reply)
        if event["id"] in worker.given_up:
            log.warning("%s did not wait for the answer about %s", self.agent_id, event["name"])
            return
        if run.cancelled:  # stopped just now
            return
        work.asks.pop(0)
        if of_page:
            worker.answer(work.id, event["id"], not (run.page and run.page["failed"]), said)
            return
        if "question" in event:
            self._use(worker, work, {k: event[k] for k in ("type", "run", "id", "name", "arguments") if k in event}, said)
            return
        if choice == "reject_once":
            worker.answer(work.id, event["id"], False, "The person did not allow this. Do not try it again in another way")
            return
        if choice == "allow_always":
            self.allowed.add((run.context_id, event["name"]))
            for other in [e for e in work.asks if e.get("name") == event["name"] and "question" not in e]:
                work.asks.remove(other)
                self._use(worker, work, other)
        self._use(worker, work, event)

    async def _replay(self, run: Run, reply: Reply, earlier) -> None:
        """Every message was accepted before: run nothing again."""
        known = self.ledger.context(run.context_id)
        self._release(run)
        if earlier["status"] == "completed":
            for entry in json.loads(earlier["files"] or "[]"):
                if entry["by"] == "agent":
                    await reply.file(entry, attachments.address(run.base, self.path, earlier["id"], entry), earlier["id"])
            if earlier["output"]:
                await reply.text(earlier["output"], append=False, last=True)
            await reply.status(TaskState.TASK_STATE_COMPLETED)
        elif earlier["status"] == "input_required" and known["waiting_task"] == earlier["task"]:
            await reply.status(TaskState.TASK_STATE_INPUT_REQUIRED, earlier["output"])
        else:
            await reply.status(TaskState.TASK_STATE_FAILED, UNFINISHED)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        reply = Reply(event_queue, context.task_id, context.context_id)
        run = self.runs.get(context.task_id)
        if run is None:
            await self.stop_question(context.task_id)
            await reply.status(TaskState.TASK_STATE_CANCELED)
            return
        run.cancelled = True
        run.stopping.set()
        try:
            if run.accepted:
                await run.work.ended()
                await run.worker.cancel(run.work.id)
                run.spend_rest()
                self._pay(run)
                self.ledger.finish(run.id, "cancelled", usage=run.usage(run.worker.counted()), steps=run.end_steps("stopped"), spent=run.whole, calls=run.calls.end("stopped"))
            self._release(run)
            await reply.status(TaskState.TASK_STATE_CANCELED)
        finally:
            run.cancel_sent.set()


class DockHandler(DefaultRequestHandler):
    def __init__(self, executor: DockExecutor, task_store, agent_card) -> None:
        # After this the SDK keeps a task with an open question only in its store.
        rest = min(60, executor.settings.answer_seconds / 2)
        super().__init__(executor, task_store, agent_card, interrupted_task_timeout=rest)
        self.executor = executor

    def _take(self, params, context: ServerCallContext) -> None:
        """Files are kept beside the message, or they would be saved with its task as well."""
        if attachments.KEY not in context.state:
            context.state[attachments.KEY] = attachments.taken(params.message, self.executor.settings.file_bytes)

    def _refuse_running(self, params) -> None:
        # The SDK would queue a second message for a running task; say busy instead.
        task_id = params.message.task_id
        if task_id and any(r.task_id == task_id for r in self.executor.busy.values()):
            raise UnsupportedOperationError(message=BUSY)

    async def on_message_send(self, params, context: ServerCallContext):
        self._refuse_running(params)
        self._take(params, context)
        return await super().on_message_send(params, context)

    async def on_message_send_stream(self, params, context: ServerCallContext):
        self._refuse_running(params)
        self._take(params, context)
        async for event in super().on_message_send_stream(params, context):
            yield event

    async def on_cancel_task(self, params, context: ServerCallContext):
        task = await super().on_cancel_task(params, context)
        # The SDK does not call cancel() for a task that it keeps only in its store.
        await self.executor.stop_question(params.id)
        self.executor.ledger.stop_waiting(params.id)
        return task
