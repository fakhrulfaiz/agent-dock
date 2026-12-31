"""CrewAI adapter: a message fills the crew's placeholder, the last task's output is the reply."""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import importlib
import importlib.metadata
import inspect
import os
import re
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import dock_tools
from _dock_calls import Calls, chat, said
from _dock_points import Gone, Points

# Importing CrewAI writes a login key and a settings folder into the home folder, and reads a saved
# `crewai login` from there. Show it another one while it does; the agent's code gets the real one.
HOME = ("HOME", "USERPROFILE", "LOCALAPPDATA") if os.name == "nt" else ("HOME",)
home = {name: os.environ.get(name) for name in HOME}
os.environ.update(dict.fromkeys(HOME, os.environ["CREWAI_STORAGE_DIR"]))


@contextlib.contextmanager
def alone_the_first_time(folder: Path):
    """CrewAI fails to load when another process is just writing that key, so the first one loads it alone."""
    folder.mkdir(parents=True, exist_ok=True)
    done = folder / f"loaded-{importlib.metadata.version('crewai')}"
    if done.exists():
        yield
        return
    with open(folder / "loading.lock", "a+b") as lock:  # the lock ends with the process, however that ends
        if os.name == "nt":
            import msvcrt

            while True:
                try:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.05)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        yield
        done.touch()


with alone_the_first_time(Path(os.environ["CREWAI_STORAGE_DIR"])):
    import crewai  # noqa: F401

from crewai import Crew
from crewai.events import (
    LLMCallCompletedEvent,
    LLMCallFailedEvent,
    LLMCallStartedEvent,
    TaskCompletedEvent,
    TaskFailedEvent,
    TaskStartedEvent,
    ToolUsageErrorEvent,
    ToolUsageFinishedEvent,
    crewai_event_bus,
)
from crewai.events.listeners.tracing.utils import set_tracing_enabled
from crewai.events.types import llm_events
from crewai.tasks.conditional_task import ConditionalTask
from crewai.tasks.task_output import TaskOutput
from crewai.types.usage_metrics import UsageMetrics

for name, value in home.items():
    if value is None:
        del os.environ[name]
    else:
        os.environ[name] = value

PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_\-]*)}")  # what CrewAI itself fills in


class Problem(Exception):
    """Something the author of the agent has to fix."""


class Run:
    """What one run reports. The bus outlives a run; the context says which run an event is from."""

    current: contextvars.ContextVar[Run | None] = contextvars.ContextVar("dock_crew_run", default=None)

    def __init__(self, emit: Callable[[dict], None], name: str = "", keep: Callable[[dict], None] | None = None, calls: Calls | None = None) -> None:
        self.emit, self.name, self.keep = emit, name, keep
        self.tasks: list = []
        self.kept: dict = {}  # what to begin with when a task runs again
        self.lock = threading.Lock()
        self.usage: dict[str, UsageMetrics] = {}  # by event, as handlers run in several threads
        self.calls = calls
        self.others: dict[str, str] = {}  # the steps of tasks that members gave to each other, by the id of CrewAI

    def path(self, task) -> str:
        return "" if (at := self.place(task)) is None else f"task-{at}"

    def place(self, task) -> int | None:
        return next((i for i, one in enumerate(self.tasks) if one is task), None)

    def step(self, task) -> str:
        """The id of its step. Work a member gave to another one is no task of the crew."""
        return f"{self.name}.{id(task) if (at := self.place(task)) is None else at}"

    def step_of(self, event) -> str | None:
        """The step of the task that a call is for."""
        given = str(getattr(event, "task_id", None) or "")
        return next((self.step(task) for task in self.tasks if str(task.id) == given), None) or self.others.get(given)

    def begin(self, inputs: dict, before: dict) -> None:
        self.kept = {"inputs": inputs, "names": names_of(self.tasks), "outputs": before}
        if self.keep:
            self.keep(self.kept)

    def done(self, task, output) -> None:
        if self.keep and (at := self.place(task)) is not None:
            kept = output.model_dump(mode="json", include={"description", "name", "expected_output", "raw", "json_dict", "agent", "output_format"})
            with self.lock:
                self.kept["outputs"][str(at)] = kept | {"object": output.pydantic.model_dump(mode="json") if output.pydantic else None}
                self.keep(self.kept)

    def total(self) -> dict | None:
        if not self.usage:
            return None
        values = list(self.usage.values())
        return {
            "input_tokens": sum(u.prompt_tokens for u in values),
            "output_tokens": sum(u.completion_tokens for u in values),
            "cached_tokens": sum(u.cached_prompt_tokens for u in values),
        }


