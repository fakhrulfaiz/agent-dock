"""What can be said about a LangGraph graph: its nodes, edges, tools, source, and the prompts really found."""

from __future__ import annotations

import ast
import copy
import functools
import inspect
import re
import textwrap
from collections.abc import Callable
from pathlib import Path

from langchain_core.messages import BaseMessage
from langchain_core.prompts import ChatPromptTemplate, PromptTemplate
from langchain_core.runnables import Runnable, RunnableSequence
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode

from _dock_within import within

MAX_DEPTH = 4
PROMPT_NAME = re.compile(r"prompt|instruction|system", re.IGNORECASE)


def like(builder: StateGraph) -> StateGraph:
    """The same graph, to be compiled once more. LangGraph refuses that when compiling added a node for all errors."""
    found = copy.copy(builder)
    found.nodes = {name: node for name, node in builder.nodes.items() if name != "__default_error_handler__"}
    return found


def describe_graph(builder: StateGraph, directory: Path, depth: int = 0) -> dict:
    drawn = like(builder).compile().get_graph()
    nodes = []
    for name in drawn.nodes:
        if name in (START, END):
            nodes.append({"id": name, "kind": "start" if name == START else "end"})
        elif name in builder.nodes:
            node = {"id": name, "decides": bool(builder.nodes[name].ends), **describe_node(builder.nodes[name].runnable, directory, depth)}
            nodes.append({**node, "chooses": True} if node["decides"] and only_chooses(node) else node)
        else:
            nodes.append({"id": name, "kind": "step"})
    routers = routers_of(builder, directory)
    edges = []
    for edge in drawn.edges:
        if edge.conditional and (choices := choices_of(builder, edge.source)) is not None and edge.target not in choices:
            continue  # LangGraph also draws one to a node with defer=True, which nobody wrote
        labels = [str(edge.data)] if edge.data is not None else []
        if edge.conditional and not labels:
            labels = labels_of(builder, edge.source, edge.target)
        edges.append({
            "from": edge.source, "to": edge.target, "conditional": bool(edge.conditional), "label": ", ".join(labels),
            **({"by": by} if edge.conditional and (by := next((r["id"] for r, goes in routers if r["of"] == edge.source and goes(edge.target)), None)) else {}),
        })
    return {"nodes": nodes, "edges": edges, "routers": [router for router, _ in routers]}


def routers_of(builder: StateGraph, directory: Path) -> list[tuple[dict, Callable]]:
    """The deciding functions of conditional edges that the author wrote, each with whether it can lead to a node. LangGraph has them on the lines,
    not as nodes. `id` is the path that _dock_routes.py tells their choices under, when a node has one of them."""
    found = []
    for source, branches in builder.branches.items():
        own = []
        for branch in branches.values():
            function = function_of(branch.path)
            about = describe_function(function, directory) if function is not None else {}
            if about.get("file") and function.__name__ != "<lambda>":
                own.append(({"kind": "router", "title": function.__name__, "of": source, **about}, lambda to, ends=branch.ends: ends is None or to in ends.values()))
        found += [({"id": router_id(source, i if len(branches) > 1 else 0), **router}, goes) for i, (router, goes) in enumerate(own, 1)]
    return found


def router_id(source: str, number: int = 0) -> str:
    return f"{source} → {number}" if number else f"{source} →"


def only_chooses(node: dict) -> bool:
    """Whether a node saves nothing and asks nobody: all that it returns is Command(goto=...), as its code says."""
    if node["kind"] != "function" or node.get("asks") or not node.get("source"):
        return False
    try:
        function = ast.parse(node["source"]).body[0]
    except (SyntaxError, IndexError):
        return False
    if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
        return False
    given, left = [], list(function.body)
    while left:
        one = left.pop()
        if isinstance(one, ast.Yield | ast.YieldFrom):
            return False
        if isinstance(one, ast.Return):
            given.append(one.value)
        if not isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda):  # what these return is not the node's
            left += ast.iter_child_nodes(one)

    def goes(value) -> bool:
        if isinstance(value, ast.IfExp):
            return goes(value.body) and goes(value.orelse)
        return isinstance(value, ast.Call) and getattr(value.func, "id", getattr(value.func, "attr", "")) == "Command" and not value.args and [k.arg for k in value.keywords] == ["goto"]

    return bool(given) and all(map(goes, given))


def choices_of(builder: StateGraph, source: str) -> set[str] | None:
    """Where a node can decide to go, or None when it does not say."""
    branches = builder.branches.get(source, {}).values()
    if any(branch.ends is None for branch in branches):
        return None
    node = builder.nodes.get(source)
    return {end for branch in branches for end in branch.ends.values()} | set(node.ends or () if node else ())


def labels_of(builder: StateGraph, source: str, target: str) -> list[str]:
    """The answers of a deciding function that lead to `target`, when they are not simply its name."""
    found = []
    for branch in builder.branches.get(source, {}).values():
        for answer, end in (branch.ends or {}).items():
            if end == target and str(answer) != str(target):
                found.append(str(answer))
    return found


def model_of(runnable) -> str | None:
    """The model name on a LangChain runnable or bound chat model, when present."""
    if hasattr(runnable, "bound"):
        return model_of(runnable.bound)
    if isinstance(runnable, RunnableSequence):
        return next((m for step in runnable.steps if (m := model_of(step))), None)
    for attr in ("model_name", "model"):
        val = getattr(runnable, attr, None)
        if isinstance(val, str) and val:
            return val
    return None


