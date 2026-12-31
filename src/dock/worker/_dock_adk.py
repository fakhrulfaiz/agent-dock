"""Google ADK adapter: an agent, a tree of agents, or a Workflow, with its sessions in a file."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import contextvars
import importlib
import inspect
import json
import os
import sys
import textwrap
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", module=r"google\.adk")  # that parts of it are new or old; not for the person

import dock_tools
from _dock_calls import Calls, States, said
from _dock_memory import Store, tools as memory_tools
from _dock_points import Gone
from google.adk.agents import BaseAgent, LlmAgent, LoopAgent, ParallelAgent, SequentialAgent
from google.adk.agents.run_config import RunConfig, StreamingMode
from google.adk.apps import App
from google.adk.events import Event, EventActions
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.runners import Runner
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.function_tool import FunctionTool
from google.adk.workflow import START, Workflow
from google.genai import types

try:  # a tool that blocks would hold up every other conversation, so it gets a thread
    from google.adk.utils._sync_runner import use_sync_callable_runner
except ImportError:  # another version of ADK; there such tools run as ADK runs them
    use_sync_callable_runner = None

try:
    from google.adk.apps import ResumabilityConfig
except ImportError:  # an older version, which cannot go on in the middle of a run
    ResumabilityConfig = None

try:
    from google.adk.memory import BaseMemoryService
    from google.adk.memory.base_memory_service import SearchMemoryResponse
    from google.adk.memory.memory_entry import MemoryEntry
except ImportError:
    BaseMemoryService = None


class SqliteMemoryService(BaseMemoryService if BaseMemoryService is not None else object):
    """Persistent SQLite MemoryService backed by the agent's isolated store.sqlite3."""

    def __init__(self, store: Store) -> None:
        self.store = store

    async def add_session_to_memory(self, session) -> None:
        ns = f"adk:{getattr(session, 'user_id', USER)}"
        for idx, event in enumerate(getattr(session, "events", ()) or ()):
            content = getattr(event, "content", None)
            parts = getattr(content, "parts", None) or ()
            text = " ".join(p.text for p in parts if getattr(p, "text", None) and not getattr(p, "thought", False)).strip()
            if not text:
                continue
            key = f"{getattr(session, 'id', 'session')}:{idx}"
            self.store.set(key, {"author": getattr(event, "author", ""), "text": text}, namespace=ns)

    async def search_memory(self, *, app_name: str, user_id: str, query: str):
        ns = f"adk:{user_id}"
        items = self.store.search(query=query, namespace=ns) + self.store.search(query=query, namespace="default")
        entries = []
        for item in items[:20]:
            val = item["value"]
            text = val.get("text") if isinstance(val, dict) and "text" in val else as_text(val)
            author = val.get("author", "") if isinstance(val, dict) else ""
            entries.append(MemoryEntry(content=types.Content(role="user", parts=[types.Part(text=text)]), author=author or None))
        return SearchMemoryResponse(memories=entries)


USER, APP = "person", "dock"
ASKS = {"adk_request_input", "adk_request_confirmation"}
YES = {"y", "yes", "ok", "approve", "approved", "allow", "true"}
FLOWS = (SequentialAgent, ParallelAgent, LoopAgent)


class Problem(Exception):
    """Something the author of the agent has to fix."""


def as_text(value) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)


def text_of(event) -> str:
    parts = event.content.parts if event.content and event.content.parts else []
    return "".join(p.text for p in parts if p.text and not p.thought)


# ---------- the picture ----------


def describe_tool(tool) -> dict:
    if isinstance(tool, ServerTool):
        return dock_tools.described(tool.about)
    if not isinstance(tool, BaseTool):
        if not callable(tool):  # a set of tools, which may have to be asked for over the network
            return {"name": type(tool).__name__, "description": "", "args": []}
        tool = FunctionTool(tool)
    arguments = []
    try:
        about = tool._get_declaration()
        schema = about.parameters_json_schema or (about.parameters.model_dump(exclude_none=True, mode="json") if about.parameters else {})
        arguments = [
            {"name": name, "type": str(s.get("type", "any")).lower(), "description": s.get("description") or "",
             "default": repr(s["default"]) if s.get("default") is not None else None}
            for name, s in (schema.get("properties") or {}).items()
        ]
    except Exception:
        pass
    return {"name": tool.name, "description": inspect.cleandoc(tool.description or ""), "args": arguments}


