"""LangGraph adapter: maps messages into a StateGraph and its state back out."""

from __future__ import annotations

import dataclasses
import importlib
import inspect
import json
import os
import re
import sys
import types
import typing
from pathlib import Path

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from pydantic import TypeAdapter, ValidationError

import _dock_routes
import dock_tools
from _dock_calls import Calls, States, said
from _dock_graph_view import describe_graph, describe_tool
from _dock_within import offered


GO_ON = "Continue"
YES = {"y", "yes", "ok", "approve", "approved", "allow", "true"}
NO = {"n", "no", "do not allow", "reject", "false"}


class Problem(Exception):
    """Something the author of the agent has to fix."""


def fields_of(schema) -> dict[str, tuple[object, bool]]:
    """name -> (type, required) for a TypedDict, pydantic model or dataclass."""
    if schema is None:
        return {}
    model_fields = getattr(schema, "model_fields", None)
    if model_fields is not None:
        return {n: (f.annotation, f.is_required()) for n, f in model_fields.items()}
    hints = typing.get_type_hints(schema)
    if dataclasses.is_dataclass(schema):
        missing = dataclasses.MISSING
        return {
            f.name: (hints[f.name], f.default is missing and f.default_factory is missing)
            for f in dataclasses.fields(schema)
        }
    required = getattr(schema, "__required_keys__", frozenset(hints))
    return {n: (t, n in required) for n, t in hints.items()}


def is_text(annotation) -> bool:
    if annotation is str:
        return True
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        return [a for a in typing.get_args(annotation) if a is not type(None)] == [str]
    return False


def choose_input(fields: dict, named: str | None) -> str:
    if named:
        if named not in fields:
            raise Problem(f"input names '{named}', but the graph's input has no such field")
        if named != "messages" and not is_text(fields[named][0]):
            raise Problem(f"input field '{named}' is not a text field")
        return named
    if "messages" in fields:
        return "messages"
    texts = [n for n, (t, _) in fields.items() if is_text(t)]
    required = [n for n, (_, needed) in fields.items() if needed]
    if len(texts) == 1 and (len(fields) == 1 or required == texts):
        return texts[0]
    raise Problem(
        "The graph's input needs 'messages' or one text field, but it has "
        f"{', '.join(fields) or 'no fields'}. Set input in agent.yaml to the field the message goes in"
    )


def choose_output(fields: dict, named: str | None) -> str:
    if named:
        if named not in fields:
            raise Problem(f"output names '{named}', but the graph's output has no such field")
        return named
    if "messages" in fields:
        return "messages"
    texts = [n for n, (t, _) in fields.items() if is_text(t)]
    if len(texts) == 1:
        return texts[0]
    raise Problem(f"The graph's output needs 'messages' or one text field, but it has {', '.join(fields) or 'no fields'}. Set output in agent.yaml to the field that is the reply")


def final_nodes(builder: StateGraph) -> set[str]:
    """Nodes whose model text is certainly the reply: they can only be followed by END."""
    targets: dict[str, set[str]] = {}
    for start, end in builder.edges:
        targets.setdefault(start, set()).add(end)
    if any(len(ends) > 1 for ends in targets.values()):
        return set()  # static fan-out: another branch could write the last message
    joined = {start for starts, _ in builder.waiting_edges for start in starts}
    return {
        name
        for name, node in builder.nodes.items()
        if targets.get(name) == {END} and name not in builder.branches and not node.ends and name not in joined
    }


def text_of(message) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(
        block if isinstance(block, str) else block.get("text", "")
        for block in content
        if isinstance(block, str) or block.get("type") == "text"
    )


def thoughts_of(message) -> str:
    """What the model thinks before it answers. Each provider has its own place for it."""
    found = [message.additional_kwargs.get("reasoning_content")]
    for block in message.content if isinstance(message.content, list) else ():
        if isinstance(block, dict) and block.get("type") in ("thinking", "reasoning"):
            found += [block.get("thinking"), block.get("reasoning"), *(part.get("text") for part in block.get("summary") or () if isinstance(part, dict))]
    return "".join(text for text in found if isinstance(text, str))