def describe_node(runnable, directory: Path, depth: int) -> dict:
    inner = getattr(runnable, "builder", None)
    if isinstance(inner, StateGraph):
        return {"kind": "graph", "graph": describe_graph(inner, directory, depth + 1) if depth < MAX_DEPTH else None}
    if isinstance(runnable, ToolNode):
        return {"kind": "tools", "tools": [describe_tool(t) for t in runnable.tools_by_name.values()]}
    function = function_of(runnable)
    if function is None:
        model = model_of(runnable)
        return {"kind": "chain" if isinstance(runnable, RunnableSequence) else "step", "prompts": prompts_in(runnable), **({"model": model} if model else {})}
    about = describe_function(function, directory)
    if depth < MAX_DEPTH and (found := within(function, directory, lambda one: describe_function(one, directory), describe_tool, lambda one: describe_graph(one, directory, depth + 1))):
        return {**about, "kind": "agent" if found["agent"] else "graph", "graph": found["graph"]}
    return {"kind": "function", **about}


def describe_tool(tool) -> dict:
    try:
        arguments = [
            {"name": name, "type": type_of(schema), "description": schema.get("description", ""),
             "default": repr(schema["default"]) if "default" in schema else None}
            for name, schema in tool.args.items()
        ]
    except Exception:
        arguments = []
    return {"name": tool.name, "description": tool.description or "", "args": arguments}


def type_of(schema: dict) -> str:
    if "anyOf" in schema:
        return " or ".join(type_of(s) for s in schema["anyOf"])
    return str(schema.get("type") or schema.get("$ref", "any").rsplit("/", 1)[-1])


def function_of(runnable):
    """The author's function behind a node, or None."""
    function = getattr(runnable, "func", None) or getattr(runnable, "afunc", None)
    while isinstance(function, functools.partial):  # LangGraph wraps a plain function to run in a thread
        function = next((a for a in function.args if inspect.isroutine(a)), function.func)
    if function is None or isinstance(function, Runnable):
        return None
    if not (inspect.isfunction(function) or inspect.ismethod(function)):
        function = getattr(type(function), "__call__", None)
    return inspect.unwrap(function) if function is not None else None


def describe_function(function, directory: Path) -> dict:
    try:
        path = Path(inspect.getsourcefile(function)).resolve().relative_to(directory.resolve())
        lines, line = inspect.getsourcelines(function)
    except (TypeError, ValueError, OSError):  # not a file of this agent: name where it comes from
        return {"from": f"{getattr(function, '__module__', '')}.{getattr(function, '__qualname__', '')}".strip(".")}
    source = textwrap.dedent("".join(lines))
    code = getattr(function, "__code__", None)
    model = next(
        (m for name in names_of(code) if isinstance(val := getattr(function, "__globals__", {}).get(name), Runnable) and (m := model_of(val))),
        None,
    )
    return {
        "file": path.as_posix(), "line": line, "source": source,
        "asks": code is not None and "interrupt" in code.co_names,
        "prompts": prompts_used(function, source),
        **({"model": model} if model else {}),
    }


def prompts_used(function, source: str) -> list[dict]:
    """System messages written in the function, and the named prompts it uses. Nothing is guessed."""
    found = []
    names = names_of(getattr(function, "__code__", None))
    for name in names:
        value = getattr(function, "__globals__", {}).get(name)
        if isinstance(value, str) and PROMPT_NAME.search(name):
            found.append({"name": name, "text": value})
        elif isinstance(value, BaseMessage) and value.type == "system" and isinstance(value.content, str):
            found.append({"name": name, "text": value.content})
        elif isinstance(value, Runnable):
            found += [{**p, "name": p["name"] or name} for p in prompts_in(value)]
    try:
        tree = ast.parse(source)
    except SyntaxError:  # a lambda in the middle of a line
        return found
    for node in ast.walk(tree):
        text = None
        if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "SystemMessage":
            text = next((a for a in [*node.args, *(k.value for k in node.keywords if k.arg == "content")]), None)
        elif isinstance(node, ast.Tuple) and len(node.elts) == 2 and constant(node.elts[0]) == "system":
            text = node.elts[1]
        elif isinstance(node, ast.Dict):
            pairs = {constant(k): v for k, v in zip(node.keys, node.values) if k is not None}
            if constant(pairs.get("role")) == "system":
                text = pairs.get("content")
        if constant(text) is not None:
            found.append({"name": "", "text": constant(text)})
    return found


def names_of(code) -> list[str]:
    """The names that a function uses, also in functions made inside it."""
    if code is None:
        return []
    return list(dict.fromkeys([*code.co_names, *(name for one in code.co_consts if inspect.iscode(one) for name in names_of(one))]))


def constant(node) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def prompts_in(runnable) -> list[dict]:
    """The prompt templates a chain is made of."""
    if isinstance(runnable, RunnableSequence):
        return [p for step in runnable.steps for p in prompts_in(step)]
    if isinstance(runnable, PromptTemplate):
        return [{"name": "", "text": runnable.template}]
    if isinstance(runnable, ChatPromptTemplate):
        found = []
        for message in runnable.messages:
            template = getattr(getattr(message, "prompt", None), "template", None)
            text = template if isinstance(template, str) else getattr(message, "content", None)
            if isinstance(text, str):
                found.append({"name": type(message).__name__.removesuffix("MessagePromptTemplate").lower(), "text": text})
        return found
    return []