def show(request) -> None:
    """Puts the pictures from tools into a request to the model. The saved conversation keeps only words."""
    texts = [
        "\n".join(as_text(p.function_response.response) if p.function_response else p.text for p in content.parts or [] if p.function_response or content.role == "user" and dock_tools.MARK.search(p.text or "")) or None
        for content in request.contents
    ]
    if not any(dock_tools.MARK.search(text or "") for text in texts):
        return
    if dock_tools.sees(str(request.model or "")) is False:
        request.contents = [content if text is None else unseen(content) for content, text in zip(request.contents, texts)]
        return
    shown = dock_tools.to_show(texts)
    request.contents = [one for at, content in enumerate(request.contents) for one in (content, *([types.Content(role="user", parts=[
        part for name, picture in shown[at] for part in (types.Part(text=name), types.Part.from_bytes(data=base64.b64decode(picture["data"]), mime_type=picture["type"]))
    ])] if at in shown else []))]


def unseen(content):
    content = content.model_copy(deep=True)
    for part in content.parts:
        if part.text:
            part.text = dock_tools.unseen(part.text)
        if part.function_response and part.function_response.response:
            part.function_response.response = {k: dock_tools.unseen(v) if isinstance(v, str) else v for k, v in part.function_response.response.items()}
    return content


class ServerTool(BaseTool):
    """A tool of one of the agent's MCP servers."""

    def __init__(self, about: dict) -> None:
        super().__init__(name=about["name"], description=about["description"])
        self.about = about

    def _get_declaration(self) -> types.FunctionDeclaration:
        return types.FunctionDeclaration(name=self.name, description=self.description, parameters_json_schema=self.about["schema"])

    async def run_async(self, *, args: dict, tool_context) -> str:
        return await dock_tools.use(self.name, args)


def everyone(agent, seen: set | None = None) -> list[LlmAgent]:
    """Every agent with a model in this one, itself included."""
    seen = set() if seen is None else seen
    if id(agent) in seen:
        return []
    seen.add(id(agent))
    inside = list(getattr(agent, "sub_agents", None) or ())
    if isinstance(agent, Workflow) and agent.graph:
        inside += [node for edge in agent.graph.edges for node in (edge.from_node, edge.to_node)]
    return [*([agent] if isinstance(agent, LlmAgent) else []), *(one for other in inside for one in everyone(other, seen))]


def model_name(agent) -> str:
    model = agent.model
    return model if isinstance(model, str) else str(getattr(model, "model", "") or type(model).__name__)