def fitting(name: str, annotation, value):
    """A value from a page as the type that the state has there."""
    try:
        checked = TypeAdapter(annotation)
    except Exception:  # a type that nothing can check
        return value
    try:
        return checked.validate_python(value)
    except ValidationError as error:
        raise Problem(f"A value does not fit: {name}: {error.errors()[0]['msg']}") from None


def named(annotation) -> str:
    """A type in the words of the code, without where it comes from."""
    if typing.get_origin(annotation) is typing.Annotated:
        annotation = typing.get_args(annotation)[0]
    text = annotation.__name__ if isinstance(annotation, type) and not typing.get_args(annotation) else str(annotation)
    return re.sub(r"\b(?:\w+\.)+", "", text)[:80]


def unanswered(messages: list) -> list[ToolMessage]:
    """Answers for tools that were asked for just before a stop. Models refuse a conversation in which one is missing."""
    last = next((i for i in range(len(messages) - 1, -1, -1) if messages[i].type != "tool"), None)
    calls = getattr(messages[last], "tool_calls", None) or [] if last is not None else []
    there = {m.tool_call_id for m in messages[last + 1:]} if calls else set()
    return [ToolMessage("Error: This was stopped before it had an answer", tool_call_id=c["id"], name=c["name"]) for c in calls if c["id"] not in there]


def as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, default=str, ensure_ascii=False)


def reviewed(value) -> list[tuple[dict, list[str]]]:
    """The tools that LangChain's own approval (`HumanInTheLoopMiddleware`, also in Deep Agents) asks about, each with the answers it takes."""
    if not isinstance(value, dict):
        return []
    if value.get("type") == "tool_approval":  # one question for each tool; what it takes is in a schema, and yes and no nearly always are
        return [(value, ["approve", "reject"])]
    asked, rules = value.get("action_requests"), value.get("review_configs")
    if not (isinstance(asked, list) and isinstance(rules, list) and asked and len(asked) == len(rules)):
        return []
    return [(one, rule.get("allowed_decisions") or []) for one, rule in zip(asked, rules)]


def approval(value) -> dict | None:
    """Its question as a person is asked it, or None when it is another one."""
    if not (tools := reviewed(value)):
        return None
    wanted = [f"{one['name']} ({', '.join(f'{k}: {as_text(v)}' for k, v in (one.get('args') or {}).items())})".replace(" ()", "") for one, _ in tools]
    if all("approve" not in takes for _, takes in tools):  # the person answers in place of the tool
        return {"question": "\n".join(wanted)}
    return {**dock_tools.permission(f"Allow {' and '.join(wanted)}?"), "actions": [{"name": one["name"], "args": one.get("args") or {}} for one, _ in tools]}


def decided(value, text: str):
    """What a person said, as that approval wants it. Anything that is not a yes is a no, and the model hears the words."""
    def one(takes: list[str]) -> dict:
        if "approve" in takes and text.strip().lower() in YES:
            return {"type": "approve"}
        if "approve" not in takes and "respond" in takes:
            return {"type": "respond", "message": text}
        if "reject" not in takes:
            raise Problem("This tool cannot be refused, so answer yes, or stop the run")
        return {"type": "reject", **({} if text.strip().lower() in NO else {"message": text})}

    found = [one(takes) for _, takes in reviewed(value)]
    return text if not found else found[0] if value.get("type") == "tool_approval" else {"decisions": found}


def short(value) -> str:
    """What tells one of several side by side from the others: the short values it was sent."""
    values = value.values() if isinstance(value, dict) else [value]
    words = [str(v).strip() for v in values if isinstance(v, (str, int, float)) and not isinstance(v, bool)]
    return ", ".join(w for w in words if w and len(w) <= 40 and "\n" not in w)[:80]


class Tries(BaseCallbackHandler):
    """The tries of a node that failed. LangGraph itself says nothing when a later one goes well."""

    run_inline = True

    def __init__(self) -> None:
        self.nodes: dict[object, str] = {}  # run id -> task id
        self.failed: dict[str, list[str]] = {}  # by task id

    def on_chain_start(self, serialized, inputs, *, run_id, metadata=None, **kwargs) -> None:
        space = _dock_routes.places((metadata or {}).get("langgraph_checkpoint_ns"))
        if kwargs.get("name") == (metadata or {}).get("langgraph_node") and space:
            self.nodes[run_id] = space[-1].rsplit(":", 1)[1]

    def on_chain_error(self, error, *, run_id, **kwargs) -> None:
        task = self.nodes.get(run_id)
        if task and not isinstance(error, GraphBubbleUp):
            text = f"{type(error).__name__}: {error}".splitlines()[0]
            self.failed.setdefault(task, []).append(text)


