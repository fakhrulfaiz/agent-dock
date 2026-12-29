"""The agents in the code of a project, and which of them leads the others. Only read from the code: nothing is run.

One agent can be a node of another, be called in the function of a node or in a tool, or be handed over to. The one that nobody else uses, and that uses the
most others, is what a person means by "the agent". When plain Python calls them in turn, the function that does so leads them.
"""

from __future__ import annotations

import ast
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

Place = tuple[str, str]  # (module, name)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
LEADS = ("supervisor", "orchestrat", "manager", "triage", "coordinator", "root", "main", "lead")  # only when the calls do not say it


@dataclass
class Part:
    kind: str  # the framework
    place: Place
    sure: int  # how likely it is that it can be loaded by this name
    uses: list[Place] = field(default_factory=list)  # other parts, also through others
    runs_in: list[str] = field(default_factory=list)  # files that have it work, the web app first
    web: int = 0  # whether the web app of the project has it work, see web_app

    @property
    def entry(self) -> str:
        return ":".join(self.place)


@dataclass
class Together:
    """A function of plain Python that has several agents work."""

    place: Place
    uses: list[Place]
    waits: bool  # async
    takes: bool  # one text, so a message can be given to it


def _main(node: ast.stmt) -> bool:
    return isinstance(node, ast.If) and "__name__" in ast.unparse(node.test)


def statements(body: list[ast.stmt]) -> Iterator[ast.stmt]:
    """Those that run when the file is imported, also under `if` and `try`."""
    for node in body:
        if _main(node):
            continue
        yield node
        if not isinstance(node, (*FUNCTIONS, ast.ClassDef)):
            for name in ("body", "orelse", "finalbody"):
                yield from statements(getattr(node, name, None) or [])
            for one in getattr(node, "handlers", []):
                yield from statements(one.body)


