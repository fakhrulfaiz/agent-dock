"""The graph that the function of a node makes and runs itself. LangGraph knows nothing of it until it runs, so it is read from the code: nothing is called here."""

from __future__ import annotations

import ast
import inspect
import sys
import textwrap
from collections.abc import Callable
from pathlib import Path

START, END = "__start__", "__end__"
ENDS = {"START": START, "END": END, START: START, END: END}
READY = {"create_react_agent": "agent", "create_agent": "model", "create_deep_agent": "model"}  # by function: what its model node is called
SERVERS = {"MultiServerMCPClient", "load_mcp_tools", "mcp_tools"}
MOST = 40  # functions that are followed, one from another
Tree = ast.FunctionDef | ast.AsyncFunctionDef


def called(node: ast.AST | None) -> str:
    function = node.func if isinstance(node, ast.Call) else None
    return function.attr if isinstance(function, ast.Attribute) else function.id if isinstance(function, ast.Name) else ""


def text_in(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def tree_of(function, directory: Path) -> Tree | None:
    """Its source, when it is a function in a file of the agent."""
    try:
        path = Path(inspect.getsourcefile(function)).resolve().relative_to(directory.resolve())
        if any(part in (".venv", "site-packages", "node_modules") for part in path.parts):
            return None
        [made] = ast.parse(textwrap.dedent(inspect.getsource(function))).body
    except (TypeError, ValueError, OSError, SyntaxError):
        return None
    return made if isinstance(made, Tree) else None


class Within:
    """What one node uses, through the functions it calls."""

    def __init__(self, function, directory: Path) -> None:
        self.directory = directory
        self.functions: list[tuple[object, Tree]] = []
        self.ready: dict[int, object] = {}  # graphs that are made already, which it runs
        self.tools: dict[str, object] = {}
        self.servers = False
        waiting, seen = [function], set()
        while waiting and len(self.functions) < MOST:
            one = waiting.pop(0)
            if id(one) in seen or (tree := tree_of(one, directory)) is None:
                continue
            seen.add(id(one))
            self.functions.append((one, tree))
            for name in dict.fromkeys(n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)):
                self.servers = self.servers or name in SERVERS
                value = self.value(one, tree, name)
                if inspect.isfunction(value):
                    waiting.append(inspect.unwrap(value))
                elif type(getattr(value, "builder", None)).__name__ == "StateGraph":
                    self.ready[id(value)] = value
                else:
                    self.take_tools(value)

    @staticmethod
    def value(function, tree: Tree, name: str):
        """What a name means there. An import inside the function counts when its module is loaded anyway."""
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and not node.level:
                for a in node.names:
                    if (a.asname or a.name) == name:
                        return getattr(sys.modules.get(node.module or ""), a.name, None)
        return getattr(function, "__globals__", {}).get(name)

    def take_tools(self, value) -> None:
        for one in value if isinstance(value, (list, tuple)) else [value]:
            if hasattr(one, "args_schema") and isinstance(getattr(one, "name", None), str) and not isinstance(one, type):
                self.tools[one.name] = one


def within(function, directory: Path, describe: Callable, describe_tool: Callable, describe_graph: Callable) -> dict | None:
    """The one graph that a function runs, as `graph`, and whether it is an `agent`. None when there is none, or when it is not sure which one."""
    found = Within(function, directory)
    drawn = [(describe_graph(one.builder), one) for one in found.ready.values()]
    for of, tree in found.functions:
        for node in ast.walk(tree):
            if called(node) == "StateGraph":
                drawn.append((written(of, tree, node, found, describe, describe_tool), None))
            elif called(node) in READY and isinstance(node, ast.Call):
                drawn.append((ready_made(READY[called(node)], tools_of(found, describe_tool)), None))
    if len(drawn) != 1 or drawn[0][0] is None:
        return None
    [(graph, _)] = drawn
    return {"graph": graph, "agent": uses_tools(graph)}


def tools_of(found: Within, describe_tool: Callable) -> list[dict]:
    more = [{"name": "MCP tools", "description": "Known once the agent runs", "args": []}] if found.servers else []
    return [*(describe_tool(one) for one in found.tools.values()), *more]


def line(start: str, end: str, conditional: bool = False, label: str = "") -> dict:
    return {"from": start, "to": end, "conditional": conditional, "label": label}


def ready_made(model: str, tools: list[dict]) -> dict:
    nodes = [{"id": START, "kind": "start"}, {"id": model, "kind": "step"}, {"id": END, "kind": "end"}]
    if not tools:
        return {"nodes": nodes, "edges": [line(START, model), line(model, END)]}
    nodes.insert(2, {"id": "tools", "kind": "tools", "tools": tools})
    return {"nodes": nodes, "edges": [line(START, model), line(model, "tools", True), line("tools", model), line(model, END, True)]}


def uses_tools(graph: dict) -> bool:
    """A model that goes to its tools and back until it is done."""
    tools = {n["id"] for n in graph["nodes"] if n["kind"] == "tools"}
    lines = {(e["from"], e["to"]) for e in graph["edges"]}
    return any(a in tools and (b, a) in lines for a, b in lines)