class Picture:
    """Nodes and lines, and the place of each agent by its name."""

    def __init__(self, root, directory: Path) -> None:
        self.directory, self.places = directory, {}
        self.graph = self.flow(root, "") if isinstance(root, (*FLOWS, Workflow)) else self.around(root)

    def around(self, agent) -> dict:
        nodes, edges = [{"id": "__start__", "kind": "start"}], [{"from": "__start__", "to": agent.name}]
        self.put(agent, "", nodes, edges, "__end__")
        return {"nodes": [*nodes, {"id": "__end__", "kind": "end"}], "edges": edges}

    def put(self, agent, above: str, nodes: list, edges: list, end: str | None) -> None:
        """One agent or node with its tools and the agents it can hand over to; a line leads on from each to `end`."""
        name = agent.name
        self.places[name] = above + name
        if isinstance(agent, (*FLOWS, Workflow)):
            nodes.append({"id": name, "kind": "graph", "graph": self.flow(agent, f"{above}{name}:")})
        elif isinstance(agent, LlmAgent):
            texts = [("Instructions", agent.instruction), ("For all agents", agent.global_instruction)]
            nodes.append({
                "id": name, "kind": "agent", "sub": model_name(agent), "about": agent.description or "",
                "prompts": [{"name": label, "text": text} for label, text in texts if isinstance(text, str) and text],
            })
            if agent.tools:
                nodes.append({"id": f"{name} tools", "title": "Tools", "kind": "tools", "tools": [describe_tool(t) for t in agent.tools]})
                edges += [{"from": name, "to": f"{name} tools", "conditional": True}, {"from": f"{name} tools", "to": name}]
        else:
            nodes.append({"id": name, "kind": "step", **self.function(agent)})
        if end:
            edges.append({"from": name, "to": end})
        for one in () if isinstance(agent, (*FLOWS, Workflow)) else getattr(agent, "sub_agents", ()):
            edges.append({"from": name, "to": one.name, "conditional": True, "label": "hands over"})
            self.put(one, above, nodes, edges, end)

    def flow(self, agent, above: str) -> dict:
        nodes, edges = [{"id": "__start__", "kind": "start"}], []
        if isinstance(agent, Workflow):
            there = {}
            for edge in agent.graph.edges if agent.graph else ():
                for one in (edge.from_node, edge.to_node):
                    if one is not START and one.name not in there:
                        there[one.name] = one
                        self.put(one, above, nodes, edges, None)
                routes = edge.route if isinstance(edge.route, list) else [edge.route] if edge.route is not None else []
                edges.append({"from": "__start__" if edge.from_node is START else edge.from_node.name, "to": edge.to_node.name,
                              "conditional": bool(routes), "label": ", ".join(map(str, routes))})
            goes_on = {e["from"] for e in edges if not e["to"].endswith(" tools")}
            edges += [{"from": name, "to": "__end__"} for name in there if name not in goes_on]
        else:
            before, together = "__start__", isinstance(agent, ParallelAgent)
            for one in agent.sub_agents:
                edges.append({"from": before, "to": one.name})
                self.put(one, above, nodes, edges, "__end__" if together else None)
                before = before if together else one.name
            if not together:
                edges.append({"from": before, "to": "__end__"})
                if isinstance(agent, LoopAgent) and agent.sub_agents:
                    times = f"up to {agent.max_iterations} times" if agent.max_iterations else "again"
                    edges.append({"from": before, "to": agent.sub_agents[0].name, "conditional": True, "label": times})
        return {"nodes": [*nodes, {"id": "__end__", "kind": "end"}], "edges": edges}

    def function(self, node) -> dict:
        function = getattr(node, "_func", None)
        if function is None:
            return {"sub": type(node).__name__}
        try:
            path = Path(inspect.getsourcefile(function)).resolve().relative_to(self.directory.resolve())
            lines, line = inspect.getsourcelines(function)
        except (TypeError, ValueError, OSError):
            return {"kind": "function"}
        return {"kind": "function", "file": path.as_posix(), "line": line, "source": textwrap.dedent("".join(lines))}


def final_agents(agent) -> list[str]:
    """Whose words are the reply. Several only when they work side by side at the end."""
    if isinstance(agent, ParallelAgent):
        return [name for one in agent.sub_agents for name in final_agents(one)]
    if isinstance(agent, (SequentialAgent, LoopAgent)):
        return final_agents(agent.sub_agents[-1]) if agent.sub_agents else []
    if isinstance(agent, Workflow):
        edges = agent.graph.edges if agent.graph else []
        first = {e.from_node.name for e in edges}
        return [name for name, one in {e.to_node.name: e.to_node for e in edges if e.to_node.name not in first}.items() for name in final_agents(one)]
    return [agent.name]


def replies(name: str, final: list[str], places: dict[str, str], first: str) -> bool:
    """Whether it is the last agent, or one that it hands over to."""
    return name in final or len(final) == 1 and ":" not in places.get(name, ":") and final[0] == first


# ---------- running again from a step ----------


