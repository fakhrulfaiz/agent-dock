"""The graph that the function of a node makes and runs itself. LangGraph knows nothing of it until it runs, so it is read from the code: nothing is called here."""

from __future__ import annotations

import ast
import asyncio
import inspect
import os
import re
import shlex
import shutil
import sys
import textwrap
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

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
        self.ready: dict[int, tuple[str, object]] = {}  # graphs that are made already, which it runs, with their names
        self.tools: dict[str, object] = {}
        self.servers = False
        self.connections: dict[str, tuple[dict, str | None]] = {}  # of MCP servers that its code names: how each is reached, and where that is written
        waiting, seen = [function], set()
        while waiting and len(self.functions) < MOST:
            one = waiting.pop(0)
            if id(one) in seen or (tree := tree_of(one, directory)) is None:
                continue
            seen.add(id(one))
            self.functions.append((one, tree))
            self.take_servers(one, tree)
            for value, name in self.kept(one, tree):  # in an object, as in self.graph
                if inspect.ismethod(value):
                    waiting.append(value)
                elif is_graph(value):
                    self.ready[id(value)] = name, value
                else:
                    self.take_tools(value)
            for name in dict.fromkeys(n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)):
                self.servers = self.servers or name in SERVERS
                value = self.value(one, tree, name)
                if type(value).__name__ == "MultiServerMCPClient":  # made when the file was loaded
                    self.servers = True
                    self.keep_servers(getattr(value, "connections", None))
                if inspect.isfunction(value):
                    waiting.append(inspect.unwrap(value))
                elif is_graph(value):
                    self.ready[id(value)] = name, value
                else:
                    self.take_tools(value)

    def kept(self, function, tree: Tree) -> list[tuple[object, str]]:
        """What the objects of the agent hold that the function uses. Nothing is worked out: only what is there already."""
        found, me = {}, getattr(function, "__self__", None)
        first = tree.args.args[0].arg if me is not None and tree.args.args else None
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute) or not isinstance(node.value, ast.Name):
                continue
            of = me if node.value.id == first else self.value(function, tree, node.value.id)
            if of is None or inspect.ismodule(of) or inspect.isclass(of) or is_graph(of):
                continue
            value = getattr(of, "__dict__", {}).get(node.attr)
            if value is None and inspect.isfunction(inspect.getattr_static(type(of), node.attr, None)):
                value = getattr(of, node.attr)
            if value is not None:
                found[node.attr] = value, node.attr
        return list(found.values())

    @staticmethod
    def value(function, tree: Tree, name: str):
        """What a name means there. An import inside the function counts when its module is loaded anyway."""
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and not node.level:
                for a in node.names:
                    if (a.asname or a.name) == name:
                        return getattr(sys.modules.get(node.module or ""), a.name, None)
        return getattr(function, "__globals__", {}).get(name)

    def take_servers(self, function, tree: Tree) -> None:
        """What is given to a client of MCP servers, when that is there already or written out."""
        for node in ast.walk(tree):
            if called(node) != "MultiServerMCPClient":
                continue
            given = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "connections"), None)
            if isinstance(given, ast.Name) and (value := self.value(function, tree, given.id)) is None:
                given = next((n.value for n in ast.walk(tree) if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == given.id for t in n.targets)), None)
            elif isinstance(given, ast.Name):
                self.keep_servers(value)
                continue
            try:
                self.keep_servers(ast.literal_eval(given))
            except (ValueError, TypeError, SyntaxError):
                pass  # worked out while it runs

    def keep_servers(self, value) -> None:
        if isinstance(value, dict):
            place = written_at(value, self.directory)
            self.connections |= {str(name): (dict(one), place) for name, one in value.items() if isinstance(one, dict)}

    def take_tools(self, value) -> None:
        for one in value if isinstance(value, (list, tuple)) else [value]:
            if hasattr(one, "args_schema") and isinstance(getattr(one, "name", None), str) and not isinstance(one, type):
                self.tools[one.name] = one


def is_graph(value) -> bool:
    return type(getattr(value, "builder", None)).__name__ == "StateGraph"


def within(function, directory: Path, describe: Callable, describe_tool: Callable, describe_graph: Callable) -> dict | None:
    """The graph that a function runs, as `graph`, and whether it is an `agent`. With several, each is a node of that graph, without lines, as their
    order is not known. None when there is none, or when one of them cannot be read."""
    found = Within(function, directory)
    drawn = [(describe_graph(one.builder), name) for name, one in found.ready.values()]
    for of, tree in found.functions:
        for node in ast.walk(tree):
            if called(node) == "StateGraph":
                drawn.append((written(of, tree, node, found, describe, describe_tool), name_for(tree, node, of is not found.functions[0][0])))
            elif called(node) in READY and isinstance(node, ast.Call):
                drawn.append((ready_made(READY[called(node)], tools_of(found, describe_tool)), name_for(tree, node, of is not found.functions[0][0])))
    if not drawn or any(graph is None for graph, _ in drawn):
        return None
    if len(drawn) == 1:
        return {"graph": drawn[0][0], "agent": uses_tools(drawn[0][0])}
    nodes: dict[str, dict] = {}
    for graph, name in drawn:
        own, number = name, 2
        while own in nodes:
            own, number = f"{name}_{number}", number + 1
        nodes[own] = {"id": own, "kind": "agent" if uses_tools(graph) else "graph", "graph": graph}
    return {"graph": {"nodes": list(nodes.values()), "edges": [], "several": True}, "agent": False}