# CrewAI calls these in a copy of the context that emitted the event.
if hasattr(llm_events, "LLMThinkingChunkEvent"):  # not in its older versions

    @crewai_event_bus.on(llm_events.LLMThinkingChunkEvent)
    def thought(source, event) -> None:
        if (run := Run.current.get()) and event.chunk:
            run.emit({"type": "thought", "text": event.chunk})


@crewai_event_bus.on(TaskStartedEvent)
def task_started(source, event) -> None:
    if run := Run.current.get():
        run.others[str(source.id)] = run.step(source)
        run.emit({
            "type": "step", "node": source.agent.role.strip(), "id": run.step(source), "path": run.path(source), "again": run.keep is not None and run.place(source) is not None,
            "state": "running", "got": "\n\n".join(text for text in (source.description, event.context) if text),
        })


@crewai_event_bus.on(TaskCompletedEvent)
def task_completed(source, event) -> None:
    if run := Run.current.get():
        run.done(source, event.output)
        run.emit({"type": "node", "id": run.step(source), "state": "done", "gave": event.output.raw})


@crewai_event_bus.on(TaskFailedEvent)
def task_failed(source, event) -> None:
    if run := Run.current.get():
        run.emit({"type": "node", "id": run.step(source), "state": "failed"})


@crewai_event_bus.on(LLMCallStartedEvent)
def model_asked(source, event) -> None:
    if (run := Run.current.get()) and run.calls:
        run.calls.begin(event.call_id, event.model or getattr(source, "model", None), lambda: chat(event.messages), run.step_of(event), at=event.timestamp.timestamp())


def heard(event) -> list[dict]:
    answer = event.response
    if isinstance(answer, list):  # tools it wants to use
        return chat([{"role": "assistant", "content": "", "tool_calls": [one if isinstance(one, dict) else one.model_dump() for one in answer]}])
    return [said("assistant", answer if isinstance(answer, str) else getattr(answer, "content", None) or str(answer))]


@crewai_event_bus.on(LLMCallFailedEvent)
def model_failed(source, event) -> None:
    if (run := Run.current.get()) and run.calls:
        run.calls.end(event.call_id, lambda: str(event.error), state="failed", at=event.timestamp.timestamp())


@crewai_event_bus.on(LLMCallCompletedEvent)
def model_answered(source, event) -> None:
    if (run := Run.current.get()) and run.calls:
        spent = UsageMetrics.from_provider_dict(event.usage)
        run.calls.end(event.call_id, lambda: heard(event), spent and {"input_tokens": spent.prompt_tokens, "output_tokens": spent.completion_tokens, "cached_tokens": spent.cached_prompt_tokens}, at=event.timestamp.timestamp())
    # Not crew.token_usage: that counts a model shared by two agents, or by two runs, twice.
    if (run := Run.current.get()) and (usage := UsageMetrics.from_provider_dict(event.usage)):
        run.usage[event.event_id] = usage


@crewai_event_bus.on(ToolUsageFinishedEvent)
def tool_answered(source, event) -> None:
    told(event, event.output)


@crewai_event_bus.on(ToolUsageErrorEvent)
def tool_failed(source, event) -> None:
    told(event, f"Error: {event.error}")