def chain_of(root) -> list[str]:
    """The agents of a chain or a loop, which goes on with the one it is told."""
    return [one.name for one in root.sub_agents] if isinstance(root, (SequentialAgent, LoopAgent)) else []


def can_begin(root, agent, path: str) -> bool:
    """Whether ADK can go on with this agent or node: not inside a flow that is itself a part of something."""
    if isinstance(root, LlmAgent):
        return ":" not in path and isinstance(agent, LlmAgent)
    return agent is root or agent.name in chain_of(root) or isinstance(root, (ParallelAgent, Workflow)) and ":" not in path


def before_step(root, events: list, step: str) -> tuple[list, str, int]:
    """The events before a step, copied, with a word for ADK on where to go on. Then the name of its agent and the round of a loop."""
    try:
        at, times, name, _ = step.split(".", 3)
        if isinstance(root, Workflow):
            invocation, _, path = at.partition("/")
            there = [i for i, one in enumerate(events) if one.invocation_id == invocation]
            cut = next((i for i in there if f"{events[i].node_info.path}/".startswith(f"{path}/")), there[-1] + 1 if there else 0)
        else:
            cut = next(i for i, one in enumerate(events) if one.id == at) + 1
            invocation = events[cut - 1].invocation_id
            if isinstance(root, ParallelAgent):  # all of them once more
                cut = next(i for i, one in enumerate(events) if one.invocation_id == invocation) + 1
        if not cut:
            raise Gone
    except (ValueError, StopIteration):
        raise Gone from None
    copied = [one.model_copy(deep=True) for one in events[:cut]]
    for one in copied:  # what all conversations share is as it is now
        one.actions.state_delta = {k: v for k, v in one.actions.state_delta.items() if not k.startswith(("user:", "app:", "temp:"))}
    if isinstance(root, (SequentialAgent, LoopAgent)):
        if name not in chain_of(root):
            raise Gone
        where = {"current_sub_agent": name, **({"times_looped": int(times)} if isinstance(root, LoopAgent) else {})}
        mark = Event(invocation_id=invocation, author=root.name, actions=EventActions(agent_state=where))
        calls = bool(copied[-1].get_function_calls())  # a tool of the agent: its call has to stay the last event
        mark.timestamp = (copied[-2].timestamp + copied[-1].timestamp) / 2 if calls else copied[-1].timestamp + 1e-6  # they are kept in the order of time
        copied.insert(len(copied) - calls, mark)
    return copied, name, int(times)


# ---------- a run ----------


def told(content) -> dict:
    """A message of ADK, as the page shows it."""
    parts = (content.parts or []) if hasattr(content, "parts") else []
    answers = [part.function_response for part in parts if part.function_response]
    texts = [part.text for part in parts if part.text and not part.thought] + ["[picture]" for part in parts if part.inline_data] + [as_text(words_of(one.response)) for one in answers]
    role = "tool" if answers else "assistant" if getattr(content, "role", "") == "model" else "user"
    return said(role, "\n".join(texts), [(part.function_call.name, part.function_call.args) for part in parts if part.function_call], answers[0].name if answers else None)