class Used(BaseCallbackHandler):
    """Tells what the tools get and answer that a page may see."""

    run_inline = True

    def __init__(self, emit) -> None:
        self.emit, self.open = emit, set()

    def on_tool_start(self, serialized, input_str, *, run_id, inputs=None, **kwargs) -> None:
        name = kwargs.get("name") or (serialized or {}).get("name", "")
        if dock_tools.shown(name):
            self.open.add(run_id)
            self.emit({"type": "used", "id": str(run_id), "name": name, "arguments": inputs if isinstance(inputs, dict) else {"input": input_str}})

    def on_tool_end(self, output, *, run_id, **kwargs) -> None:
        if run_id in self.open:
            self.open.discard(run_id)
            self.emit({"type": "used", "id": str(run_id), "result": getattr(output, "content", output)})

    def on_tool_error(self, error, *, run_id, **kwargs) -> None:
        if run_id in self.open:
            self.open.discard(run_id)
            self.emit({"type": "used", "id": str(run_id), "result": "Error" if isinstance(error, GraphBubbleUp) else f"Error: {error}"})


class Told(BaseCallbackHandler):
    """Keeps what goes to models and tools and what comes back, with the step it belongs to."""

    run_inline = True

    def __init__(self, calls: Calls) -> None:
        self.calls = calls

    @staticmethod
    def step(metadata) -> str | None:
        space = _dock_routes.places((metadata or {}).get("langgraph_checkpoint_ns"))
        return space[-1].rsplit(":", 1)[1] if space else None

    @staticmethod
    def message(one) -> dict:
        role = {"human": "user", "ai": "assistant", "AIMessageChunk": "assistant"}.get(one.type, one.type)
        return said(role, one.content, [(call["name"], call["args"]) for call in getattr(one, "tool_calls", None) or ()], one.name if one.type == "tool" else None)

    def on_chat_model_start(self, serialized, messages, *, run_id, metadata=None, invocation_params=None, **kwargs) -> None:
        given = invocation_params or {}
        name = (metadata or {}).get("ls_model_name") or given.get("model") or given.get("model_name") or kwargs.get("name")
        self.calls.begin(run_id, name, lambda: [self.message(one) for one in messages[0]], self.step(metadata))

    def on_llm_start(self, serialized, prompts, *, run_id, metadata=None, **kwargs) -> None:
        self.calls.begin(run_id, (metadata or {}).get("ls_model_name") or kwargs.get("name"), lambda: [said("user", prompts[0])], self.step(metadata))

    def on_llm_end(self, response, *, run_id, **kwargs) -> None:
        def gave():
            [one, *_] = response.generations[0]
            return [self.message(one.message) if hasattr(one, "message") else said("assistant", one.text)]

        usage = getattr(getattr(response.generations[0][0], "message", None), "usage_metadata", None) if response.generations and response.generations[0] else None
        counted = usage and {"input_tokens": usage.get("input_tokens", 0), "output_tokens": usage.get("output_tokens", 0), "cached_tokens": (usage.get("input_token_details") or {}).get("cache_read", 0)}
        self.calls.end(run_id, gave, counted or None)

    def on_llm_error(self, error, *, run_id, **kwargs) -> None:
        self.calls.end(run_id, lambda: str(error), state="failed")

    def on_tool_start(self, serialized, input_str, *, run_id, inputs=None, metadata=None, **kwargs) -> None:
        name = kwargs.get("name") or (serialized or {}).get("name", "")
        self.calls.begin(run_id, name, lambda: inputs if isinstance(inputs, dict) else input_str, self.step(metadata), "tool")

    def on_tool_end(self, output, *, run_id, **kwargs) -> None:
        self.calls.end(run_id, lambda: getattr(output, "content", output))

    def on_tool_error(self, error, *, run_id, **kwargs) -> None:
        asks = isinstance(error, GraphBubbleUp)
        self.calls.end(run_id, None if asks else lambda: str(error), state="waiting" if asks else "failed")