def told(event, result) -> None:
    """At its end only: the event of its start cannot be told apart from that of another use."""
    if (run := Run.current.get()) and run.calls:
        began, ended = getattr(event, "started_at", None) or event.timestamp, getattr(event, "finished_at", None) or event.timestamp
        run.calls.begin(event.event_id, event.tool_name, lambda: event.tool_args, run.step_of(event), "tool", at=began.timestamp())
        run.calls.end(event.event_id, lambda: result, state="failed" if isinstance(event, ToolUsageErrorEvent) else "done", at=ended.timestamp())
    if (run := Run.current.get()) and dock_tools.shown(event.tool_name):
        given = event.tool_args if isinstance(event.tool_args, dict) else {"input": event.tool_args}
        run.emit({"type": "used", "id": event.event_id, "name": event.tool_name, "arguments": given, "result": result})


def names_of(tasks: list) -> list[str]:
    return [task.name or (task.agent.role if task.agent is not None else "") for task in tasks]


def go_on(crew: Crew, kept: dict, chosen: int) -> dict:
    """Gives the tasks before the chosen one what they gave then, which is how CrewAI knows where to begin. Returns those."""
    if chosen >= len(crew.tasks) or names_of(crew.tasks)[:chosen + 1] != kept["names"][:chosen + 1]:
        raise Gone
    before = {}
    for at, task in enumerate(crew.tasks[:chosen]):
        if found := kept["outputs"].get(str(at)):
            before[str(at)], given = found, {k: v for k, v in found.items() if k != "object"}
            try:
                made = task.output_pydantic.model_validate(found["object"]) if found["object"] is not None and task.output_pydantic else None
            except ValueError:
                raise Gone from None
            task.output = TaskOutput(**given, pydantic=made)
        elif isinstance(task, ConditionalTask):  # left out
            task.output = task.get_skipped_task_output()
        else:  # it was still at work beside the others
            break
    crew.checkpoint_kickoff_event_id = "dock"
    return before


def placeholders(crew: Crew) -> list[str]:
    texts = [t for task in crew.tasks for t in (task.description, task.expected_output, task.output_file)]
    texts += [t for agent in crew.agents for t in (agent.role, agent.goal, agent.backstory)]
    return list(dict.fromkeys(name for text in texts for name in PLACEHOLDER.findall(text or "")))


def choose_input(names: list[str], named: str | None, filled_by_code: bool) -> str:
    if named:
        if named not in names:
            raise Problem(f"input names '{named}', but the crew has no {{{named}}} in its tasks or agents")
        others = [n for n in names if n != named]
        if others and not filled_by_code:
            raise Problem(f"Nothing fills the crew's other placeholders: {', '.join(others)}")
        return named
    if not names:
        raise Problem("The crew has no {placeholder} for the message. Put one, such as {topic}, in a task")
    if len(names) > 1:
        raise Problem(
            f"The crew has several placeholders: {', '.join(names)}. "
            "Set input in agent.yaml to the one the message goes in"
        )
    return names[0]


def from_servers() -> list:
    """The tools of the crew's MCP servers."""
    if not dock_tools.offered:
        return []
    from crewai.tools import BaseTool
    from crewai.utilities.pydantic_schema_utils import create_model_from_schema

    def one(about: dict) -> BaseTool:
        class ServerTool(BaseTool):
            def _run(self, **arguments) -> str:
                # A model fills what it leaves out with null, which a server may refuse.
                needed = about["schema"].get("required") or []
                return dock_tools.use_and_wait(about["name"], {k: v for k, v in arguments.items() if v is not None or k in needed})

        return ServerTool(name=about["name"], description=about["description"], args_schema=create_model_from_schema(about["schema"]),
                          cache_function=lambda *_: False)

    return [one(about) for about in dock_tools.offered]


def put_away(context) -> None:
    """CrewAI saves the messages of its latest run, which should hold words only."""
    ours = lambda m: isinstance(m.get("content"), list) and m["content"] and dock_tools.MARK.fullmatch(str(m["content"][0].get("text")))  # noqa: E731
    context.messages[:] = [m for m in context.messages if not ours(m)]


