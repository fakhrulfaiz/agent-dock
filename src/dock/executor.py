"""The A2A side of one agent: turns requests into runs and runs into A2A events."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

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
from google.protobuf.json_format import MessageToDict

from dock.agents import load_agent
from dock.config import Settings
from dock.ledger import Ledger
from dock.process import AgentError, Pool, Worker

log = logging.getLogger("dock")

BUSY = "This conversation is busy with an earlier message"
UNFINISHED = "The earlier message was already received and its run did not finish"
MAX_ID = 512
MAX_STEPS = 500  # kept of one run
MAX_WORK = 1_000_000  # characters kept of what the steps of one run did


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
        self.message = ""
        self.events: asyncio.Queue | None = None  # what the agent tells
        self.spent: dict | None = None  # what it cost so far, when the agent says so
        self.cancelled = False
        self.cancel_sent = asyncio.Event()
        self.released = asyncio.Event()

    @property
    def state(self) -> str:
        return "stopping" if self.cancelled else "running" if self.accepted else "waiting"

    def note(self, event: dict) -> dict:
        """Takes in the start or the end of a step; returns it as clients see it."""
        now = time.time()
        step, work = self.steps.get(event["id"]), {k: event[k] for k in ("work", "about", "parent", "tries") if event.get(k)}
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
        self.spent = {"cost": event.get("cost"), "context": event.get("context")}

    def costs(self) -> dict:
        return {"spent": self.spent} if self.spent else {}

    def spend_rest(self) -> None:
        """What was told and nobody has read yet."""
        while self.events is not None and not self.events.empty():
            if (event := self.events.get_nowait())["type"] == "spent":
                self.spend(event)

    def end_steps(self, state: str) -> list[dict]:
        """The steps, those still open closed with `state`."""
        for step in self.steps.values():
            if step["state"] == "running":
                step |= {"state": state, "seconds": round(time.time() - step["started"], 3)}
        size, kept = 0, []
        for step in self.steps.values():
            size += len(json.dumps(step.get("work")))
            kept.append(step if size < MAX_WORK else {k: v for k, v in step.items() if k != "work"})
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

    async def text(self, text: str, *, append: bool, last: bool = False) -> None:
        await self.queue.enqueue_event(
            TaskArtifactUpdateEvent(
                task_id=self.task_id, context_id=self.context_id, append=append, last_chunk=last,
                artifact=Artifact(artifact_id=self.artifact_id, name="reply", parts=[Part(text=text)]),
            )
        )

    async def chunk(self, text: str) -> None:
        await self.text(text, append=self.started)
        self.started = True


def user_messages(message: Message) -> tuple[list[dict], str | None, str | None]:
    """(messages oldest first, history, model) from a request."""
    if any(part.WhichOneof("content") != "text" for part in message.parts):
        raise AgentError("This agent takes text only, not files")
    metadata = MessageToDict(message.metadata)
    batch = metadata.get("messages")
    if batch is None:
        batch = [{"id": message.message_id, "text": "\n\n".join(p.text for p in message.parts)}]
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


class DockExecutor(AgentExecutor):
    def __init__(self, agent_id: str, settings: Settings, pool: Pool, ledger: Ledger,
                 on_error: Callable[[str, dict], None], fail_task: Callable[[str, str], Awaitable[None]],
                 load: Callable = load_agent) -> None:
        self.agent_id, self.settings, self.pool, self.ledger = agent_id, settings, pool, ledger
        self.on_error, self.fail_task, self.load = on_error, fail_task, load
        self.runs: dict[str, Run] = {}  # task id -> run, those waiting for an earlier one to stop included
        self.busy: dict[str, Run] = {}  # context id -> its one run
        self.questions: dict[str, Question] = {}  # by context id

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
        try:
            while earlier := self.busy.get(context_id):
                if not earlier.cancelled:
                    await reply.status(TaskState.TASK_STATE_REJECTED, BUSY)
                    return
                await earlier.released.wait()  # it is being stopped
            self.busy[context_id] = run
            if not run.cancelled:
                await self._run(run, context.message, reply)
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

    def _hold(self, run: Run, text: str) -> None:
        run.worker.forget(run.id)
        question = self.questions[run.context_id] = Question(run.task_id, run.worker, text, run.message)
        question.timer = asyncio.create_task(self._nobody_answers(run.context_id))
        run.worker = None  # not to be released with the run

    async def _nobody_answers(self, context_id: str) -> None:
        await asyncio.sleep(self.settings.answer_seconds)
        await self.close_question(context_id, "Nobody answered")

    def _held(self, context_id: str) -> Worker | None:
        """The process that waits for this message."""
        question = self.questions.pop(context_id, None)
        if question is None:
            return None
        question.timer.cancel()
        if question.worker.alive:
            return question.worker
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
            await question.worker.kill()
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
            run.worker.forget(run.id)
            self.pool.release(run.worker)
            run.worker = None
        if self.busy.get(run.context_id) is run:
            del self.busy[run.context_id]
        if self.runs.get(run.task_id) is run:
            del self.runs[run.task_id]
        run.released.set()

    async def _fail(self, run: Run, reply: Reply, text: str, where: dict | None = None) -> None:
        if run.accepted:
            self.ledger.finish(run.id, "failed", text, steps=run.end_steps("failed"), where=where, spent=run.spent)
        elif run.message:
            self.ledger.refuse(run.id, run.context_id, run.task_id, run.message, text, where)
        log.warning("Message to %s failed: %s", self.agent_id, text)
        self.on_error(self.agent_id, {"message": text, "where": where, "run": run.id if run.message else None})
        self._release(run)  # free before the client can see the end
        await reply.status(TaskState.TASK_STATE_FAILED, text, {**({"where": where} if where else {}), **run.costs()} or None)

    async def _run(self, run: Run, message: Message, reply: Reply) -> None:
        if len(run.context_id) > MAX_ID:
            raise AgentError("contextId is too long")
        messages, history, model = user_messages(message)
        earlier = {m["id"]: self.ledger.run_of(run.context_id, m["id"]) for m in messages}
        new = [m for m in messages if earlier[m["id"]] is None]
        if not new:
            await self._replay(run, reply, earlier[messages[-1]["id"]])
            return

        run.message = "\n\n".join(m["text"] for m in new)
        agent = self.load(self.settings.agents_dir, self.agent_id)
        if agent is None:
            raise AgentError("This agent no longer exists")
        if agent.problem:
            raise AgentError(agent.problem)
        if variable := agent.missing_variable():
            raise AgentError(f"{agent.name} needs {variable}")
        if model is not None and not agent.offers(model):
            choices = ", ".join(agent.models) or "none"
            raise AgentError(f"{agent.name} does not offer the model '{model[:100]}' (choices: {choices})")

        run.worker = self._held(run.context_id) or await self.pool.acquire(agent)
        if run.cancelled:  # stopped while the agent was starting
            return
        known = self.ledger.context(run.context_id)
        self.ledger.accept(run.id, run.context_id, run.task_id, [m["id"] for m in new], run.message, model or agent.model)
        run.accepted = True
        kept_here = "history" in run.worker.info["abilities"]
        if kept_here and history and not known:
            self.ledger.remember(run.context_id, "user", f"Earlier in this conversation:\n{history}")
        events = run.events = run.worker.run(
            run.id, context=run.context_id, messages=new, model=model or agent.model,
            resume=bool(known and known["waiting_task"]), history=None if known else history,
            **({"earlier": self.ledger.conversation(run.context_id)} if kept_here else {}),
        )

        while True:
            event = await events.get()
            if event["type"] == "spent":
                run.spend(event)
                if not run.cancelled:
                    continue
            if run.cancelled:
                await run.cancel_sent.wait()  # the conversation stays busy until the work has stopped
                return
            kind = event["type"]
            if kind == "step":
                run.step = event["node"]
                await reply.status(
                    TaskState.TASK_STATE_WORKING, f"{event['node']}", {"step": event["node"], "node": run.note(event)}
                )
            elif kind == "node":
                await reply.status(TaskState.TASK_STATE_WORKING, metadata={"node": run.note(event)})
            elif kind == "plan":
                await reply.status(TaskState.TASK_STATE_WORKING, metadata={"plan": event["entries"]})
            elif kind == "token":
                await reply.chunk(event["text"])
            elif kind == "error":
                await self._fail(run, reply, event["message"], event.get("where"))
                return
            else:
                break

        metadata = {**({"usage": event["usage"]} if event.get("usage") else {}), **run.costs()} or None
        if kind == "interrupt":
            self.ledger.finish(
                run.id, "input_required", event["question"], event.get("usage"), run.end_steps("waiting"), ask=event.get("ask"), spent=run.spent
            )
            if run.worker.agent.kind.waits:
                self._hold(run, event["question"])
            self._release(run)
            ask = {"ask": event["ask"]} if event.get("ask") else {}
            await reply.status(TaskState.TASK_STATE_INPUT_REQUIRED, event["question"], {**(metadata or {}), **ask} or None)
            return
        text = event["reply"]
        self.ledger.finish(run.id, "completed", text, event.get("usage"), run.end_steps("done"), run.message if kept_here else None, spent=run.spent)
        self._release(run)
        if reply.started and event["streamed"] == text:
            await reply.text("", append=True, last=True)
        elif text or reply.started:
            # Not streamed, or what streamed differs from the reply: this replaces it.
            await reply.text(text, append=False, last=True)
        await reply.status(TaskState.TASK_STATE_COMPLETED, metadata=metadata)

    async def _replay(self, run: Run, reply: Reply, earlier) -> None:
        """Every message was accepted before: run nothing again."""
        known = self.ledger.context(run.context_id)
        self._release(run)
        if earlier["status"] == "completed":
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
        try:
            if run.accepted:
                await run.worker.cancel(run.id)
                run.spend_rest()
                self.ledger.finish(run.id, "cancelled", steps=run.end_steps("stopped"), spent=run.spent)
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

    def _refuse_running(self, params) -> None:
        # The SDK would queue a second message for a running task; say busy instead.
        task_id = params.message.task_id
        if task_id and any(r.task_id == task_id for r in self.executor.busy.values()):
            raise UnsupportedOperationError(message=BUSY)

    async def on_message_send(self, params, context: ServerCallContext):
        self._refuse_running(params)
        return await super().on_message_send(params, context)

    async def on_message_send_stream(self, params, context: ServerCallContext):
        self._refuse_running(params)
        async for event in super().on_message_send_stream(params, context):
            yield event

    async def on_cancel_task(self, params, context: ServerCallContext):
        task = await super().on_cancel_task(params, context)
        # The SDK does not call cancel() for a task that it keeps only in its store.
        await self.executor.stop_question(params.id)
        self.executor.ledger.stop_waiting(params.id)
        return task