def _root(node: ast.AST | None) -> str:
    """`builder` of `builder.add_node(…).compile()`."""
    while isinstance(node, (ast.Attribute, ast.Call, ast.Subscript, ast.Await)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else ""


class Uses:
    """What each name at the top of a file needs, over all files of the project."""

    def __init__(self, trees: dict[str, ast.Module]) -> None:
        self.trees = trees
        self.brought: dict[str, dict[str, Place]] = {}  # by module: a name there, and where it comes from. An empty name is the module itself
        self.made: dict[Place, list[ast.AST]] = {}
        for module, tree in trees.items():
            self._read(module, tree)
        self.known: dict[Place, set[Place]] = {}

    def module(self, name: str) -> str | None:
        if name in self.trees:
            return name
        found = [one for one in self.trees if one.endswith(f".{name}")]  # a project whose code is in src/
        return found[0] if len(found) == 1 else None

    def _read(self, module: str, tree: ast.Module) -> None:
        brought = self.brought[module] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                name = node.module or ""
                if node.level:
                    # `a.b` may be a/b.py or a/b/__init__.py, so both are tried.
                    parts = module.split(".")
                    ways = [".".join(filter(None, [*parts[:len(parts) - up], name])) for up in (node.level, node.level - 1)]
                else:
                    ways = [name]
                for a in node.names:
                    for way in ways:
                        if there := self.module(f"{way}.{a.name}" if way else a.name):
                            brought[a.asname or a.name] = (there, "")
                        elif there := self.module(way):
                            brought[a.asname or a.name] = (there, a.name)
                        else:
                            continue
                        break
            elif isinstance(node, ast.Import):
                for a in node.names:
                    if there := self.module(a.name):
                        brought[a.asname or a.name] = (there, "")
        for node in statements(tree.body):
            if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
                self._add(module, node.name, node)
                for one in node.decorator_list:  # @agent.tool: the agent uses this function
                    if root := _root(one):
                        self._add(module, root, ast.Name(node.name))
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and node.value is not None:
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    for one in target.elts if isinstance(target, ast.Tuple) else [target]:
                        if root := _root(one):  # also triage.handoffs = […]
                            self._add(module, root, node.value)
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and (root := _root(node.value.func)):
                self._add(module, root, node.value)

    def _add(self, module: str, name: str, node: ast.AST) -> None:
        self.made.setdefault((module, name), []).append(node)

    def find(self, place: Place) -> Place | None:
        """Where a name is really made, through files that only pass it on."""
        for _ in range(8):
            if place in self.made:
                return place
            if (following := self.brought.get(place[0], {}).get(place[1])) is None:
                return None
            place = following
        return None

    def behind(self, module: str) -> set[str]:
        """The files that it brings in, also through others."""
        seen, open_ = set(), [module]
        while open_:
            for there, _ in self.brought[open_.pop()].values():
                if there not in seen:
                    seen.add(there)
                    open_.append(there)
        return seen

    def direct(self, place: Place) -> set[Place]:
        if place in self.known:
            return self.known[place]
        module, found = place[0], set()
        for top in self.made.get(place, ()):
            for node in ast.walk(top):
                if isinstance(node, ast.Name):
                    found.add(self.find((module, node.id)))
                elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and self.brought[module].get(node.value.id, ("", "?"))[1] == "":
                    found.add(self.find((self.brought[module][node.value.id][0], node.attr)))
        self.known[place] = found - {None, place}
        return self.known[place]

    def all(self, place: Place) -> set[Place]:
        seen, open_ = set(), [place]
        while open_:
            for one in self.direct(open_.pop()) - seen:
                seen.add(one)
                open_.append(one)
        return seen


def connect(parts: list[Part], uses: Uses) -> None:
    places = {one.place for one in parts}
    for one in parts:
        one.uses = sorted((uses.all(one.place) & places) - {one.place})
    tops = leading(parts)
    homes = {module for module, _ in places}
    for module, tree in uses.trees.items():
        if module in homes or any(home.startswith(f"{module}.") for home in homes):
            continue  # a package that only passes it on
        web, file = web_app(tree), f"{module.replace('.', '/')}.py"
        near = uses.behind(module) if web else set()
        reached = {uses.find(place) for place in uses.brought[module].values()}
        for one in tops:
            if one.place in reached or one.place[0] in near:
                one.runs_in = sorted({*one.runs_in, file}, key=lambda path: (not web or path != file, path))
                one.web = max(one.web, web)


SERVERS = {"FastAPI", "Flask", "Starlette", "Quart", "Sanic", "Litestar"}
PAGES = {"gradio", "streamlit", "chainlit"}


def web_app(tree: ast.Module) -> int:
    """2 for a server, 1 for a page that is often only a demo, else 0."""
    calls = {node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "") for node in ast.walk(tree) if isinstance(node, ast.Call)}
    if calls & SERVERS:
        return 2
    brought = {(node.module or "").split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    return int(bool(PAGES & (brought | {a.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for a in node.names})))


def leading(parts: list[Part]) -> list[Part]:
    """Those that no other one uses. Two that hand over to each other count for one another."""
    by = {one.place: one for one in parts}
    return [one for one in parts if not any(one.place in other.uses and other.place not in one.uses for other in by.values() if other is not one)]


def leader(parts: list[Part], uses: Uses) -> Part | None:
    """The best one: one that can be loaded without arguments, then the one that the web app has work, then the one that uses the most others."""
    found = leading(parts)
    if not found:
        return None
    direct = lambda one: len(uses.direct(one.place) & {p.place for p in parts})  # noqa: E731
    named = lambda one: any(word in one.entry.lower() for word in LEADS)  # noqa: E731
    # Of equal ones in a file the last counts, and of equal files the first.
    best, most = None, None
    for one in found:
        weight = (one.sure > 10, one.web, len(one.uses), direct(one), bool(one.runs_in), bool(one.uses) and named(one), one.sure)
        if most is None or weight > most or (weight == most and one.place[0] == best.place[0]):
            best, most = one, weight
    return best


def together(parts: list[Part], uses: Uses, trees: dict[str, ast.Module]) -> Together | None:
    """The outermost function that has several agents work which do not know each other. One that a message can be given to goes before others."""
    tops = {one.place for one in leading(parts)}
    if len(tops) < 2:
        return None
    ours = {one.place for one in parts}
    found: list[Together] = []
    for module, tree in trees.items():
        for node in tree.body:
            if not isinstance(node, FUNCTIONS) or node.decorator_list or (module, node.name) in ours:  # a decorated one answers a request, for example
                continue
            reached = uses.all((module, node.name))
            if len(reached & tops) > 1:
                args = [*node.args.posonlyargs, *node.args.args]
                needed = args[:len(args) - len(node.args.defaults)]
                only_text = len(needed) == 1 or not needed and len(args) == 1
                said = args[0].annotation if args else None
                takes = only_text and not any(d is None for d in node.args.kw_defaults) and (said is None or ast.unparse(said) in ("str", "'str'", "str | None", "Optional[str]"))
                found.append(Together((module, node.name), sorted(reached & ours), isinstance(node, ast.AsyncFunctionDef), takes))
    if not found:
        return None
    most = max(len(set(one.uses) & tops) for one in found)
    found = [one for one in found if len(set(one.uses) & tops) == most]
    usable = [one for one in found if one.takes] or found
    outer = [one for one in usable if not any(one.place in uses.all(other.place) for other in usable if other is not one)]
    return (outer or usable)[0]


def read(trees: dict[str, ast.Module], candidates: Callable[[str, ast.Module], Iterator[tuple[str, int, str]]]) -> tuple[list[Part], Uses]:
    """`candidates` gives (framework, how sure, name) for each agent of a file."""
    uses = Uses(trees)
    found: dict[Place, Part] = {}
    for module, tree in trees.items():
        for kind, sure, name in candidates(module, tree):
            found.setdefault((module, name), Part(kind, (module, name), sure))  # a file can use two frameworks
    parts = list(found.values())
    connect(parts, uses)
    return parts, uses
