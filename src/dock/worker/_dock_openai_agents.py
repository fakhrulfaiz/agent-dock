"""OpenAI Agents SDK adapter: an Agent and those it can hand over to, whose conversations are kept in a file."""

from __future__ import annotations

import importlib
import inspect
import json
import os
import sqlite3
import sys

import dock_tools
from _dock_calls import Calls, chat, said
from _dock_memory import Store, tools as memory_tools
from _dock_points import Gone, Points, packed, unpacked
from agents import Agent, FunctionTool, Handoff, Model, ModelResponse, ModelSettings, RunConfig, RunHooks, Runner, RunState, Usage
from agents.run_config import ModelInputData
from openai.types.responses import Response, ResponseCompletedEvent, ResponseOutputItem
from pydantic import TypeAdapter

YES = {"y", "yes", "ok", "approve", "approved", "allow", "true"}
ROUNDS = 50  # requests to a model for one message; the library stops after 10


class Problem(Exception):
    """Something the author of the agent has to fix."""


def as_text(value) -> str:
    if value is None or isinstance(value, str):
        return value or ""
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return json.dumps(value, default=lambda one: getattr(one, "__dict__", None) or str(one), ensure_ascii=False)


def arguments_of(text) -> dict:
    try:
        found = json.loads(text or "{}")
    except (TypeError, ValueError):
        return {"input": str(text)}
    return found if isinstance(found, dict) else {"input": found}


class Kept:
    """For every conversation: what was said, the agent that spoke last, and the run that waits for a yes."""

    def __init__(self, path: str) -> None:
        self.file = sqlite3.connect(path)
        self.file.execute("CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, items TEXT NOT NULL, agent TEXT, waits TEXT)")

    def get(self, conversation: str) -> tuple[list, str | None, dict | None]:
        found = self.file.execute("SELECT items, agent, waits FROM conversations WHERE id = ?", (conversation,)).fetchone()
        return (json.loads(found[0]), found[1], json.loads(found[2]) if found[2] else None) if found else ([], None, None)

    def put(self, conversation: str, items: list, agent: str | None, waits: dict | None = None) -> None:
        with self.file:
            self.file.execute("INSERT OR REPLACE INTO conversations VALUES (?, ?, ?, ?)", (conversation, json.dumps(items), agent, json.dumps(waits) if waits else None))


# ---------- the agents and their picture ----------


def after(agent: Agent) -> list[Agent]:
    """The agents it can hand over to. One made with handoff(...) keeps its agent only weakly."""
    found = [one._agent_ref() if isinstance(one, Handoff) and getattr(one, "_agent_ref", None) else one for one in agent.handoffs]
    return [one for one in found if isinstance(one, Agent)]


def everyone(agent: Agent) -> dict[str, Agent]:
    """By name, the first one first. Agents may hand back, so this is no tree."""
    found, left = {}, [agent]
    while left:
        one = left.pop(0)
        if one.name not in found:
            found[one.name] = one
            left += after(one)
    return found


def model_name(agent: Agent) -> str:
    model = agent.model
    return model if isinstance(model, str) else str(getattr(model, "model", "") or "") if model else ""


def describe_tool(tool) -> dict:
    if about := next((t for t in dock_tools.offered if t["name"] == getattr(tool, "name", None)), None):
        return dock_tools.described(about)
    schema = getattr(tool, "params_json_schema", None) or {}
    return {"name": getattr(tool, "name", type(tool).__name__), "description": getattr(tool, "description", "") or "", "args": [
        {"name": name, "type": str(s.get("type", "any")), "description": s.get("description", ""), "default": repr(s["default"]) if "default" in s else None}
        for name, s in (schema.get("properties") or {}).items()
    ]}


def from_servers() -> list[FunctionTool]:
    """The tools of the agent's MCP servers."""
    def one(name: str):
        async def use(context, given: str) -> str:
            return await dock_tools.use(name, json.loads(given or "{}"))
        return use

    return [FunctionTool(name=t["name"], description=t["description"], params_json_schema=t["schema"], on_invoke_tool=one(t["name"]), strict_json_schema=False)
            for t in dock_tools.offered]


# ---------- pictures ----------


def words_in(item: dict) -> str | None:
    """What a tool answered or a person wrote, the only places a picture can be named in."""
    if item.get("type") == "function_call_output":
        return as_text(item.get("output"))
    content = item.get("content")
    return content if item.get("role") == "user" and isinstance(content, str) and dock_tools.MARK.search(content) else None


