"""Pydantic AI adapter: an Agent, whose messages are kept in a file."""

from __future__ import annotations

import base64
import contextlib
import importlib
import inspect
import json
import os
import sqlite3
import sys
import time
from dataclasses import replace

import dock_tools
from _dock_calls import Calls, said
from _dock_memory import Store, tools as memory_tools
from _dock_points import Gone, Points
from pydantic_ai import Agent, DeferredToolRequests, DeferredToolResults, FunctionToolset, Tool, capture_run_messages
from pydantic_ai.messages import (
    BinaryContent,
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    ModelMessagesTypeAdapter,
    PartDeltaEvent,
    PartStartEvent,
    RetryPromptPart,
    TextPart,
    TextPartDelta,
    ThinkingPart,
    ThinkingPartDelta,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_core import to_json

YES = {"y", "yes", "ok", "approve", "approved", "allow", "true"}


class Problem(Exception):
    """Something the author of the agent has to fix."""


def as_text(value) -> str:
    return "" if value is None else value if isinstance(value, str) else to_json(value, fallback=str).decode()


class Kept:
    """The messages of every conversation, and the tool calls that wait for a yes."""

    def __init__(self, path: str) -> None:
        self.file = sqlite3.connect(path)
        self.file.execute("CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, messages BLOB NOT NULL, asks TEXT NOT NULL)")

    def get(self, conversation: str) -> tuple[list, list[str]]:
        found = self.file.execute("SELECT messages, asks FROM conversations WHERE id = ?", (conversation,)).fetchone()
        return (ModelMessagesTypeAdapter.validate_json(found[0]), json.loads(found[1])) if found else ([], [])

    def put(self, conversation: str, messages: bytes, asks: list[str]) -> None:
        with self.file:
            self.file.execute("INSERT OR REPLACE INTO conversations VALUES (?, ?, ?)", (conversation, messages, json.dumps(asks)))


def tools_of(agent: Agent) -> list:
    """The tools written in Python. Those of a server would have to be asked for over the network."""
    return [tool for one in agent.toolsets for tool in (getattr(one, "tools", None) or {}).values() if hasattr(tool, "function_schema")]


def describe_tool(tool) -> dict:
    schema = tool.function_schema.json_schema
    return {"name": tool.name, "description": tool.description or "", "args": [
        {"name": name, "type": str(s.get("type", "any")), "description": s.get("description", ""), "default": repr(s["default"]) if "default" in s else None}
        for name, s in (schema.get("properties") or {}).items()
    ]}


def from_servers() -> list[FunctionToolset]:
    """The tools of the agent's MCP servers."""
    def one(name: str):
        async def use(**arguments) -> str:
            return await dock_tools.use(name, arguments)
        return use

    found = [Tool.from_schema(one(t["name"]), t["name"], t["description"], t["schema"]) for t in dock_tools.offered]
    return [FunctionToolset(found)] if found else []


def pictures() -> dict:
    """The option of a run that shows pictures from tools to the model. The saved conversation keeps only words."""
    try:
        from pydantic_ai.capabilities import AbstractCapability
    except ImportError:  # an older version: its model gets words only
        return {}

    class Pictures(AbstractCapability):
        async def before_model_request(self, ctx, request_context):
            answers = [part for message in request_context.messages for part in message.parts if isinstance(part, ToolReturnPart | UserPromptPart) and isinstance(part.content, str)]
            if any(dock_tools.MARK.search(part.content) for part in answers):
                able = dock_tools.sees(getattr(request_context.model, "model_name", None)) is not False
                shown = {name for found in dock_tools.to_show([part.content for part in answers]).values() for name, _ in found} if able else set()
                request_context.messages = [with_pictures(message, shown, able) for message in request_context.messages]
            return request_context

    return {"capabilities": [Pictures()]}


def with_pictures(message, shown: set[str], able: bool):
    """A copy of a message, with those pictures in what the person sent and in the answers of tools."""
    def one(part):
        if not isinstance(part, ToolReturnPart | UserPromptPart) or not isinstance(part.content, str) or not dock_tools.MARK.search(part.content):
            return part
        if not able:
            return replace(part, content=dock_tools.unseen(part.content))
        mine = [name for name in dict.fromkeys(m.group() for m in dock_tools.MARK.finditer(part.content)) if name in shown]
        shown.difference_update(mine)
        files = [BinaryContent(base64.b64decode(p["data"]), media_type=p["type"]) for name in mine for p in dock_tools.pictures_in(name)]
        return replace(part, content=[part.content, *files]) if files else part

    return replace(message, parts=[one(part) for part in message.parts])


def use_connection() -> None:
    """Its provider for DeepSeek takes the address only from the code, unlike those of other libraries. Without one, it gets that of the connection."""
    address = os.environ.get("DEEPSEEK_BASE_URL")
    if not address:
        return
    try:
        from pydantic_ai.providers.deepseek import DeepSeekProvider
    except ImportError:  # it uses no provider of this protocol
        return
    begin = DeepSeekProvider.__init__
    if "base_url" not in inspect.signature(begin).parameters:
        return  # an older version, whose code has to name the address itself

    def connected(self, **given) -> None:
        begin(self, **(given if given.get("base_url") or given.get("openai_client") else {**given, "base_url": address}))

    DeepSeekProvider.__init__ = connected


def entered(events):
    """Pydantic AI 1 gives the events as a generator, and 2 as something to enter."""
    return events if hasattr(events, "__aenter__") else contextlib.aclosing(events)


def outcome(event):
    """What a tool gave: its name in version 1 is another one."""
    return event.part if hasattr(event, "part") else event.result


def told_of(one) -> list[dict]:
    """A request or an answer of Pydantic AI, as the page shows it."""
    found = [said("system", one.instructions)] if getattr(one, "instructions", None) and one.kind == "request" else []
    roles = {"system-prompt": "system", "user-prompt": "user", "tool-return": "tool", "retry-prompt": "tool"}
    if one.kind == "request":
        for part in one.parts:
            if not hasattr(part, "content"):  # a change of settings, which it puts there too
                continue
            text = part.content if part.part_kind in ("system-prompt", "user-prompt") else as_text(part.content)
            found.append(said(roles.get(part.part_kind, "user"), text, name=getattr(part, "tool_name", None)))
        return found
    text = "".join(part.content for part in one.parts if part.part_kind == "text")
    return [said("assistant", text, [(part.tool_name, part.args) for part in one.parts if part.part_kind == "tool-call"])]


class Heard:
    """Tells of each request once Pydantic AI has it among its messages, as it says nothing itself."""

    def __init__(self, calls: Calls, messages: list, parent: str, model: str) -> None:
        self.calls, self.messages, self.parent, self.model = calls, messages, parent, model
        self.known, self.since = 0, time.time()

    def look(self, now: list) -> None:
        if not self.calls.on:
            return
        for at in range(self.known, len(now)):
            one = now[at]
            if at < len(self.messages):  # from earlier
                continue
            if one.kind == "request":
                self.calls.begin("model", self.model, lambda: [m for before in now[:at + 1] for m in told_of(before)], self.parent, at=self.since)
            elif getattr(one, "state", "") != "interrupted":  # that one ends with the error of the run
                used = one.usage
                self.calls.end("model", lambda: told_of(one), {"input_tokens": used.input_tokens, "output_tokens": used.output_tokens, "cached_tokens": used.cache_read_tokens})
        self.known = len(now)


class Adapter:
    FILES_IN_MESSAGE = True

    async def load(self, config: dict) -> dict:
        use_connection()
        directory = config["agent_dir"]
        os.chdir(directory)
        sys.path.insert(0, directory)
        module, _, self.variable = config["entry"].partition(":")
        self.word, self.entry = config["entry"], getattr(importlib.import_module(module), self.variable, None)
        self.agent = self.build(config.get("model"))
        self.name = self.agent.name or self.variable
        self.more = from_servers()
        if config.get("memory") and config.get("store"):
            self.more = [*self.more, FunctionToolset(tools=list(memory_tools(Store(config["store"]))))]
        self.pictures = pictures() if self.more or config.get("accepts") else {}
        self.kept, self.points = Kept(config["checkpoint"]), Points(config["checkpoint"])
        return {
            "input": "message", "output": "the agent's output", "inputs": ["message"], "outputs": ["output"],
            "abilities": ["steps", "stream", "ask", "keeps", "shared", "picture", "usage", "again", *(["models"] if self.takes_model() else [])],
        }

    def takes_model(self) -> bool:
        return inspect.isfunction(self.entry) and "model" in inspect.signature(self.entry).parameters

    def build(self, model: str | None) -> Agent:
        made = self.entry
        if inspect.isfunction(made):
            made = made(model=model) if self.takes_model() else made()
        if not isinstance(made, Agent):
            raise Problem(f"entry '{self.word}' must be a Pydantic AI Agent, or a function that returns one")
        if made.model is None and (swapped := os.environ.get("DOCK_SWAP")):  # its code leaves the choice to others
            with contextlib.suppress(ImportError):
                from pydantic_ai.models.openai import OpenAIChatModel
                made.model = OpenAIChatModel(swapped)
        return made

    def describe(self) -> dict:
        agent, name = self.agent, self.name
        texts = [one.instruction for one in getattr(agent, "_instructions", ()) if isinstance(getattr(one, "instruction", None), str)]
        texts += [text for text in getattr(agent, "_system_prompts", ()) if isinstance(text, str)]
        model = agent.model
        nodes = [{"id": "__start__", "kind": "start"}, {
            "id": name, "kind": "agent", "about": getattr(agent, "description", None) or "",
            "sub": model if isinstance(model, str) else str(getattr(model, "model_name", "") or "no model"),
            "prompts": [{"name": "Instructions", "text": text} for text in texts],
        }]
        edges = [{"from": "__start__", "to": name}]
        if tools := [*map(describe_tool, tools_of(agent)), *map(dock_tools.described, dock_tools.offered)]:
            nodes.append({"id": f"{name} tools", "title": "Tools", "kind": "tools", "tools": tools})
            edges += [{"from": name, "to": f"{name} tools", "conditional": True}, {"from": f"{name} tools", "to": name}]
        return {"graph": {"nodes": [*nodes, {"id": "__end__", "kind": "end"}], "edges": [*edges, {"from": name, "to": "__end__"}]}}

    async def run(self, request: dict, emit) -> None:
        agent, name = self.build(request.get("model")), self.name
        messages, asks = self.kept.get(request["context"])
        text = "\n\n".join(m["text"] for m in request["messages"])
        options: dict = {"instructions": dock_tools.returning} if dock_tools.returning and agent.output_type is str else {}
        calls: int | None = None  # how many messages there are, when it begins with the tools that the last one asks for
        if request.get("again"):
            messages, prompt, calls = self.before_step(request["again"])
        elif request.get("resume") and asks:
            calls = len(messages)
            yes = text.strip().lower() in YES
            options["deferred_tool_results"], prompt = DeferredToolResults(approvals={call: yes for call in asks}), None
        else:
            if asks:  # nobody answered: that message and what came of it are left out
                messages = self.before_question(messages)
            if not messages and request.get("history"):
                text = f"Earlier in this conversation:\n{request['history']}\n\nNew message:\n{text}"
            prompt = text
        if any(tool.requires_approval for tool in tools_of(agent)):
            options["output_type"] = [agent.output_type, DeferredToolRequests]

        open_: dict[str, str] = {}  # tool call -> step
        count, streamed, whole = 0, "", False
        me, at = f"{request['run']}.0", {"0": calls} if calls else {}  # by the number of a step: how many messages it begins with
        begun = {"prompt": prompt, "before": len(messages)} if not calls else {"prompt": None, "before": calls}
        emit({"type": "step", "node": name, "id": me, "path": name, "state": "running", "got": prompt})
        told: list = []
        heard = Heard(Calls(emit, request), messages, me, str(getattr(agent.model, "model_name", None) or agent.model or "model"))
        try:
            with capture_run_messages() as told:
                async with entered(agent.run_stream_events(prompt, message_history=messages or None, toolsets=self.more or None, **self.pictures, **options)) as events:
                    async for event in events:
                        piece = ""
                        heard.look(told)
                        if isinstance(event, FunctionToolResultEvent):
                            heard.since = time.time()
                        if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart):
                            whole = whole or bool(streamed)
                            piece = event.part.content
                        elif isinstance(event, PartDeltaEvent) and isinstance(event.delta, TextPartDelta):
                            piece = event.delta.content_delta
                        elif isinstance(event, PartStartEvent) and isinstance(event.part, ThinkingPart) and event.part.content:
                            emit({"type": "thought", "text": event.part.content})
                        elif isinstance(event, PartDeltaEvent) and isinstance(event.delta, ThinkingPartDelta) and event.delta.content_delta:
                            emit({"type": "thought", "text": event.delta.content_delta})
                        elif isinstance(event, FunctionToolCallEvent):
                            count += 1
                            open_[event.part.tool_call_id] = step = f"{request['run']}.{count}"
                            at[str(count)] = len(told)
                            if dock_tools.shown(event.part.tool_name):
                                emit({"type": "used", "id": event.part.tool_call_id, "name": event.part.tool_name, "arguments": event.part.args_as_dict()})
                            emit({"type": "node", "node": event.part.tool_name, "id": step, "path": f"{name} tools", "state": "running", "parent": me, "again": True, "got": event.part.args})
                        elif isinstance(event, FunctionToolResultEvent) and (step := open_.pop((gave := outcome(event)).tool_call_id, None)):
                            failed = isinstance(gave, RetryPromptPart)
                            if dock_tools.shown(gave.tool_name or ""):
                                emit({"type": "used", "id": gave.tool_call_id, "result": f"Error: {as_text(gave.content)}" if failed else gave.content})
                            emit({"type": "node", "id": step, "state": "failed" if failed else "done", "gave": gave.content})
                        if piece and not whole:
                            streamed += piece
                            emit({"type": "token", "text": piece})
                    result = events.result if hasattr(events, "result") else event.result  # in version 1 it is the last event
                    heard.look(told)
        except BaseException as error:
            heard.look(told)
            heard.calls.end("model", lambda text=str(error): text, state="failed" if isinstance(error, Exception) else "stopped")
            for step in [*open_.values(), me]:
                emit({"type": "node", "id": step, "state": "failed" if isinstance(error, Exception) else "stopped"})
            raise
        finally:
            known = [*told[:max([begun["before"], *at.values()])]] or messages
            self.points.keep(request["run"], request["context"], {**begun, "messages": json.loads(ModelMessagesTypeAdapter.dump_json(known)), "at": at})
        spent = result.usage() if callable(result.usage) else result.usage
        usage = {"input_tokens": spent.input_tokens, "output_tokens": spent.output_tokens, "cached_tokens": spent.cache_read_tokens}
        output = result.output
        if isinstance(output, DeferredToolRequests):
            if output.calls or not output.approvals:
                raise Problem(f"The tool {output.calls[0].tool_name if output.calls else ''} is run elsewhere, which does not work here")
            for step in [*open_.values(), me]:
                emit({"type": "node", "id": step, "state": "waiting"})
            self.kept.put(request["context"], result.all_messages_json(), [call.tool_call_id for call in output.approvals])
            wanted = [f"{c.tool_name} ({', '.join(f'{k}: {as_text(v)}' for k, v in c.args_as_dict().items())})".replace(" ()", "") for c in output.approvals]
            emit({"type": "interrupt", **dock_tools.permission(f"Allow {' and '.join(wanted)}?"), "usage": usage})
            return
        self.kept.put(request["context"], result.all_messages_json(), [])
        for step in [*open_.values(), me]:
            emit({"type": "node", "id": step, "state": "done", **({"gave": output} if step == me else {})})
        emit({"type": "done", "reply": as_text(output), "streamed": streamed, "usage": usage})

    def before_step(self, again: dict) -> tuple[list, str | None, int | None]:
        """The messages to begin with, and either what the person wrote or how many messages there are, when the last asks for tools."""
        kept, number = self.points.find(again)
        messages, calls = ModelMessagesTypeAdapter.validate_json(json.dumps(kept["messages"])), kept["at"].get(number)
        if calls is not None:
            return messages[:calls], None, calls
        if number != "0":
            raise Gone
        return messages[:kept["before"]], kept["prompt"], None

    @staticmethod
    def before_question(messages: list) -> list:
        """The messages without the last thing a person wrote and all that followed."""
        for i in range(len(messages) - 1, -1, -1):
            if any(getattr(part, "part_kind", "") == "user-prompt" for part in getattr(messages[i], "parts", ())):
                return messages[:i]
        return []