class Usage(BaseCallbackHandler):
    """Token counts by message id, so a message is never counted twice."""

    run_inline = True

    def __init__(self, tell=None) -> None:
        self.seen: dict[str, dict] = {}
        self.models: dict[str, str] = {}
        self.tell = tell  # after each answer of a model, for somebody who watches the money

    def add(self, message) -> None:
        usage = getattr(message, "usage_metadata", None)
        if usage:
            key = message.id or str(id(message))
            self.seen[key], self.models[key] = usage, str((getattr(message, "response_metadata", None) or {}).get("model_name") or "")

    def on_llm_end(self, response, **kwargs) -> None:
        for generations in response.generations:
            for generation in generations:
                self.add(getattr(generation, "message", None))
        if self.tell and self.seen:
            self.tell({"type": "tally", "by": {model: self.total(model) for model in set(self.models.values())}})

    def total(self, model: str | None = None) -> dict | None:
        """`model`: only what that one used."""
        values = [one for key, one in self.seen.items() if model is None or self.models[key] == model]
        if not values:
            return None
        return {
            "input_tokens": sum(u.get("input_tokens", 0) for u in values),
            "output_tokens": sum(u.get("output_tokens", 0) for u in values),
            "cached_tokens": sum((u.get("input_token_details") or {}).get("cache_read", 0) for u in values),
        }


async def without_open_ends(stream, active: dict, inside: set, emit, ends):
    """The stream; when it breaks, says which nodes were at work. `ends`: whether that is only the end of it."""
    try:
        async for event in stream:
            yield event
    except Exception as problem:
        if ends(problem):
            return
        for key in [*active, *inside]:
            emit({"type": "node", "id": key, "state": "failed"})
        raise


async def graph_of(entry: str) -> CompiledStateGraph:
    """The graph that `entry` names: as it is, compiled already, or what a function there gives."""
    module_name, _, attribute = entry.partition(":")
    found = getattr(importlib.import_module(module_name), attribute, None)
    if inspect.isroutine(found):
        if any(p.default is p.empty and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in inspect.signature(found).parameters.values()):
            raise Problem(f"The function in entry '{entry}' must work without arguments, and give the graph")
        found = found()
        found = await found if inspect.isawaitable(found) else found
        if not isinstance(found, (StateGraph, CompiledStateGraph)):
            raise Problem(f"The function in entry '{entry}' gives no graph. It has to return a StateGraph")
    if isinstance(found, StateGraph):
        return found.compile()  # reports a graph with no way in, unknown nodes, and so on
    if not isinstance(found, CompiledStateGraph):
        raise Problem(f"entry '{entry}' must be a StateGraph, or a function that gives one")
    if found.interrupt_before_nodes or found.interrupt_after_nodes:
        raise Problem("The graph waits at a step with interrupt_before or interrupt_after, which nobody would see here. Ask with interrupt(\"…\") in the node instead")
    return found