class Steps(BasePlugin):
    """Says when an agent or a tool starts and ends, and shows pictures to the model."""

    def __init__(self, emit, places: dict[str, str], root, calls: Calls, begins: tuple[str, int] | None = None) -> None:
        super().__init__(name="dock_steps")
        self.calls = calls
        self.emit, self.places, self.root = emit, places, root
        self.around = chain_of(root)[:1] if isinstance(root, LoopAgent) else []  # who begins a round
        self.times = begins[1] - (begins[0] in self.around) if begins else -len(self.around)
        self.open: dict[tuple, tuple[str, str]] = {}  # (kind, name, branch or call) -> (id, path)
        self.count = 0
        self.latest: dict[str, str] = {}  # the last step of each agent, and that of each call of a tool
        self.heard: dict[str, str] = {}  # by agent: the last words before its first request to a model
        self.wrote: dict[str, str] = {}  # and the last ones it got back
        self.asked = False  # a person has to answer before it goes on

    def start(self, key: tuple, name: str, path: str, parent: str | None = None, after: str = "", agent: str = "", **more) -> None:
        """`after` is the event it comes after, or its place in a Workflow. With the round and the agent it is all it takes to begin with it again."""
        self.count += 1
        step = f"{after}.{self.times}.{agent or name}.{self.count}"
        if parent is None and ":" in path:
            above = path.rsplit(":", 1)[0]
            parent = next((i for i, p in reversed(self.open.values()) if p == above), None)
        self.open[key] = (step, path)
        self.latest[key[1] if key[0] == "agent" else str(key[2])] = step
        self.emit({"type": "node" if key[0] == "tool" or ":" in path else "step", "node": name, "id": step, "path": path, "state": "running",
                   **({"parent": parent} if parent else {}), **more})

    def end(self, key: tuple, state: str = "done", **more) -> None:
        if key in self.open:
            if key[0] == "agent":
                more |= {"got": self.heard.pop(key[1], None), "gave": self.wrote.pop(key[1], None)}
            self.emit({"type": "node", "id": self.open.pop(key)[0], "state": state, **more})

    def of_agent(self, name: str) -> str | None:
        return next((i for key, (i, _) in reversed(self.open.items()) if key[:2] == ("agent", name)), None)

    def close(self, state: str) -> None:
        for key in reversed(list(self.open)):
            self.end(key, state)

    async def before_agent_callback(self, *, agent, callback_context):
        if path := self.places.get(agent.name):
            above = getattr(agent, "parent_agent", None)
            parent = self.of_agent(above.name) if above is not None and isinstance(above, LlmAgent) else None
            context = callback_context._invocation_context
            self.times += agent.name in self.around and agent.parent_agent is self.root
            if isinstance(self.root, Workflow):
                after = f"{context.invocation_id}/{getattr(callback_context, 'node_path', '')}"
            else:
                after = context.session.events[-1].id if context.session.events else ""
            self.start(("agent", agent.name, context.branch), agent.name, path, parent, after, again=can_begin(self.root, agent, path))

    async def after_agent_callback(self, *, agent, callback_context):
        self.end(("agent", agent.name, callback_context._invocation_context.branch), "waiting" if self.asked else "done")

    async def before_model_callback(self, *, callback_context, llm_request):
        words = [part.text for part in (llm_request.contents[-1].parts or []) if part.text] if llm_request.contents else []
        self.heard.setdefault(callback_context.agent_name, "\n".join(words))
        if dock_tools.returning and replies(callback_context.agent_name, final_agents(self.root), self.places, self.root.name) and not llm_request.config.response_schema:
            llm_request.append_instructions([dock_tools.returning])
        show(llm_request)
        name, system = callback_context.agent_name, getattr(llm_request.config, "system_instruction", None)
        self.calls.begin(name, llm_request.model, lambda: [*([said("system", system if isinstance(system, str) else told(system)["text"])] if system else []), *map(told, llm_request.contents)], self.of_agent(name))

    async def on_model_error_callback(self, *, callback_context, llm_request, error):
        self.calls.end(callback_context.agent_name, lambda: str(error), state="failed")

    async def after_model_callback(self, *, callback_context, llm_response):
        if not llm_response.partial and llm_response.content and (words := "".join(part.text for part in llm_response.content.parts or [] if part.text and not part.thought)):
            self.wrote[callback_context.agent_name] = words
        if not llm_response.partial:
            used, failed = Usage(), llm_response.error_code and not llm_response.content
            used.seen += [llm_response.usage_metadata] if llm_response.usage_metadata else []
            self.calls.end(callback_context.agent_name, lambda: llm_response.error_message or str(llm_response.error_code) if failed else [told(llm_response.content)], used.total(), "failed" if failed else "done")

    async def before_tool_callback(self, *, tool, tool_args, tool_context):
        if dock_tools.shown(tool.name):
            self.emit({"type": "used", "id": str(tool_context.function_call_id), "name": tool.name, "arguments": tool_args})
        if (name := tool_context.agent_name) in self.places:
            self.start(("tool", tool.name, tool_context.function_call_id), tool.name, f"{self.places[name]} tools", self.of_agent(name),
                       self.asked_in(tool_context), name, again=isinstance(self.root, LlmAgent) and ":" not in self.places[name] or name in chain_of(self.root), got=tool_args)

    @staticmethod
    def asked_in(context) -> str:
        """The event in which the model asked for this tool."""
        events = context._invocation_context.session.events
        return next((e.id for e in reversed(events) if any(c.id == context.function_call_id for c in e.get_function_calls())), "")

    async def after_tool_callback(self, *, tool, tool_args, tool_context, result):
        waiting = bool(getattr(tool_context.actions, "requested_tool_confirmations", None))
        self.asked = self.asked or waiting
        if dock_tools.shown(tool.name):
            self.emit({"type": "used", "id": str(tool_context.function_call_id), "result": "It waits for an answer" if waiting else words_of(result)})
        self.end(("tool", tool.name, tool_context.function_call_id), "waiting" if waiting else "done", gave=None if waiting else result)

    async def on_tool_error_callback(self, *, tool, tool_args, tool_context, error):
        if dock_tools.shown(tool.name):
            self.emit({"type": "used", "id": str(tool_context.function_call_id), "result": f"Error: {error}"})
        self.end(("tool", tool.name, tool_context.function_call_id), "failed")

    def seen(self, event) -> None:
        """Nodes of a Workflow that are no agents are only heard of when they have ended."""
        path = [part.split("@")[0] for part in event.node_info.path.split("/")]
        name = path[-1]
        if len(path) < 2 or name not in self.places or self.of_agent(name) or (event.output is None and not event.get_function_calls()):
            return
        self.start(("node", name, None), name, self.places[name], after=f"{event.invocation_id}/{event.node_info.path}", again=":" not in self.places[name])
        self.end(("node", name, None), "waiting" if event.long_running_tool_ids else "done", gave=event.output)