def written(function, tree: Tree, made: ast.Call, found: Within, describe: Callable, describe_tool: Callable) -> dict | None:
    """The graph that add_node and add_edge describe. None when one of them cannot be read."""
    builder = next((n.targets[0].id for n in ast.walk(tree) if isinstance(n, ast.Assign) and n.value is made and isinstance(n.targets[0], ast.Name)), None)
    if builder is None:
        return None
    nodes, edges = {START: {"id": START, "kind": "start"}}, []
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and getattr(n.func.value, "id", "") == builder]

    def end(node: ast.AST | None) -> str:
        name = ENDS.get(node.id) if isinstance(node, ast.Name) else text_in(node)
        if name is None:
            raise ValueError
        return name

    try:
        for call in sorted(calls, key=lambda c: (c.lineno, c.col_offset)):
            given = {k.arg: k.value for k in call.keywords}
            arg = lambda i, name: call.args[i] if len(call.args) > i else given.get(name)  # noqa: B023, E731
            what = call.func.attr
            if what == "add_node":
                first, runs = arg(0, "node"), arg(1, "action")
                name = text_in(first) or (first.id if isinstance(first, ast.Name) and runs is None else None)
                if name is None:
                    return None
                nodes[name] = {"id": name, **node_of(function, tree, name, runs if runs is not None else first, found, describe, describe_tool)}
            elif what == "add_edge":
                starts = arg(0, "start_key")
                edges += [line(end(one), end(arg(1, "end_key"))) for one in (starts.elts if isinstance(starts, (ast.List, ast.Tuple)) else [starts])]
            elif what == "set_entry_point":
                edges.append(line(START, end(arg(0, "key"))))
            elif what == "set_finish_point":
                edges.append(line(end(arg(0, "key")), END))
            elif what in ("add_conditional_edges", "set_conditional_entry_point"):
                entry = what == "set_conditional_entry_point"
                start = START if entry else end(arg(0, "source"))
                for answer, to in ways(function, tree, arg(0 if entry else 1, "path"), arg(1 if entry else 2, "path_map"), end):
                    edges.append(line(start, to, True, "" if answer == to else answer))
            elif what == "add_sequence":
                return None
    except ValueError:
        return None
    if len(nodes) == 1 or any(name not in nodes for e in edges for name in (e["from"], e["to"]) if name != END):
        return None
    nodes[END] = {"id": END, "kind": "end"}
    return {"nodes": list(nodes.values()), "edges": edges}


def ways(function, tree: Tree, path: ast.AST | None, ends: ast.AST | None, end: Callable) -> list[tuple[str, str]]:
    """What a condition can answer, and where each answer goes. Nothing when the code does not say it."""
    if isinstance(ends, ast.Dict):
        return [(end(k) if isinstance(k, ast.Name) else str(getattr(k, "value", "")), end(v)) for k, v in zip(ends.keys, ends.values)]
    if isinstance(ends, (ast.List, ast.Tuple)):
        return [(end(one), end(one)) for one in ends.elts]
    if ends is not None or not isinstance(path, ast.Name):
        return []
    if path.id == "tools_condition":
        return [("tools", "tools"), (END, END)]
    decides = named(function, tree, path.id)
    back = getattr(decides, "returns", None)
    if isinstance(back, ast.Subscript) and getattr(back.value, "id", getattr(back.value, "attr", "")) == "Literal":
        return [(end(one), end(one)) for one in (back.slice.elts if isinstance(back.slice, ast.Tuple) else [back.slice])]
    return []


def named(function, tree: Tree, name: str) -> Tree | None:
    """The source of a function by its name, also when it is made in this one."""
    inner = next((n for n in ast.walk(tree) if isinstance(n, Tree) and n.name == name), None)
    if inner is not None:
        return inner
    value = Within.value(function, tree, name)
    try:
        return ast.parse(textwrap.dedent(inspect.getsource(value))).body[0] if inspect.isfunction(value) else None
    except (OSError, SyntaxError):
        return None


def node_of(function, tree: Tree, name: str, runs: ast.AST, found: Within, describe: Callable, describe_tool: Callable) -> dict:
    if called(runs) == "ToolNode":
        return {"kind": "tools", "tools": tools_of(found, describe_tool)}
    # `make_node(tools)` gives the function that runs, so what is written there is what the node does.
    by = runs.id if isinstance(runs, ast.Name) else called(runs)
    value = Within.value(function, tree, by) if by else None
    about = describe(value) if inspect.isfunction(value) else {}
    own = named(function, tree, by) if by else None
    # A person's own node for tools reads what the model asked for and answers it.
    answers = own is not None and "tools" in name and any(getattr(n, "id", getattr(n, "attr", "")) == "ToolMessage" for n in ast.walk(own))
    return {**about, "kind": "tools", "tools": tools_of(found, describe_tool)} if answers else {**about, "kind": "function"}