class Adapter:
    FILES_IN_MESSAGE = True
    CHOICES = True  # which way a run went is a step too
    SEVERAL = False  # words before a tool are shown too, until the reply takes their place

    def told(self, name: str, given) -> dict | None:
        """How a step is told: its `node`, and `about`. None for one that a person need not see."""
        return None if name.startswith("__") else {"node": name}

    def is_reply(self, node: str, working: list[str]) -> bool:
        """Whether what a model writes in this node can be shown while it writes."""
        return node in self.final and working == [node]

    async def load(self, config: dict) -> dict:
        if config.get("accepts"):
            dock_tools.show_to_langchain()
        directory = config["agent_dir"]
        os.chdir(directory)
        sys.path.insert(0, directory)
        _dock_routes.listen()  # before the graph is made
        compiled = await graph_of(config["entry"])
        builder = self.builder = compiled.builder
        _dock_routes.plain.update(name for name, node in builder.nodes.items() if type(node.runnable).__name__ == "ToolNode")
        self.directory = Path(directory)
        inputs = fields_of(builder.input_schema)
        outputs = fields_of(builder.output_schema)
        takes, returns = config.get("takes") or [], config.get("returns") or []
        if takes and not config.get("input"):  # each field of what comes in is a field of the state
            if missing := [name for name in takes if name not in inputs]:
                raise Problem(f"takes in agent.yaml names '{missing[0]}', but the graph's input has no such field")
            self.input = ""
        else:
            self.input = choose_input(inputs, config.get("input"))
        missing = [name for name in returns if name not in outputs]
        if missing and len(missing) < len(returns) and not config.get("output"):
            raise Problem(f"returns in agent.yaml names '{missing[0]}', but the graph's output has no such field")
        self.returns = returns if returns and not config.get("output") and not missing else []
        self.output = "" if self.returns else choose_output(outputs, config.get("output"))
        self.page = {}  # the fields that a page may set, with their types
        for name in config.get("page_state") or []:
            if name not in inputs:
                raise Problem(f"page_state in agent.yaml names '{name}', but the graph's input has no such field")
            if name in (self.input, "messages"):
                raise Problem(f"page_state in agent.yaml names '{name}', which is where the message goes")
            self.page[name] = inputs[name][0]
        self.shows = dock_tools.shows["state"]
        if missing := [name for name in self.shows if name not in builder.channels]:
            raise Problem(f"shows in agent.yaml names '{missing[0]}', but the graph's state has no such field")
        texts = [n for n, (t, _) in outputs.items() if is_text(t)]
        self.fallback = texts[0] if len(texts) == 1 else None
        self.final = final_nodes(builder) if self.output == "messages" else set()
        self.context_schema = getattr(compiled, "context_schema", None)
        self._saver_context = AsyncSqliteSaver.from_conn_string(config["checkpoint"])
        saver = await self._saver_context.__aenter__()
        await saver.setup()
        updates = {"checkpointer": saver}
        if compiled.store is None:
            try:
                from langgraph.store.sqlite.aio import AsyncSqliteStore
            except ImportError:
                pass
            else:
                store_path = re.sub(r"checkpoints\.sqlite3$", "store.sqlite3", config["checkpoint"])
                if store_path == config["checkpoint"]:
                    store_path = f"{config['checkpoint']}.store"
                self._store_context = AsyncSqliteStore.from_conn_string(store_path)
                store = await self._store_context.__aenter__()
                await store.setup()
                updates["store"] = store
        self.graph = compiled.copy(updates)  # with all else that it was compiled with, such as its own store
        abilities = ["steps", "ask", "models", "keeps", "shared", "picture", "usage", "again", "fork", "pause", "more", "only", *(["stream"] if self.final else [])]
        return {
            "input": self.input or ", ".join(takes), "output": self.output or ", ".join(returns), "inputs": list(inputs), "outputs": list(outputs), "abilities": abilities,
        }

    def describe(self) -> dict:
        # What else a run can begin with, beside the message.
        more = {n: t for n, (t, _) in fields_of(self.builder.input_schema).items() if self.input and n not in (self.input, "messages")}
        graph = describe_graph(self.builder, self.directory)
        for node in graph["nodes"]:
            if node["id"] in self.builder.nodes:
                node["takes"] = [{"name": name, "type": "messages" if self.has_messages(name, annotation) else named(annotation)} for name, annotation in self.taken_by(node["id"]).items()]
        return {"graph": graph, "more": [{"name": name, "type": named(annotation)} for name, annotation in more.items()]}

    async def offered(self) -> dict:
        """The tools of the MCP servers that its code names."""
        describe_graph(self.builder, self.directory)  # finds them
        return await offered(describe_tool, 90)

    def taken_by(self, node: str) -> dict:
        """The fields of the state that a node gets, with their types."""
        for schema in (getattr(self.builder.nodes[node], "input_schema", None), self.builder.state_schema):
            try:
                found = {name: annotation for name, (annotation, _) in fields_of(schema).items() if name in self.builder.channels}
            except Exception:  # a type that says nothing of its fields
                continue
            if found:
                return found
        return {}

    def has_messages(self, name: str, annotation) -> bool:
        return "add_messages" in getattr(getattr(self.builder.channels.get(name), "operator", None), "__name__", "") or bool(re.match(r"(list|Sequence)\[.*Message", named(annotation)))

    async def branch(self, again: dict, context: str, seen) -> None:
        """Begins a conversation with the state that was saved before a step of another one. With `state`, after that step, and with these fields changed."""
        after = None  # the state that followed the one that is looked at
        async for state in self.graph.aget_state_history({"configurable": {"thread_id": again["context"]}}):
            if any(task.id == again["step"] for task in state.tasks):
                changes = again.get("state")
                if changes is not None and (after is None or (after.metadata or {}).get("source") != "loop"):
                    raise Problem("This step did not end, so there is no state after it")
                saver, there = self.graph.checkpointer, {"configurable": {"thread_id": context, "checkpoint_ns": ""}}
                saved = await saver.aget_tuple((state if changes is None else after).config)
                # Without what the steps gave that had already ended: all that ran side by side runs again.
                await saver.aput(there, saved.checkpoint, saved.metadata, {})
                if changes is not None:
                    await self.change(there, state, after, changes, seen)
                return
            after = state
        raise Problem("The state before this step is no longer there, or the graph has changed too much")

    async def change(self, config: dict, before, after, changes: dict, seen) -> None:
        from _dock_fork import Unfit, updates

        values = self.typed(changes, after.values, seen)
        try:
            await self.graph.abulk_update_state(config, [updates(self.builder, before, after, values)])
        except Unfit as problem:
            raise Problem(str(problem)) from None

    def typed(self, given: dict, there: dict, seen) -> dict:
        """Values from a page as what the code has there, to be put in place of those that are `there`."""
        from _dock_fork import Unfit, as_message, put_back

        types_ = {name: annotation for schema in self.builder.schemas for name, (annotation, _) in fields_of(schema).items()}
        values = {}
        for name, value in given.items():
            if name not in self.builder.channels:
                raise Problem(f"The state has no field '{name}'")
            try:
                value = put_back(there.get(name), value, seen)
                if isinstance(value, list) and self.has_messages(name, types_.get(name)):
                    value = [as_message(one) for one in value]
            except Unfit as problem:
                raise Problem(f"{name}: {problem}") from None
            except (ValidationError, TypeError, ValueError) as problem:
                raise Problem(f"A value does not fit: {name}: {str(problem).splitlines()[0]}") from None
            values[name] = self.instead(name, fitting(name, types_[name], value) if name in types_ else value)
        return values

    async def begin_alone(self, only: dict, seen) -> Command:
        """The state that one node begins with: that before a step of another conversation when there is one, with the given values in it."""
        there, begun = {}, only.get("from")
        if begun:
            async for state in self.graph.aget_state_history({"configurable": {"thread_id": begun["context"]}}):
                if any(task.id == begun["step"] for task in state.tasks):
                    there = {name: value for name, value in state.values.items() if name in self.builder.channels}
                    break
            else:
                raise Problem("The state before this step is no longer there, or the graph has changed too much")
        values = {**{name: self.instead(name, value) for name, value in there.items()}, **self.typed(only.get("state") or {}, there, seen)}
        return Command(goto=only["node"], update=values or None)

    def instead(self, name: str, value):
        """In place of what is there. A field that collects would have it added."""
        if type(self.builder.channels[name]).__name__ not in ("BinaryOperatorAggregate", "DeltaChannel"):
            return value
        from langgraph.types import Overwrite

        return Overwrite(value)

    def more(self, request: dict) -> dict:
        """Other fields of the input that a person filled in."""
        known, given = fields_of(self.builder.input_schema), request.get("more") or {}
        if wrong := [name for name in given if name not in known or name in (self.input, "messages")]:
            raise Problem(f"The input has no other field '{wrong[0]}'")
        return {name: fitting(name, known[name][0], value) for name, value in given.items()}

    def set_by_page(self, request: dict, values: dict) -> dict:
        """What a page changed. It sends all it was shown, and what is still the same stays as it is."""
        found = {}
        for name, value in (request.get("page") or {}).items():
            if request["seen"](values.get(name)) == value:
                continue
            found[name] = self.instead(name, fitting(name, self.page[name], value))
        return found

    def context(self) -> dict:
        """What its nodes find in `runtime.context`: the values that its class has by itself."""
        if self.context_schema is None:
            return {}
        try:
            return {"context": self.context_schema()}
        except Exception:  # it wants values that only its own program has
            return {}

    async def run(self, request: dict, emit) -> None:
        usage, tries, calls, states = Usage(emit if os.environ.get("DOCK_TALLY") else None), Tries(), Calls(emit, request), States(emit, request)
        configurable = {"thread_id": request["context"]}
        if request.get("model"):
            configurable["model"] = request["model"]
        config = {"configurable": configurable, "callbacks": [usage, tries, _dock_routes.Listener(), *([Used(emit)] if dock_tools.shows["tools"] else []), *([Told(calls)] if calls.on else [])]}
        again, only, graph = request.get("again"), request.get("only"), self.graph
        if only:
            from _dock_fork import alone

            if only["node"] not in self.builder.nodes:
                raise Problem(f"The graph has no node '{only['node']}'")
            graph = alone(self.graph, only["node"])
        if again:
            await self.branch(again, request["context"], request["seen"])
        state = await graph.aget_state(config)
        pending = [i for task in state.tasks for i in task.interrupts]
        messages = request["messages"]
        joined = "\n\n".join(m["text"] for m in messages)

        # At a pause, "Continue" goes on. Other words are a new message, and the work that waited is dropped.
        going = request.get("resume") and state.next and not pending and (not self.input or joined.strip().lower() == GO_ON.lower())

        if again or going:
            graph_input = None  # goes on with what is next
        elif request.get("resume") and pending:
            graph_input = Command(resume={pending[0].id: decided(pending[0].value, joined)}, update=self.set_by_page(request, state.values) or None)
        elif only:
            graph_input = await self.begin_alone(only, request["seen"])
        else:
            if state.next:  # left mid-node by a stop or a failure: drop that work
                await self.graph.aupdate_state(config, None, as_node=END)
                state = await self.graph.aget_state(config)
            history = None if state.values else request.get("history")
            if not self.input:
                graph_input = request["data"]
            elif self.input == "messages":
                new = [HumanMessage(content=m["text"], id=m["id"]) for m in messages]
                if history:
                    new[0].content = f"Earlier in this conversation:\n{history}\n\nNew message:\n{new[0].content}"
                graph_input = {"messages": [*unanswered(state.values.get("messages", [])), *new]}
            else:
                graph_input = {self.input: joined}
            graph_input = {**self.set_by_page(request, state.values), **self.more(request), **graph_input}
        before = {m.id for m in state.values.get("messages", [])} if self.output == "messages" else set()

        if self.CHOICES:
            _dock_routes.telling.set(emit)
        active: dict[str, str] = {}  # task id -> node, of the graph itself
        inside: set[str] = set()  # the same for graphs inside it
        hidden: set[str] = set()  # steps that nobody is told
        ended: dict[str, list[str]] = {}  # steps since the state was last told, by the step their graph is in
        streamed, streamed_id = "", None
        wrote: dict = {}  # by the one node that runs, when only that is asked for
        unclear: list[str] = []  # why it is not known what would come next

        def ends(problem: Exception) -> bool:
            """A node that wrote something is done. What failed then is the choice of the next one, which may need more of the state."""
            if only and wrote:
                unclear.append(f"{type(problem).__name__}: {problem}".splitlines()[0])
            return bool(unclear)

        pause = {f"interrupt_{when}": [name for name in names if name in self.builder.nodes] for when, names in (request.get("pause") or {}).items()}
        if only:
            pause = {"interrupt_after": [only["node"]]}
        stream = graph.astream(graph_input, config, **self.context(), **pause, stream_mode=["tasks", "messages", *(["values"] if self.shows or states.on else [])], subgraphs=True)
        async for space, mode, data in without_open_ends(stream, active, inside, emit, ends):
            space = _dock_routes.places(space)
            within = space[-1].rsplit(":", 1)[1] if space else ""
            if mode == "values":
                states.now(data, ended.pop(within, ()), within)
                if self.shows and not space:
                    emit({"type": "state", "values": {name: data[name] for name in self.shows if name in data}})
                continue
            if mode == "tasks":
                key, name = data["id"], data["name"]
                if "input" in data:
                    if space:
                        inside.add(key)
                    else:
                        active[key] = name
                    if step := self.told(name, data["input"]):
                        # The path a node has in the picture: the graphs it is in, then its name.
                        path = ":".join([*(part.rsplit(":", 1)[0] for part in space), name])
                        about = short(data["input"]) if "__pregel_push" in data.get("triggers", ()) else ""
                        emit({"type": "node" if space else "step", **step, "id": key, "path": path, "state": "running", "got": data["input"],
                              **({"about": about} if about and "about" not in step else {}),
                              **({"parent": within} if space else {})})
                    else:
                        hidden.add(key)
                elif key in hidden:
                    active.pop(key, None)
                    inside.discard(key)
                else:
                    active.pop(key, None)
                    inside.discard(key)
                    result = data.get("result")
                    if only and not space and isinstance(result, dict):
                        wrote.update(result)
                    state = "failed" if data.get("error") and not (only and wrote and not space) else "waiting" if data.get("interrupts") else "done"
                    if state == "done":
                        ended.setdefault(within, []).append(key)
                    failed = tries.failed.get(key)
                    if failed and state == "done" and data.get("error"):  # the choice after it, which is told on its own
                        failed = failed[:-1]
                    emit({"type": "node", "id": key, "state": state, "gave": data.get("result") or None, **({"tries": failed} if failed else {})})
                continue
            message, meta = data
            node = meta.get("langgraph_node")
            if isinstance(message, (AIMessage, AIMessageChunk)) and message.id not in before and (thought := thoughts_of(message)):
                emit({"type": "thought", "text": thought})
            if (
                self.is_reply(node, list(active.values()))
                and not only
                and "|" not in meta.get("langgraph_checkpoint_ns", "")
                and isinstance(message, (AIMessage, AIMessageChunk))
                and message.id not in before
                and (streamed_id in (None, message.id) or self.SEVERAL)
                and (text := text_of(message))
            ):
                if streamed and streamed_id != message.id:
                    text = f"\n\n{text}"
                streamed_id = message.id
                streamed += text
                emit({"type": "token", "text": text})

        state = await graph.aget_state(config)
        values = state.values
        if self.output == "messages":
            new_replies = [m for m in values.get("messages", []) if getattr(m, "type", "") == "ai" and m.id not in before]
            for message in new_replies:
                usage.add(message)
        pending = [i for task in state.tasks for i in task.interrupts]
        if pending:
            value, ask = pending[0].value, {}
            if approved := approval(value):
                emit({"type": "interrupt", **approved, "usage": usage.total()})
                return
            if isinstance(value, dict) and "question" in value:
                choices = value.get("choices")
                if isinstance(choices, list) and choices and all(isinstance(one, str) for one in choices):
                    ask = {"ask": {"text": as_text(value["question"]), "step": None, "choices": [{"name": one, "kind": "other"} for one in choices]}}
                value = value["question"]
            emit({"type": "interrupt", "question": as_text(value), "usage": usage.total(), **ask})
            return
        if only:
            reply = {"wrote": request["seen"](wrote), "next": [] if unclear else list(dict.fromkeys(state.next)), **({"unclear": unclear[0]} if unclear else {})}
            emit({"type": "done", "reply": as_text(reply), "streamed": "", "usage": usage.total()})
            return
        if state.next:
            question = f"Paused before {', '.join(dict.fromkeys(state.next))}"
            emit({"type": "interrupt", "question": question, "usage": usage.total(), "ask": {"text": question, "step": None, "paused": True, "choices": [{"name": GO_ON, "kind": "allow_once"}]}})
            return
        if self.returns:
            reply = as_text({name: values[name] for name in self.returns if name in values})
        elif self.output != "messages":
            reply = as_text(values.get(self.output))
        elif new_replies:
            reply = text_of(new_replies[-1])
        elif (again or going) and (replies := [m for m in values.get("messages", []) if getattr(m, "type", "") == "ai"]):
            reply = text_of(replies[-1])  # given before the step that it began with
        else:
            reply = as_text(values.get(self.fallback)) if self.fallback else ""
        emit({"type": "done", "reply": reply, "streamed": streamed, "usage": usage.total()})