def file_part(name: str, file: dict) -> list[dict]:
    address = f"data:{file['type']};base64,{file['data']}"
    if file["type"] == "application/pdf":
        return [{"type": "input_text", "text": name}, {"type": "input_file", "file_data": address, "filename": "file.pdf"}]
    return [{"type": "input_text", "text": name}, {"type": "input_image", "image_url": address, "detail": "auto"}]


def show(data) -> ModelInputData:
    """Puts pictures into a request to the model. The saved conversation keeps only words."""
    items, instructions = data.model_data.input, data.model_data.instructions
    texts = [words_in(item) for item in items]
    if not any(dock_tools.MARK.search(text or "") for text in texts):
        return data.model_data
    if dock_tools.sees(model_name(data.agent) or None) is False:
        blind = lambda item: {k: dock_tools.unseen(v) if k in ("content", "output") and isinstance(v, str) else v for k, v in item.items()}  # noqa: E731
        return ModelInputData(input=[item if text is None else blind(item) for item, text in zip(items, texts)], instructions=instructions)
    shown = dock_tools.to_show(texts)
    return ModelInputData(instructions=instructions, input=[one for at, item in enumerate(items) for one in (item, *([
        {"role": "user", "content": [part for name, file in shown[at] for part in file_part(name, file)]}] if at in shown else []))])


# ---------- a run ----------


class Answered(Model):
    """A model that begins with an answer it gave before, so that the tools in it run without asking for them again."""

    def __init__(self, model: Model, answer: list[dict]) -> None:
        self.inner, self.model = model, getattr(model, "model", None)
        self.answer = [TypeAdapter(ResponseOutputItem).validate_python(item) for item in answer]

    async def get_response(self, *args, **more) -> ModelResponse:
        if answer := self.taken():
            return ModelResponse(output=answer, usage=Usage(), response_id=None)
        return await self.inner.get_response(*args, **more)

    async def stream_response(self, *args, **more):
        if answer := self.taken():
            response = Response(id="earlier", created_at=0, model=str(self.model or ""), object="response", output=answer, tool_choice="auto", tools=[], parallel_tool_calls=True)
            yield ResponseCompletedEvent(response=response, type="response.completed", sequence_number=0)
            return
        async for event in self.inner.stream_response(*args, **more):
            yield event

    def taken(self) -> list:
        answer, self.answer = self.answer, []
        return answer


for name in ("get_default_model_settings", "_get_request_settings", "_cleanup_on_run_end", "close", "get_retry_advice"):  # as the model behind it
    if hasattr(Model, name):
        setattr(Answered, name, lambda self, *args, _name=name, **more: getattr(self.inner, _name)(*args, **more))


class Steps(RunHooks):
    """Says when an agent or a tool starts and ends, and keeps what each request to a model was, and its answer."""

    def __init__(self, emit, known: set[str], text: str, run: str, asked: list[dict], calls: Calls) -> None:
        self.emit, self.known, self.said, self.run, self.calls = emit, known, text, run, calls
        self.asked = asked  # `agent`, `items` and, once it is there, `answer`
        self.at: dict[str, list] = {}  # by the number of a step: which request it begins with, and whether with its answer
        self.count, self.agent = 0, ("", "")  # the name and the step of the one at work
        self.open: dict[str, str] = {}  # tool call -> step

    def show(self, data) -> ModelInputData:
        self.asked.append({"agent": data.agent.name, "items": list(data.model_data.input)})
        found = show(data)
        if dock_tools.returning and data.agent.output_type is None:
            return ModelInputData(input=found.input, instructions="\n\n".join(filter(None, (found.instructions, dock_tools.returning))))
        return found

    async def on_llm_start(self, context, agent, system_prompt, input_items) -> None:
        self.calls.begin(agent.name, model_name(agent), lambda: [*([said("system", system_prompt)] if system_prompt else []), *chat(input_items)], self.agent[1])

    async def on_llm_end(self, context, agent, response) -> None:
        self.calls.end(agent.name, lambda: chat(response.output), counted(response.usage))
        if self.asked:
            self.asked[-1]["answer"] = [item if isinstance(item, dict) else item.model_dump(mode="json", exclude_unset=True) for item in response.output]

    def new(self, answered: bool) -> str:
        """The id of a step that begins with the next request, or with the answer to the latest one."""
        self.count += 1
        self.at[str(self.count)] = [len(self.asked) - answered, answered]
        return f"{self.run}.{self.count}"

    def begin(self, name: str, answered: bool = False) -> None:
        if self.agent[0] != name and name in self.known:
            self.finish("done")
            self.agent = (name, self.new(answered))
            self.emit({"type": "step", "node": name, "id": self.agent[1], "path": name, "state": "running", "got": self.said})

    def finish(self, state: str, gave=None) -> None:
        for step in [*self.open.values(), *([self.agent[1]] if self.agent[1] else [])]:
            self.emit({"type": "node", "id": step, "state": state, **({"gave": gave} if gave and step == self.agent[1] else {})})
        self.open, self.agent = {}, ("", "")

    async def on_agent_start(self, context, agent) -> None:
        self.begin(agent.name)

    async def on_handoff(self, context, from_agent, to_agent) -> None:
        self.finish("done", f"Hands over to {to_agent.name}")

    async def on_tool_start(self, context, agent, tool) -> None:
        self.begin(agent.name, True)
        call, given = getattr(context, "tool_call_id", tool.name), arguments_of(getattr(context, "tool_arguments", None))
        self.open[call] = self.new(True)
        if dock_tools.shown(tool.name):
            self.emit({"type": "used", "id": call, "name": tool.name, "arguments": given})
        self.emit({"type": "node", "node": tool.name, "id": self.open[call], "path": f"{agent.name} tools", "state": "running", "parent": self.agent[1], "again": True, "got": given})

    async def on_tool_end(self, context, agent, tool, result) -> None:
        call = getattr(context, "tool_call_id", tool.name)
        if dock_tools.shown(tool.name):
            self.emit({"type": "used", "id": call, "result": result})
        if step := self.open.pop(call, None):
            self.emit({"type": "node", "id": step, "state": "done", "gave": result})