def show(context) -> None:
    """Before each request to a model: puts the latest pictures from tools into the messages, and takes the ones before out."""
    put_away(context)
    messages = context.messages
    # Without a call of its own for tools, the answer is in what the model has said so far.
    texts = [m["content"] if m.get("role") in ("tool", "assistant", "user") and isinstance(m.get("content"), str) and dock_tools.MARK.search(m["content"]) else None for m in messages]
    if not any(texts):
        return
    texts = [m["content"] if text is None and m.get("role") == "tool" and isinstance(m.get("content"), str) else text for m, text in zip(messages, texts)]
    able = dock_tools.sees(getattr(context.llm, "model", None))
    if able is None:
        able = not hasattr(context.llm, "supports_multimodal") or context.llm.supports_multimodal()
    if not able:
        for message, text in zip(messages, texts):
            if text is not None:
                message["content"] = dock_tools.unseen(text)
        return
    for at, shown in sorted(dock_tools.to_show(texts).items(), reverse=True):
        messages.insert(at + 1, {"role": "user", "content": dock_tools.for_provider(str(getattr(context.llm, "provider", "") or "").lower(), shown)})


def give(crew: Crew, tools: list) -> None:
    """Every member gets the tools. A task that names tools of its own keeps to those."""
    new = {tool.name for tool in tools}
    members = {id(m): m for m in [*crew.agents, *(t.agent for t in crew.tasks if t.agent is not None)]}
    before = {key: [t.name for t in m.tools or []] for key, m in members.items()}
    for task in crew.tasks:
        if task.tools and task.agent is not None and [t.name for t in task.tools] == before[id(task.agent)]:  # it took them from its member
            task.tools = [*(t for t in task.tools if t.name not in new), *tools]
    for member in members.values():
        member.tools = [*(t for t in member.tools or [] if t.name not in new), *tools]


def describe_tool(tool) -> dict:
    try:
        properties = tool.args_schema.model_json_schema().get("properties", {})
    except Exception:
        properties = {}
    # CrewAI puts the name and the arguments in front of the author's text.
    text = str(tool.description or "").rsplit("Tool Description:", 1)[-1].strip()
    return {"name": tool.name, "description": text, "args": [
        {"name": name, "type": str(s.get("type", "any")), "description": s.get("description", ""),
         "default": repr(s["default"]) if "default" in s else None}
        for name, s in properties.items()
    ]}