def words_of(result):
    """What a tool answered. ADK puts what is no object into one."""
    return result["result"] if isinstance(result, dict) and list(result) == ["result"] else result


class Usage:
    def __init__(self) -> None:
        self.seen: list = []

    def total(self) -> dict | None:
        if not self.seen:
            return None
        add = lambda name: sum(getattr(u, name, None) or 0 for u in self.seen)
        return {"input_tokens": add("prompt_token_count"), "output_tokens": add("candidates_token_count") + add("thoughts_token_count"),
                "cached_tokens": add("cached_content_token_count")}


def question_of(call) -> dict:
    given = call.args or {}
    if call.name == "adk_request_input":
        return {"question": as_text(given.get("message")) or "It needs an answer to go on"}
    original = given.get("originalFunctionCall") or {}
    values = ", ".join(f"{k}: {as_text(v)}" for k, v in (original.get("args") or {}).items())
    return dock_tools.permission(f"Allow {original.get('name', 'this tool')}{f' ({values})' if values else ''}?")


async def in_thread(function, arguments: dict):
    context = contextvars.copy_context()

    def call():
        with use_sync_callable_runner(None):
            return function(**arguments)

    return await asyncio.get_running_loop().run_in_executor(None, lambda: context.run(call))


async def in_threads(stream):
    with use_sync_callable_runner(in_thread) if use_sync_callable_runner else contextlib.nullcontext():
        async for event in stream:
            yield event