def counted(usage) -> dict:
    return {"input_tokens": usage.input_tokens or 0, "output_tokens": usage.output_tokens or 0, "cached_tokens": getattr(usage.input_tokens_details, "cached_tokens", 0) or 0}


class Adapter:
    FILES_IN_MESSAGE = True

    async def load(self, config: dict) -> dict:
        directory = config["agent_dir"]
        os.chdir(directory)
        sys.path.insert(0, directory)
        module, _, name = config["entry"].partition(":")
        self.word, self.entry = config["entry"], getattr(importlib.import_module(module), name, None)
        self.memory_store = Store(config["store"]) if config.get("memory") and config.get("store") else None
        self.first = self.build(config.get("model"))
        self.kept, self.points = Kept(config["checkpoint"]), Points(config["checkpoint"])
        return {
            "input": "message", "output": "the last agent's words", "inputs": ["message"], "outputs": ["text"],
            "abilities": ["steps", "stream", "ask", "keeps", "shared", "picture", "usage", "again", *(["models"] if self.takes_model() else [])],
        }

    def takes_model(self) -> bool:
        return inspect.isfunction(self.entry) and "model" in inspect.signature(self.entry).parameters

    def build(self, model: str | None) -> Agent:
        made = self.entry
        if inspect.isfunction(made):
            made = made(model=model) if self.takes_model() else made()
        if not isinstance(made, Agent):
            raise Problem(f"entry '{self.word}' must be an Agent of the OpenAI Agents SDK, or a function that returns one")
        more = from_servers()
        if self.memory_store is not None:
            from agents import function_tool
            more = [*more, *(function_tool(fn) for fn in memory_tools(self.memory_store))]
        for agent in everyone(made).values():
            have = {getattr(tool, "name", None) for tool in agent.tools}
            if new := [tool for tool in more if tool.name not in have]:
                agent.tools = [*agent.tools, *new]
        return made

    def describe(self) -> dict:
        nodes, edges = [{"id": "__start__", "kind": "start"}], [{"from": "__start__", "to": self.first.name}]
        for name, agent in everyone(self.first).items():
            nodes.append({"id": name, "kind": "agent", "about": agent.handoff_description or "", "sub": model_name(agent) or "the usual model",
                          "prompts": [{"name": "Instructions", "text": agent.instructions}] if isinstance(agent.instructions, str) else []})
            if agent.tools:
                nodes.append({"id": f"{name} tools", "title": "Tools", "kind": "tools", "tools": [describe_tool(tool) for tool in agent.tools]})
                edges += [{"from": name, "to": f"{name} tools", "conditional": True}, {"from": f"{name} tools", "to": name}]
            edges += [{"from": name, "to": other.name, "conditional": True, "label": "hands over"} for other in after(agent)]
            edges.append({"from": name, "to": "__end__"})
        return {"graph": {"nodes": [*nodes, {"id": "__end__", "kind": "end"}], "edges": edges}}

    async def run(self, request: dict, emit) -> None:
        first = self.build(request.get("model"))
        team = everyone(first)
        items, last, waits = self.kept.get(request["context"])
        text = "\n\n".join(m["text"] for m in request["messages"])
        before = None  # what the part before the question used
        begun, asked = {"before": len(items), "last": last}, []  # how much of the first request was there before the message, and who had spoken last
        if request.get("again"):
            begun, items, last, given, agent = self.before_step(request["again"], team)
        elif request.get("resume") and waits:
            if kept := self.points.latest(request["context"]):
                begun, asked = kept["begun"], requests_of(kept)
            given = await RunState.from_json(first, waits)
            for question in given.get_interruptions():
                if text.strip().lower() in YES:
                    given.approve(question)
                else:
                    given.reject(question, rejection_message="The person did not allow this. Do not try it again in another way")
            before = counted(given._context.usage) if given._context else None
            agent = first
        else:  # nobody answered: that message and what came of it were not kept
            if not items and request.get("history"):
                text = f"Earlier in this conversation:\n{request['history']}\n\nNew message:\n{text}"
            given, agent = [*items, {"role": "user", "content": text}], team.get(last, first)
        steps = Steps(emit, set(team), text, request["run"], asked, Calls(emit, request))
        config = RunConfig(tracing_disabled=True, call_model_input_filter=steps.show, model_settings=ModelSettings(include_usage=True))
        streamed, whole, ended = "", False, False
        result = Runner.run_streamed(agent, given, hooks=steps, run_config=config, max_turns=ROUNDS)
        try:
            async for event in result.stream_events():
                if event.type != "raw_response_event":
                    continue
                if event.data.type in ("response.reasoning_summary_text.delta", "response.reasoning_text.delta") and event.data.delta:
                    emit({"type": "thought", "text": event.data.delta})
                elif event.data.type == "response.completed":
                    ended = True
                elif event.data.type == "response.output_text.delta" and event.data.delta and not whole:
                    whole = ended and bool(streamed)  # words before a tool or a handoff are not the reply
                    ended = False
                    if not whole:
                        streamed += event.data.delta
                        emit({"type": "token", "text": event.data.delta})
        except BaseException as error:
            result.cancel()
            steps.finish("failed" if isinstance(error, Exception) else "stopped")
            raise
        finally:
            requests = [{**one, **{k: v for k, v in part.items() if k != "items"}} for one, part in zip(packed([one["items"] for one in asked]), asked)]
            self.points.keep(request["run"], request["context"], {"begun": begun, "requests": requests, "at": steps.at})
        usage = counted(result.context_wrapper.usage)
        usage = {name: count - (before or {}).get(name, 0) for name, count in usage.items()}
        if result.interruptions:
            steps.finish("waiting")
            self.kept.put(request["context"], items, last, result.to_state().to_json())
            wanted = [f"{one.name} ({', '.join(f'{k}: {as_text(v)}' for k, v in arguments_of(one.arguments).items())})".replace(" ()", "") for one in result.interruptions]
            emit({"type": "interrupt", **dock_tools.permission(f"Allow {' and '.join(wanted)}?"), "usage": usage})
            return
        reply = as_text(result.final_output)
        steps.finish("done", reply)
        self.kept.put(request["context"], result.to_input_list(), result.last_agent.name)
        emit({"type": "done", "reply": reply, "streamed": streamed, "usage": usage})

    def before_step(self, again: dict, team: dict[str, Agent]) -> tuple[dict, list, str | None, list, Agent]:
        """What was there before the message and who had spoken last, then what to begin with and who begins."""
        kept, number = self.points.find(again)
        requests, (at, answered) = requests_of(kept), kept["at"].get(number, (-1, False))
        if not 0 <= at < len(requests) or requests[at]["agent"] not in team or answered and "answer" not in requests[at]:
            raise Gone
        begun, asked, agent = kept["begun"], requests[at], team[requests[at]["agent"]]
        if answered:
            model = agent.model if isinstance(agent.model, Model) else RunConfig().model_provider.get_model(agent.model)
            agent = agent.clone(model=Answered(model, asked["answer"]))
        return begun, requests[0]["items"][:begun["before"]], begun["last"], asked["items"], agent


def requests_of(kept: dict) -> list[dict]:
    return [{**{k: v for k, v in one.items() if k not in ("same", "new")}, "items": items} for one, items in zip(kept["requests"], unpacked(kept["requests"]))]