def name_for(tree: Tree, made: ast.Call, by_function: bool) -> str:
    """What the author calls a graph: the function that makes it, or its variable in the node's own function."""
    variable = next((n.targets[0].id for n in ast.walk(tree) if isinstance(n, ast.Assign) and any(one is made for one in ast.walk(n.value)) and isinstance(n.targets[0], ast.Name)), "")
    others = sum(called(n) == "StateGraph" or called(n) in READY for n in ast.walk(tree) if isinstance(n, ast.Call))
    return tree.name if by_function and others == 1 or not variable else variable


connections: dict[str, dict] = {}  # of all MCP servers that were found, so that they can be asked for their tools
SECRET = re.compile("KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL", re.IGNORECASE)


def written_at(value, directory: Path) -> str | None:
    """The file and line where the agent gives this value a name."""
    for module in list(sys.modules.values()):
        try:
            path = Path(module.__file__).resolve().relative_to(directory.resolve())
            names = {name for name, one in vars(module).items() if one is value}
        except (AttributeError, TypeError, ValueError, OSError):
            continue
        if not names or ".venv" in path.parts:
            continue
        try:
            nodes = ast.parse((directory / path).read_text(encoding="utf-8")).body
        except (OSError, SyntaxError, ValueError):
            continue
        for node in nodes:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
            if any(getattr(target, "id", None) in names for target in targets):
                return f"{path.as_posix()}:{node.lineno}"
    return None


def without_secrets(text: str) -> str:
    for name, value in os.environ.items():
        if SECRET.search(name) and len(value) > 5:
            text = text.replace(value, f"${name}")
    return text


def about_server(name: str, given: dict, place: str | None) -> dict:
    """What a person has to know of it. The values of its variables and headers are not told."""
    about: dict = {"name": name, **({"place": place} if place else {})}
    if command := given.get("command"):
        about["command"] = without_secrets(shlex.join([str(command), *map(str, given.get("args") or [])]))
        if shutil.which(str(command)) is None:
            about["missing"] = str(command)
    elif url := given.get("url"):
        parts = urlsplit(str(url))
        about["url"] = without_secrets(f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path}")
    values = {**(given.get("env") or {}), **(given.get("headers") or {})}
    if values:
        about["needs"] = [{"name": str(key), "set": bool(value)} for key, value in values.items()]
    return about


async def offered(describe_tool: Callable, seconds: float) -> dict:
    """The tools of each server that was found, or why it does not answer. It starts or reaches them as the agent would."""
    from langchain_mcp_adapters.client import MultiServerMCPClient

    async def ask(name: str, one: dict) -> dict:
        try:
            async with asyncio.timeout(seconds):
                return {"tools": [describe_tool(tool) for tool in await MultiServerMCPClient({name: one}).get_tools()]}
        except TimeoutError:
            return {"problem": f"It did not answer in {seconds:.0f} seconds"}
        except Exception as error:
            while isinstance(error, BaseExceptionGroup):
                error = error.exceptions[0]
            return {"problem": without_secrets(str(error) or type(error).__name__)[:500]}

    known = dict(connections)
    return dict(zip(known, await asyncio.gather(*(ask(name, one) for name, one in known.items()))))


def tools_of(found: Within, describe_tool: Callable) -> list[dict]:
    more = []
    if found.connections:
        more = [{"name": "MCP tools", "description": "", "args": [], "servers": [about_server(name, one, place) for name, (one, place) in found.connections.items()]}]
        connections.update({name: one for name, (one, _) in found.connections.items()})
    elif found.servers:
        more = [{"name": "MCP tools", "description": "Known once the agent runs", "args": []}]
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
    nodes, edges, routers = {START: {"id": START, "kind": "start"}}, [], []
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
                path = arg(0 if entry else 1, "path")
                value = Within.value(function, tree, path.id) if isinstance(path, ast.Name) else None
                about = describe(value) if inspect.isfunction(value) else {}
                by = f"{start} →" if about.get("file") and all(one["of"] != start for one in routers) else None
                if by:
                    routers.append({"id": by, "kind": "router", "title": path.id, "of": start, **about})
                for answer, to in ways(function, tree, path, arg(1 if entry else 2, "path_map"), end):
                    edges.append({**line(start, to, True, "" if answer == to else answer), **({"by": by} if by else {})})
            elif what == "add_sequence":
                return None
    except ValueError:
        return None
    if len(nodes) == 1 or any(name not in nodes for e in edges for name in (e["from"], e["to"]) if name != END):
        return None
    nodes[END] = {"id": END, "kind": "end"}
    return {"nodes": list(nodes.values()), "edges": edges, "routers": routers}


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