class Adapter:
    FILES_IN_MESSAGE = True

    async def load(self, config: dict) -> dict:
        directory = config["agent_dir"]
        os.chdir(directory)
        sys.path.insert(0, directory)
        module, _, name = config["entry"].partition(":")
        self.entry, self.word = getattr(importlib.import_module(module), name, None), config["entry"]
        self.memory_on = bool(config.get("memory"))
        self.memory_store = Store(config["store"]) if config.get("store") else None
        root = self.build(config.get("model")).root_agent
        uses_memory = any(getattr(t, "name", "") in ("load_memory", "preload_memory") for a in everyone(root) for t in getattr(a, "tools", ()))
        self.memory_service = SqliteMemoryService(self.memory_store) if BaseMemoryService is not None and self.memory_store is not None and (self.memory_on or uses_memory) else None
        self.picture = Picture(root, Path(directory))
        self.sessions = SqliteSessionService(config["checkpoint"])
        return {
            "input": "message", "output": "the last agent's words", "inputs": ["message"], "outputs": ["text"],
            "abilities": ["steps", "stream", "ask", "keeps", "shared", "picture", "usage", *(["again"] if ResumabilityConfig else []), *(["models"] if self.takes_model() else [])],
        }

    def takes_model(self) -> bool:
        return inspect.isfunction(self.entry) and "model" in inspect.signature(self.entry).parameters

    def build(self, model: str | None) -> App:
        made = self.entry
        if inspect.isfunction(made):
            made = made(model=model) if self.takes_model() else made()
        for agent in everyone(made.root_agent if isinstance(made, App) else made) if dock_tools.offered else ():
            if not any(isinstance(tool, ServerTool) for tool in agent.tools):
                agent.tools = [*agent.tools, *map(ServerTool, dock_tools.offered)]
        if getattr(self, "memory_on", False) and getattr(self, "memory_store", None) is not None:
            mem_tools = [FunctionTool(fn) for fn in memory_tools(self.memory_store)]
            for agent in everyone(made.root_agent if isinstance(made, App) else made):
                have = {getattr(t, "name", "") for t in agent.tools}
                if not (have & {"load_memory", "preload_memory", "remember"}):
                    agent.tools = [*agent.tools, *mem_tools]
        if isinstance(made, App):
            return made
        if not isinstance(made, (BaseAgent, Workflow)):
            raise Problem(f"entry '{self.word}' must be an ADK agent, a Workflow, an App, or a function that returns one")
        return App(name=APP, root_agent=made)

    def describe(self) -> dict:
        return {"graph": self.picture.graph}

    async def pending(self, session) -> list:
        """Questions nobody has answered yet."""
        calls, answered = [], set()
        for event in session.events if session else ():
            if event.actions.rewind_before_invocation_id:
                calls = []
            calls += [c for c in event.get_function_calls() if c.name in ASKS and c.id in (event.long_running_tool_ids or ())]
            answered |= {r.id for r in event.get_function_responses()}
        return [c for c in calls if c.id not in answered]

    async def run(self, request: dict, emit) -> None:
        app = self.build(request.get("model"))
        usage, who, again, known = Usage(), {"user_id": USER, "session_id": request["context"]}, request.get("again"), set()
        if again:
            earlier = await self.sessions.get_session(app_name=app.name, user_id=USER, session_id=again["context"])
            copied, *begins = before_step(app.root_agent, earlier.events if earlier else [], again["step"])
            if begins[0] not in self.picture.places:
                raise Gone
            made = await self.sessions.create_session(app_name=app.name, **who)
            for event in copied:
                await self.sessions.append_event(made, event)
            going = {"invocation_id": copied[-1].invocation_id}
            if isinstance(app.root_agent, Workflow):  # it says again what the nodes before gave
                known = {e.node_info.path for e in copied if e.invocation_id == copied[-1].invocation_id and e.node_info.path}
        steps = Steps(emit, self.picture.places, app.root_agent, Calls(emit, request), begins if again else None)
        app = app.model_copy(update={"plugins": [*app.plugins, steps], **({"resumability_config": ResumabilityConfig(is_resumable=True)} if again else {})})
        runner = Runner(app=app, session_service=self.sessions, memory_service=self.memory_service, auto_create_session=True)
        text = "\n\n".join(m["text"] for m in request["messages"])
        session = await self.sessions.get_session(app_name=runner.app_name, **who)
        waiting = await self.pending(session)
        if again:
            pass
        elif request.get("resume") and waiting:
            call = waiting[0]
            answer = {"confirmed": text.strip().lower() in YES} if call.name == "adk_request_confirmation" else {"result": text}
            going = {"new_message": types.Content(role="user", parts=[types.Part(function_response=types.FunctionResponse(id=call.id, name=call.name, response=answer))])}
        else:
            if session and session.events and not self.complete(session.events):
                # Left halfway by a stop or a failure: a model would trip over a call without its result.
                await runner.rewind_async(**who, rewind_before_invocation_id=session.events[-1].invocation_id)
            if not (session and session.events) and request.get("history"):
                text = f"Earlier in this conversation:\n{request['history']}\n\nNew message:\n{text}"
            going = {"new_message": types.Content(role="user", parts=[types.Part(text=text)])}

        state = dict(session.state) if session else {}
        if "new_message" in going and (changed := {name: value for name, value in (request.get("page") or {}).items() if request["seen"](state.get(name)) != value}):
            state |= changed
            going["state_delta"] = changed
            emit({"type": "state", "values": state})
        states = States(emit, request)
        states.now(state)

        final = final_agents(app.root_agent)
        agents = final if len(final) > 1 else None
        replies: dict[str, str] = {}
        streamed, whole, asks, failed = "", False, [], None
        stream = runner.run_async(**who, **going, run_config=RunConfig(streaming_mode=StreamingMode.SSE))
        try:
            async for event in in_threads(stream):
                if event.author == "user" or event.author == app.root_agent.name and event.node_info.path in known:
                    continue
                words = text_of(event)
                if event.partial:
                    if thought := "".join(part.text for part in (event.content.parts if event.content else None) or [] if part.text and part.thought):
                        emit({"type": "thought", "text": thought})
                    if words and not whole and agents is None and self.speaks(event.author, final):
                        streamed += words
                        emit({"type": "token", "text": words})
                    continue
                whole = whole or bool(streamed)
                steps.seen(event)
                if event.actions.state_delta:
                    state |= event.actions.state_delta
                    by = [event.author, *(str(one.id) for one in event.get_function_responses())]
                    states.now(state, [steps.latest[one] for one in by if one in steps.latest])
                    if dock_tools.shows["state"]:
                        emit({"type": "state", "values": state})
                if event.usage_metadata:
                    usage.seen.append(event.usage_metadata)
                asks += [c for c in event.get_function_calls() if c.name in ASKS and c.id in (event.long_running_tool_ids or ())]
                if event.error_code and not words:
                    failed = event.error_message or str(event.error_code)
                elif event.is_final_response() and (words or event.output is not None):
                    failed = None
                    replies.pop(event.author, None)
                    replies[event.author] = words or as_text(event.output)
        except BaseException as error:
            steps.close("failed" if isinstance(error, Exception) else "stopped")
            raise
        if asks:
            steps.close("waiting")
            emit({"type": "interrupt", **question_of(asks[0]), "usage": usage.total()})
            return
        if failed:
            steps.close("failed")
            raise RuntimeError(failed)
        steps.close("done")
        together = [replies[name] for name in agents or () if name in replies]
        reply = "\n\n".join(together) if len(together) > 1 else next(reversed(replies.values()), "")
        emit({"type": "done", "reply": reply, "streamed": streamed, "usage": usage.total()})

    def speaks(self, author: str, final: list[str]) -> bool:
        return replies(author, final, self.picture.places, self.first)

    @property
    def first(self) -> str:
        return next((n["id"] for n in self.picture.graph["nodes"] if n["kind"] == "agent"), "")

    @staticmethod
    def complete(events: list) -> bool:
        event = next((e for e in reversed(events) if e.content or e.output is not None or e.actions.agent_state is None and not e.actions.end_of_agent), events[-1])  # not only where it is
        return bool(event.actions.rewind_before_invocation_id) or (
            event.author != "user" and event.is_final_response() and (bool(text_of(event)) or event.output is not None))