class Adapter:
    FILES_IN_MESSAGE = True

    async def load(self, config: dict) -> dict:
        sys.path.insert(0, config["agent_dir"])  # already the working directory
        module_name, _, attribute = config["entry"].partition(":")
        self.entry = getattr(importlib.import_module(module_name), attribute, None)
        if inspect.isclass(self.entry) and callable(getattr(self.entry, "crew", None)):  # a project made by `crewai create`
            project = self.entry
            self.entry = lambda: project().crew()
        self.first: Crew | None = None
        self.memory_on = bool(config.get("memory"))
        self.tools = from_servers()
        if self.tools or config.get("accepts"):
            from crewai.hooks import register_after_llm_call_hook, register_before_llm_call_hook

            register_before_llm_call_hook(show)
            register_after_llm_call_hook(put_away)
        self.first = await asyncio.to_thread(self.build, config.get("model"))
        self.points = Points(config["checkpoint"]) if "checkpoint_kickoff_event_id" in Crew.model_fields else None  # older versions always begin with the first task
        names = placeholders(self.first)
        filled, takes = bool(self.first.before_kickoff_callbacks), config.get("takes") or []
        if takes and not config.get("input"):  # each field of what comes in fills its placeholder
            if (others := [name for name in names if name not in takes]) and not filled:
                raise Problem(f"Nothing fills the crew's placeholders {', '.join(others)}. Name them under takes in agent.yaml")
            self.input = ""
        else:
            self.input = choose_input(names, config.get("input"), filled)
        warnings = []
        if self.first.memory or any(agent.memory for agent in self.first.agents):
            warnings.append(
                "The crew has memory. All conversations share it, and by default its text is sent to "
                "OpenAI for embeddings"
            )
        return {
            "input": self.input or ", ".join(takes), "output": "the last task", "inputs": names, "outputs": ["raw"], "warnings": warnings,
            "abilities": ["steps", "picture", "usage", *(["again"] if self.points else []), *(["models"] if self.takes_model() else [])],
        }

    def takes_model(self) -> bool:
        return callable(self.entry) and "model" in inspect.signature(self.entry).parameters

    def build(self, model: str | None) -> Crew:
        """A crew no other run uses."""
        crew = self.entry
        if callable(crew):
            crew = crew(model=model) if self.takes_model() else crew()
        if not isinstance(crew, Crew):
            raise Problem("entry must be a Crew, a function that returns one, or a class with a crew method")
        if crew is self.first:
            crew = crew.copy()
        last = crew.tasks[-1] if crew.tasks else None
        if dock_tools.returning and last and not (last.output_json or last.output_pydantic or last.response_model) and dock_tools.returning not in last.expected_output:
            last.expected_output += f"\n\n{dock_tools.returning}"
        if any(task.human_input for task in crew.tasks):
            raise Problem("A task has human_input=True, which waits for a terminal. Remove it")
        if self.tools:
            give(crew, self.tools)
        if getattr(self, "memory_on", False) and not crew.memory:
            crew.memory = True
        # Code can turn these on whatever the environment says. They send the run to CrewAI.
        crew.tracing = crew.share_crew = False
        set_tracing_enabled(False)
        crew.stream = False  # kickoff() would return before the work is done
        return crew

    def describe(self) -> dict:
        crew = self.first
        members = list(crew.agents)
        for task in crew.tasks:
            if task.agent is not None and not any(task.agent is m for m in members):
                members.append(task.agent)

        def place(one, among) -> int | None:
            return next((i for i, other in enumerate(among) if other is one), None)

        in_order = str(getattr(crew.process, "value", crew.process)) == "sequential"
        tasks = []
        for i, task in enumerate(crew.tasks):
            # With no context named, a crew that works in order hands each task the results before it.
            named = isinstance(task.context, list)
            context = [place(t, crew.tasks) for t in task.context] if named else list(range(i)) if in_order else []
            tasks.append({
                "name": task.name or "", "description": task.description, "expected_output": task.expected_output,
                "agent": place(task.agent, members), "context": [c for c in context if c is not None], "named": named,
                "tools": [describe_tool(t) for t in task.tools or []],
            })
        return {"crew": {
            "process": str(getattr(crew.process, "value", crew.process)),
            "members": [
                {"role": m.role, "goal": m.goal, "backstory": m.backstory, "model": str(getattr(m.llm, "model", "") or ""),
                 "tools": [describe_tool(t) for t in m.tools or []]}
                for m in members
            ],
            "tasks": tasks,
        }}

    async def run(self, request: dict, emit) -> None:
        run = Run(emit, request["run"], (lambda kept: self.points.keep(request["run"], request["context"], kept)) if self.points else None, Calls(emit, request))
        text = "\n\n".join(m["text"] for m in request["messages"])

        def work() -> str:
            Run.current.set(run)
            crew = self.build(request.get("model"))
            run.tasks = list(crew.tasks)
            inputs, before = {self.input: text} if self.input else request["data"], {}
            if request.get("again"):
                kept, chosen = self.points.find(request["again"])
                inputs, before = kept["inputs"], go_on(crew, kept, int(chosen))
            run.begin(inputs, before)
            try:
                result = crew.kickoff(inputs=dict(inputs))
            finally:
                crewai_event_bus.flush(timeout=5)  # also what was done before a failure is kept
            return str(getattr(result, "raw", result))

        # In a thread, as a crew blocks. Stop kills this process, which has no other run.
        reply = await asyncio.to_thread(work)
        emit({"type": "done", "reply": reply, "streamed": "", "usage": run.total()})
