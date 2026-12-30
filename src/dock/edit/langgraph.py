"""Nodes and lines of a LangGraph graph: add, connect and remove them in the file that builds it."""

from __future__ import annotations

import ast
import keyword
import re
from collections.abc import Sequence

from dock.edit import Action, Field, Offers, Project, filled, model_fields, servers_field, tools_field
from dock.edit.pieces import (
    Piece, change_function, file_field, found_functions, function_in, good_name, names_of, new_tool, put_function, text_of, tool_fields,
)
from dock.edit.routers import NOTHING, OTHERWISE, RULES, Router, chooser, routers_in, same
from dock.edit.source import Source, called, from_server, names_in, option, text_in
from dock.edit.state import ANSWERS, LIST, State, kind_of, may_miss
from dock.files import FileProblem
from dock.starters import TOOLS, Model, literal

START, END = "__start__", "__end__"
NAMES = {START: "Start", END: "End"}
BUILDS = {"add_node", "add_edge", "add_conditional_edges", "add_sequence", "set_entry_point", "set_finish_point", "set_conditional_entry_point"}
TOOL = "from langchain_core.tools import tool"
TOOL_NODE = {"what": "tools"}
MODEL = {"what": "model"}
AGENT = {"what": "agent"}
ASK = {"what": "ask"}
WRITE, FOUND = {"what": "function"}, {"what": "found"}
# What a model gets beside its prompt, when it is not a field of the state. No field can have : in its name.
LAST, ALONE = ":last", ":nothing"
LAST_WORD = "last_message"  # in a prompt: {last_message}
WAY = " → "  # between a node and one of its ways out, as in `choose → refund`
SEVERAL = ":fields"  # an answer that fills several fields of the state
MORE = "+"  # a way that is not there yet


def unusual(what: str) -> FileProblem:
    return FileProblem(f"This graph is built in a way that can only be changed in the code: {what}", 422)


def assigns(node: ast.stmt) -> str | None:
    """The one name that a line gives a value."""
    targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) and node.value else []
    return targets[0].id if len(targets) == 1 and isinstance(targets[0], ast.Name) else None


def unfilled(node: ast.expr | None) -> ast.expr | None:
    """`PROMPT` of `PROMPT.replace("{draft}", state["draft"])`."""
    while called(node) == "replace" and isinstance(node.func, ast.Attribute) and len(node.args) == 2 and re.fullmatch(r"\{\w+\}", text_in(node.args[0]) or ""):
        node = node.func.value
    return node


class Editor:
    def __init__(self, agent, project: Project) -> None:
        self.agent, self.project = agent, project
        module, _, self.start = agent.entry.partition(":")
        self.first = project.module(module)
        if self.first is None:
            raise unusual(f"{module} is not a file of this agent")
        self.read()

    def find(self) -> tuple[Source, ast.FunctionDef | ast.AsyncFunctionDef | None, ast.stmt]:
        """Where the graph is made: the file, the function when it is made in one, and the line. The entry may be that graph compiled, or what a function
        gives back, also from another file."""
        path, name = self.first, self.start
        for _ in range(8):
            source = self.project.source(path)
            body = source.tree.body
            function = next((n for n in body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name), None)
            if function:
                made = [n for n in function.body if assigns(n) and called(n.value) == "StateGraph"]
                given = [n.value for n in function.body if isinstance(n, ast.Return) and n.value]
                if len(made) == 1 and given and {n.id for one in given for n in ast.walk(one) if isinstance(n, ast.Name)} & {assigns(made[0])}:
                    return source, function, made[0]
                given = given[0] if len(given) == 1 and not made else None
                if isinstance(given, ast.Name):
                    given = next((n.value for n in function.body if assigns(n) == given.id), None)
            else:
                found = [n for n in body if assigns(n) == name]
                given = found[0].value if len(found) == 1 else None
                if given is not None and called(given) == "StateGraph":
                    return source, None, found[0]
            while isinstance(given, ast.Call) and isinstance(given.func, ast.Attribute) and given.func.attr in ("compile", "with_config"):
                given = given.func.value
            if isinstance(given, ast.Call):
                given = given.func
            if isinstance(given, ast.Name):
                name = given.id
            elif function or found:
                break
            if any(assigns(n) == name or isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name for n in body):
                continue
            brought = next(((n, a.name) for n in body if isinstance(n, ast.ImportFrom) for a in n.names if (a.asname or a.name) == name), None)
            if brought is None:
                break
            node, name = brought
            above = path.split("/")[:-1]
            above = above[:len(above) - node.level + 1] if node.level else []
            path = self.project.module(".".join([*above, *([node.module] if node.module else [])]))
            if path is None:
                break
        raise unusual(f"{self.first} has no line such as {self.start} = StateGraph(State)")

    def read(self) -> None:
        source, inside, self.made = self.find()
        self.source = source
        source.inside, self.builder = inside, assigns(self.made)
        builder, self.body = self.builder, inside.body if inside else source.tree.body
        self.nodes: dict[str, ast.Expr] = {}
        self.does: dict[str, ast.expr | None] = {}  # what a node runs
        self.edges: dict[tuple[str, str], ast.Expr] = {}  # those that are always taken
        self.decisions: dict[str, list[ast.Expr]] = {}
        self.targets: dict[str, set[str] | None] = {}  # of decisions; None when the code does not list them
        self.joined: set[str] = set()  # nodes in an edge that waits for several
        self.waits: list[tuple[str, str]] = []  # the same, by pair
        calls = {}
        for statement in self.body:
            call = statement.value if isinstance(statement, ast.Expr) else None
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and getattr(call.func.value, "id", "") == builder:
                calls[call.func] = (statement, call)
        # A function that makes a graph of its own under the same name does not touch this one.
        others = [n for n in ast.walk(source.tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n is not inside
                  and any(assigns(one) == builder for one in ast.walk(n) if isinstance(one, (ast.Assign, ast.AnnAssign)))] if inside is None else []
        apart = {id(one) for n in others for one in ast.walk(n)}
        for node in ast.walk(inside or source.tree):
            if isinstance(node, ast.Attribute) and node.attr in BUILDS and node not in calls and id(node) not in apart:
                first = node.value  # of lines in one, as in StateGraph(State).add_node(…).add_edge(…)
                while isinstance(first, ast.Call) and isinstance(first.func, ast.Attribute):
                    first = first.func.value
                if getattr(first, "id", "") == builder or isinstance(first, ast.Call) and called(first) != "StateGraph":
                    raise unusual(f"line {node.lineno} of {source.path}")
        for function, (statement, call) in calls.items():
            if function.attr in BUILDS:
                self.take(function.attr, statement, call)
        self.routers = routers_in(self)
        for name, router in self.routers.items():
            self.targets[name] = router.targets()

    def take(self, what: str, statement: ast.Expr, call: ast.Call) -> None:
        line = f"line {statement.lineno} of {self.source.path}"
        given = {k.arg: k.value for k in call.keywords}
        arg = lambda i, *names: call.args[i] if len(call.args) > i else next((given[n] for n in names if n in given), None)
        if what == "add_node":
            first, second = arg(0, "node"), arg(1, "action")
            name = text_in(first) or (first.id if isinstance(first, ast.Name) and second is None else None)
            if name is None:
                raise unusual(line)
            self.nodes[name], self.does[name] = statement, second if second is not None else first
            if isinstance(ends := given.get("destinations"), (ast.Dict, ast.Tuple, ast.List)):  # it says itself where it can go
                self.decisions.setdefault(name, [])
                self.targets[name] = {self.name(e, line) for e in (ends.keys if isinstance(ends, ast.Dict) else ends.elts)}
        elif what in ("add_edge", "set_entry_point", "set_finish_point"):
            if what == "add_edge":
                start, end = arg(0, "start_key"), arg(1, "end_key")
                if isinstance(start, (ast.List, ast.Tuple)):
                    self.waits += [(self.name(e, line), self.name(end, line)) for e in start.elts]
                    self.joined |= {n for pair in self.waits for n in pair}
                    return
                pair = self.name(start, line), self.name(end, line)
            else:
                pair = (START, self.name(arg(0, "key"), line)) if what == "set_entry_point" else (self.name(arg(0, "key"), line), END)
            self.edges[pair] = statement
        elif what in ("add_conditional_edges", "set_conditional_entry_point"):
            entry = what != "add_conditional_edges"
            start = START if entry else self.name(arg(0, "source"), line)
            ends = arg(1 if entry else 2, "path_map")
            if ends is None and getattr(arg(0 if entry else 1, "path"), "id", "") == "tools_condition":
                ends = ast.parse('["tools", END]', mode="eval").body
            listed = ends.values if isinstance(ends, ast.Dict) else ends.elts if isinstance(ends, (ast.List, ast.Tuple)) else None
            self.decisions.setdefault(start, []).append(statement)
            known = self.targets.get(start, set())
            self.targets[start] = None if listed is None or known is None else known | {self.name(e, line) for e in listed}
        else:
            raise unusual(line)

    def name(self, node: ast.expr | None, line: str) -> str:
        if isinstance(node, ast.Name) and node.id in ("START", "END"):
            return START if node.id == "START" else END
        if (name := text_in(node)) is None:
            raise unusual(line)
        return name

    # ---------- what can be done ----------

    def after(self, name: str) -> list[str]:
        return [b for a, b in self.edges if a == name]

    def offers(self) -> Offers:
        found = Offers(file=self.source.path)
        everyone = [START, *(n for n in self.nodes if n not in self.routers)]
        places = [(n, NAMES.get(n, n)) for n in everyone]
        found.board = [Action("add", "Add node", self.add_fields([*places, *self.way_places()], True)),
                       Action("router", "Add router", self.router_fields(places), "It decides which node comes next.")]
        if holders := [(n, n) for n in self.nodes if called(self.does[n]) == "ToolNode" and self.tool_list(self.does[n]) is not None]:
            found.board.append(Action("tool", "New tool", tool_fields(self.project, holders, "For")))
        if first := [(n, n) for n in self.nodes if (START, n) not in self.edges]:
            found.nodes[START] = [Action("connect", "Connect to", [Field("to", "Then goes to", "choice", choices=first)])]
        for name in self.nodes:
            mine = found.nodes[name] = []
            others = [(n, NAMES.get(n, n)) for n in [*self.nodes, END] if n != name and (name, n) not in self.edges]
            if name in self.routers:
                mine.append(Action("ways", "Change router", self.way_fields(name)))
            elif fields := self.own_fields(name):
                mine.append(Action("change", "Change", fields))
            if name not in self.routers and (there := self.written(name)):
                mine.append(Action("code", "Change code", [Field("code", f"In {there[0].path}", "code", text_of(*there), words="code")]))
            if there := self.map_of(name):
                goes = [(n, NAMES.get(n, n)) for n in [*self.nodes, END] if n != name]
                mine.append(Action("map", "Change ways", [Field(f"to_{i}", f"{said} goes to", "choice", to, choices=goes) for i, (said, to, _) in enumerate(there)]))
            if name not in self.routers and (fields := self.limit_fields(name)):
                mine.append(Action("limits", "Retries and time", fields))
            if lines := self.line_fields(name):
                mine.append(Action("lines", "Connections", lines))
            if others and name not in self.routers:
                mine.append(Action("connect", "Connect to", [Field("to", "Then goes to", "choice", choices=others)]))
            if name not in self.routers:
                mine.append(Action("rename", "Rename", [Field("name", "Name", value=name)]))
                if (there := self.written(name)) and "Command" not in names_of(there[1], False):  # one that says itself where to go would lead there too
                    mine.append(Action("copy", "Duplicate", [Field("name", "Name", value=self.free(name)), Field("after", "Comes after", "choice", name, choices=[*places, *self.way_places()])]))
            mine.append(Action("remove", "Remove node", self.instead_fields(name)))
        inside = [Action("between", "Add node here", self.add_fields([])), Action("router_between", "Add router here", self.router_fields([]))]
        for a, b in self.edges:
            found.lines[f"{a} → {b}"] = [*inside, Action("disconnect", "Remove line")]
        for name in self.nodes:
            if part := self.tool_part(name):
                found.lines[f"{name} → {part[2]}"] = inside
            for _, to, _ in self.map_of(name):
                found.lines.setdefault(f"{name} → {to}", inside)
        for name, router in self.routers.items():
            for to in router.targets():
                found.lines[f"{name} → {to}"] = inside
        found.joins = everyone
        if self.state():
            state = State(self)
            found.state = state.for_page()
            found.nodes |= state.offers()
        return found

    def instead_fields(self, name: str) -> list[Field]:
        """Where the ways of a router go that lead to a node which is removed."""
        led = [r for n, r in self.routers.items() if n != name and name in r.targets()]
        if not led:
            return []
        choices = [(n, NAMES.get(n, n)) for n in [*self.nodes, END] if n != name and n not in {r.name for r in led}]
        after = self.after(name)
        return [Field("instead", "What led here now goes to", "choice", after[0] if after and after[0] in dict(choices) else END, choices=choices)]

    # ---------- where a node comes from ----------

    def way_places(self, but: str = "") -> list[tuple[str, str]]:
        """Each way out of a router or of the author's own condition, as a place that a node can come after."""
        found = [(name, way, to) for name, router in self.routers.items() for way, to in router.goes().items()]
        found += [(name, said, to) for name in self.nodes for said, to, _ in self.map_of(name)]
        return [(f"{name}{WAY}{way}", f"{name}: {way}") for name, way, _ in found if name != but]

    def way_to(self, name: str, way: str) -> str:
        """Where a way out goes now."""
        if name in self.routers:
            return self.routers[name].goes()[way]
        return next(to for said, to, _ in self.map_of(name) if said == way)

    def aim_way(self, name: str, way: str, new: str) -> None:
        """Only this way out goes to `new`. The caller writes a router when all its ways are set."""
        if name in self.routers:
            self.routers[name].ways[way]["to"] = new
        else:
            self.source.replace(next(place for said, _, place in self.map_of(name) if said == way), self.words(new))

    def line_fields(self, name: str) -> list[Field]:
        """All that leads to a node and all that follows it, to be chosen again."""
        served = {part[1] for n in self.nodes if (part := self.tool_part(n))}
        if name in self.joined or name in served:  # a line that waits for several, and the tools of a model, belong together
            return []
        plain = [n for n in [START, *self.nodes] if n not in {name, *self.routers, *served, *self.joined} and (n not in self.decisions or self.tool_part(n) or (n, name) in self.edges)]
        ways = self.way_places(name)
        fields = [Field("from", "Comes from", "tools", self.led_from(name), required=False, choices=[*((n, NAMES.get(n, n)) for n in plain), *ways])]
        if name not in self.routers and name not in self.decisions:
            goes = [(n, NAMES.get(n, n)) for n in [*self.nodes, END] if n != name]
            fields.append(Field("to", "Then goes to", "tools", self.after(name), required=False, choices=goes))
        return fields

    def led_from(self, name: str) -> list[str]:
        plain = [n for n in [START, *self.nodes] if (n, name) in self.edges or (part := self.tool_part(n)) and part[2] == name]
        return plain + [place for place, _ in self.way_places(name) if self.way_to(*place.split(WAY, 1)) == name]

    def do_lines(self, at: str, values: dict) -> str:
        """What leads to a node, and what follows it, are exactly those that were chosen. What no longer leads to it goes on to what came after it."""
        before, now = self.led_from(at), values["from"]
        if before and not now:
            raise FileProblem(f"Choose at least one that leads to {at}, or remove the node")
        if "to" in values and not values["to"]:
            raise FileProblem(f"Choose at least one that follows {at}, or End")
        then = [self.routers[at].otherwise] if at in self.routers else self.after(at)
        then = [n for n in then if n != END] or [END]
        edges, written = set(self.edges), set()
        for place in before:
            if place in now:
                continue
            name, _, way = place.partition(WAY)
            on = next((n for n in then if n != name), END)
            if way:
                self.aim_way(name, way, on)
                written.add(name)
            elif part := self.tool_part(name):
                self.source.replace_lines(part[0], self.tool_line(name, part[1], on))
            else:
                edges.discard((name, at))
                if name not in self.decisions and not any(a == name for a, _ in edges) and not any(one == name for one in now):
                    edges |= {(name, n) for n in then if n != name}
        beside = []
        for place in now:
            if place in before:
                continue
            name, _, way = place.partition(WAY)
            if way:
                self.aim_way(name, way, at)
                written.add(name)
            elif part := self.tool_part(name):
                self.source.replace_lines(part[0], self.tool_line(name, part[1], at))
            else:
                edges.discard((name, END))  # it no longer ends there
                if any(a == name for a, _ in edges):
                    beside.append(name)
                edges.add((name, at))
        if "to" in values:
            edges = {(a, b) for a, b in edges if a != at} | {(at, b) for b in values["to"]}
        for name in written & set(self.routers):
            self.write_router(self.routers[name])
        self.set_edges(edges)
        return f"{at} runs beside the others that follow {', '.join(NAMES.get(n, n) for n in beside)}" if beside else ""

    def set_edges(self, edges: set[tuple[str, str]]) -> None:
        """The lines that are always taken, as they should be. A new one stands where one that goes stood, when both start at the same node."""
        gone, new = [p for p in self.edges if p not in edges], sorted(edges - set(self.edges))
        follows = lambda name: [b for a, b in edges if a == name]  # noqa: E731
        for a, b in new:
            seen, open_ = set(), [b]
            while open_:
                if (one := open_.pop()) == a:
                    raise FileProblem(f"This would go round for ever. For a way back from {a}, add a router after it", 422)
                if one not in seen:
                    seen.add(one)
                    open_ += follows(one)
        rest = list(new)
        for pair in gone:
            mine = [p for p in rest if p[0] == pair[0]]
            rest = [p for p in rest if p not in mine]
            if mine:
                self.source.replace_lines(self.edges[pair], "".join(self.edge(*p) for p in mine))
            else:
                self.source.drop(self.edges[pair])
        if rest:
            self.add_edges(rest)
        self.want(edges=new, gone=gone)

    def new_way(self, name: str, node: str, values: dict) -> str:
        """One more way out of a router, to a new node. Gives its name."""
        router, way = self.routers[name], (values.get("way") or node).strip()
        if not re.fullmatch(r"\w[\w -]{0,39}", way):
            raise FileProblem("The name of a way out has letters, digits, spaces, - and _")
        if way.casefold() in {one.casefold() for one in router.ways}:
            raise FileProblem(f"There is more than one way out called {way}")
        key = {"test": "contains", "about": "when", "": None}[router.ask]
        last = router.ways.pop(OTHERWISE)
        router.ways |= {way: {"to": router.goes().get(way, last["to"]), **({key: values["says"]} if key else {})}, OTHERWISE: last}
        return way

    def router_fields(self, places: list[tuple[str, str]]) -> list[Field]:
        state = self.state()
        reads = [*((n, n) for n in state["texts"]), *([("messages", "The last message")] if state["messages"] else [])] if state else []
        hows = [("rule", "A rule"), ("model", "A model")] if reads else []
        person = {"how": "person"}
        goes = [(n, NAMES.get(n, n)) for n in [*self.nodes, END]]
        fields = [Field("name", "Name", value=self.free("choose")), Field("how", "Decided by", "choice", (hows or [("code", "")])[0][0], choices=[*hows, ("person", "A person"), ("code", "Your code")])]
        for how, _ in hows:
            fields.append(Field("reads", "Looks at", "choice", reads[-1][0], choices=reads, when={"how": how}))
        if hows and self.llm() is None:
            fields += model_fields({"how": "model"})
        fields += [Field("question", "Question", "text", when=person),
                   Field("shows", "Shows with it", "choice", reads[-1][0] if reads else NOTHING, choices=[*reads, (NOTHING, "Nothing")], when=person)]
        fields += self.ways("ways", goes, [], {"rule": "test", "model": "about", "code": "", "person": ""})
        fields.append(Field("code", "Function", "code", chooser("choose_way", "code", state, ""), "It returns the name of a way out", when={"how": "code"}, words="code"))
        fields += self.end_fields(goes, END, RULES["rounds"])
        if places:
            ends = [a for a, b in self.edges if b == END and a in dict(places)]
            fields.append(Field("after", "Comes after", "choice", ends[-1] if ends else places[-1][0], choices=places))
        return fields

    @staticmethod
    def ways(name: str, goes: list, value: list, asks: dict[str, str]) -> list[Field]:
        notes = {"test": "The first one that fits is taken", "about": "Say in words when each one is right", "": "The names your function returns"}
        return [Field(name, "Ways out", "ways", value, "The person presses one of these names. Any other answer goes to Otherwise" if how == "person" else notes[ask], choices=goes,
                      when={"how": how} if how else None, ask=ask) for how, ask in asks.items()]

    @staticmethod
    def end_fields(goes: list, otherwise: str, rounds: int) -> list[Field]:
        return [Field("otherwise", "Otherwise", "choice", otherwise, "When nothing fits, or after too many rounds", choices=goes),
                Field("rounds", "Most rounds", value=str(rounds), note="How often in a row it may go back to an earlier node")]

    def way_fields(self, name: str) -> list[Field]:
        router = self.routers[name]
        goes = [(n, NAMES.get(n, n)) for n in [*self.nodes, END] if n != name]
        fields = self.ways("ways", goes, router.for_page(), {"": router.ask})
        if router.ask == "":
            fields.append(Field("code", "Function", "code", text_of(self.source, router.choose), "It returns the name of a way out", words="code"))
        return fields + self.end_fields(goes, router.otherwise, router.rounds)

    def add_fields(self, places: list[tuple[str, str]], board: bool = False) -> list[Field]:
        state = self.state()
        there = found_functions(self.project, self.source, self.taken())
        kinds = [("function", "A function you write"), *([("found", "A function you have")] if there else [])]
        if state and (state["messages"] or state["texts"]):
            kinds.append(("model", "A model with a prompt"))
            kinds.append(("ask", "A question to a person"))
            if mates := self.mates():
                kinds.append(("agent", "Another agent"))
        models = [(n, n) for n in self.nodes if self.can_have_tools(n)] if state and state["messages"] else []
        if models and places:
            kinds.append(("tools", "Tools for a model"))
        fields = [Field("name", "Name", note="Such as check_facts"), Field("what", "What it is", "choice", "function", choices=kinds)]
        typed = self.typed()
        fields += [Field("code", "Function", "code", f"def my_step({typed}):\n    # Read what you need from state, and return the fields that change.\n    return {{}}\n",
                         "It gets the name of the node", when=WRITE, words="code"), file_field(self.project, self.source.path, WRITE)]
        if there:
            fields.append(Field("function", "Function", "choice", there[0][0], choices=there, when=FOUND))
        if ("model", "A model with a prompt") in kinds:
            fields.append(Field("prompt", "Prompt", "text", when=MODEL, words="prompt"))
            texts = [(n, n) for n in state["texts"]]
            fields += self.model_ends(state, "messages" if state["messages"] else texts[0][0], "messages" if state["messages"] else texts[-1][0], MODEL)
            if self.llm() is None:
                fields += model_fields(MODEL)
            fields.append(Field("question", "Question", "text", when=ASK))
            if not state["messages"]:
                fields.append(Field("writes", "Writes", "choice", texts[-1][0], "The field the answer goes in", choices=texts, when=ASK))
        if ("agent", "Another agent") in kinds:
            fields.append(Field("agent", "Agent", "choice", mates[0][0], "It sees only what this node sends, and has its own model, tools and limits", choices=mates, when=AGENT))
            if not state["messages"]:
                texts = [(n, n) for n in state["texts"]]
                fields += [Field("reads", "Sends", "choice", texts[0][0], "The field of the state it gets", choices=texts, when=AGENT),
                           Field("writes", "Writes", "choice", texts[-1][0], "The field its reply goes in", choices=texts, when=AGENT)]
        if models and places:
            servers = servers_field(self.agent.servers, when=TOOL_NODE)
            fields += [tools_field(required=not servers, when=TOOL_NODE), *servers, Field("after", "Used by", "choice", models[-1][0], choices=models, when=TOOL_NODE)]
        if places:
            ends = [a for a, b in self.edges if b == END and a in dict(places)]
            before = ends[-1] if ends else [n for n, _ in places if WAY not in n][-1]
            more = [(f"{name}{WAY}{MORE}", f"{name}: a new way") for name in self.routers] if board else []
            where = [Field("after", "Comes after", "choice", before, choices=[*places, *more], when={"what": what}) for what, _ in kinds if what != "tools"]
            for place, _ in more:
                ask, when = self.routers[place.split(WAY)[0]].ask, {"after": place}
                where.append(Field("way", "Name of the way", note="Empty: the name of the node" if ask else "Your function has to return it. Empty: the name of the node", required=False, when=when))
                if ask:
                    where.append(Field("says", "Taken when the text contains" if ask == "test" else "When to take it, for the model", when=when))
            fields[2:2] = where  # what the node can use depends on it
        return fields

    def model_ends(self, state: dict, reads: str, writes: str, when: dict | None = None, fills: Sequence[str] = ()) -> list[Field]:
        """What a model gets beside its prompt, and where its answer goes."""
        texts = [(n, n) for n in state["texts"]]
        talk = state["messages"]
        gets = [*([("messages", "The whole conversation"), (LAST, "Only the last message")] if talk else []), *texts, (ALONE, "Only the prompt")]
        goes = [*([("messages", "The conversation")] if talk else []), *texts, (SEVERAL, "Several fields")]
        fields = [Field("reads", "Gets", "choice", reads, choices=gets, when=when), Field("writes", "Answer goes in", "choice", writes, choices=goes, when=when)]
        when, there = {**(when or {}), "writes": SEVERAL}, [(n, n) for n in self.answerable(state)]
        if there:
            fields.append(Field("fills", "Fields", "tools", list(fills), required=False, choices=there, when=when))
        return [*fields, Field("more", "New fields", note="Text. Such as title, summary", required=False, when=when)]

    def answerable(self, state: dict) -> list[str]:
        """The fields that a model can fill in."""
        counters = {r.counter for r in self.routers.values()}
        return [n for n, (line, _) in state["fields"].items() if n != "messages" and n not in counters and kind_of(line.annotation) in ANSWERS]

    def fills(self, name: str, state: dict, values: dict) -> list[str]:
        """The fields an answer goes in. New ones are added to the state."""
        new = list(dict.fromkeys(re.split(r"[\s,]+", values["more"].strip()))) if values["more"].strip() else []
        if name in new:
            raise FileProblem(f"There is a node called {name}. A field needs another name")
        if bad := next((n for n in [*values.get("fills", []), *new] if n.startswith("_")), None):
            raise FileProblem(f"A model cannot fill in {bad}, as it starts with _")
        if new:
            State(self).add_all(new, "text")
        found = [*values.get("fills", []), *new]
        if not found:
            raise FileProblem("Choose at least one field that the answer goes in")
        return found

    def answer_class(self, name: str, state: dict, fills: list[str]) -> str:
        self.source.need("pydantic", "BaseModel")
        lines = "".join(f"    {one}: {ANSWERS[kind_of(state['fields'][one][0].annotation)] if one in state['fields'] else 'str'}\n" for one in fills)
        return f"class {name}(BaseModel):\n{lines}"

    def mates(self) -> list[tuple[str, str]]:
        """Other agents a node can ask: those that take a text, and would not wait for this one."""
        from dock.agents import list_agents, load_agent  # they know the kinds, which know this editor
        from dock.team import reaches

        folder, me = self.agent.directory.parent, self.agent.id
        return [(one.id, one.name) for one in list_agents(folder) if one.id != me and not one.problem and not one.takes and not reaches(one.id, me, lambda key: load_agent(folder, key))]

    def taken(self) -> set[str]:
        """Functions that already do something in this graph."""
        return {n.id for calls in [*self.does.values(), *(d for ds in self.decisions.values() for d in ds)] if calls is not None
                for n in ast.walk(calls) if isinstance(n, ast.Name)} | {r.choose.name for r in self.routers.values()}

    def written(self, name: str):
        """Where the function of a node is written."""
        does = self.does[name]
        return function_in(self.project, self.source, does.id) if isinstance(does, ast.Name) else None

    def own_fields(self, name: str) -> list[Field]:
        """The prompt or the tools of a node, when the file has them as a plain text or list."""
        does = self.does[name]
        if called(does) == "ToolNode":
            listed = self.tool_list(does)
            if listed is None:
                return []
            servers = servers_field(self.agent.servers, [name for e in listed.elts if (name := from_server(e))])
            return [tools_field([t for t in TOOLS if t in names_in(listed)], not servers and not set(names_in(listed)) - set(TOOLS)), *servers]
        prompt = self.prompt(name)
        if prompt is None:
            return []
        ends = self.model_of(name)
        return [Field("prompt", "Prompt", "text", prompt.value.strip(), words="prompt"),
                *(self.model_ends(self.state(), *ends[:2], fills=ends[3][1] if ends[3] else ()) if ends else [])]

    def limit_fields(self, name: str) -> list[Field]:
        """How often a node is tried and how long it may take, when the code says it plainly or not at all."""
        call, does = self.nodes[name].value, self.does[name]
        policy, seconds, there = option(call, "retry_policy"), option(call, "timeout"), self.written(name)
        most = option(policy, "max_attempts") if isinstance(policy, ast.Call) and called(policy) == "RetryPolicy" and not policy.args else None
        number = lambda node: isinstance(node, ast.Constant) and type(node.value) in (int, float)
        if policy is not None and not isinstance(policy, ast.Call) or most is not None and not number(most) or isinstance(policy, ast.Call) and (called(policy) != "RetryPolicy" or policy.args):
            return []
        fields = [Field("tries", "Tries, at most", value=str(most.value if most else 3 if policy else 1), note="The whole node runs again, but not after an ordinary mistake in the code, such as a ValueError")]
        # LangGraph can only stop a function that is async.
        if (seconds is None or number(seconds)) and (called(does) == "ToolNode" or there and isinstance(there[1], ast.AsyncFunctionDef)):
            fields.append(Field("seconds", "Seconds, at most", value=str(seconds.value) if seconds else "", note="For one try. Then the run fails", required=False))
        return fields

    def map_of(self, name: str) -> list[tuple[str, str, ast.expr]]:
        """What the author's own condition can answer, where each answer goes, and where that is written."""
        lines = self.decisions.get(name, [])
        if name in self.routers or len(lines) != 1 or not isinstance(lines[0], ast.Expr) or called(lines[0].value) != "add_conditional_edges" or self.tool_part(name):
            return []
        call = lines[0].value
        ends = call.args[2] if len(call.args) > 2 else option(call, "path_map")
        if not isinstance(ends, ast.Dict) or not all(isinstance(k, ast.Constant) for k in ends.keys):
            return []
        return [(str(k.value), self.name(v, ""), v) for k, v in zip(ends.keys, ends.values)]

    # ---------- what the code says ----------

    def assigned(self, name: str) -> ast.Assign | None:
        found = [n for n in self.source.tree.body if isinstance(n, ast.Assign) and [getattr(t, "id", "") for t in n.targets] == [name]]
        return found[0] if len(found) == 1 else None

    def tool_list(self, node: ast.Call) -> ast.expr | None:
        """The list of names behind ToolNode(TOOLS)."""
        given = node.args[0] if node.args else option(node, "tools")
        there = self.assigned(given.id) if isinstance(given, ast.Name) else None
        return there.value if there and names_in(there.value) is not None else None

    def prompt(self, name: str) -> ast.Constant | None:
        """The text of the one system message in a node's function, there or in a constant of the file."""
        there = self.prompt_at(name)
        return there[0] if there else None

    def prompt_at(self, name: str) -> tuple[ast.Constant, ast.expr] | None:
        """That text, and what the message is given: the text or its name, with fields of the state filled in."""
        function = self.function(name)
        calls = lambda kind: [c.args[0] if c.args else option(c, "content") for c in ast.walk(function) if called(c) == kind] if function else []  # noqa: E731
        found = calls("SystemMessage")
        if not found:  # a model that gets only its prompt gets it as a message of a person, as some refuse to begin without one
            found = [one for one in calls("HumanMessage") if isinstance(unfilled(one), ast.Name)]
        if len(found) != 1:
            return None
        bare = unfilled(found[0])
        there = self.assigned(bare.id) if isinstance(bare, ast.Name) else None
        text = there.value if there else bare
        return (text, found[0]) if text_in(text) is not None else None

    def fill(self, text: str, given: str = "state") -> str:
        """The code that puts fields of the state where a prompt names them, as in {draft}. Other braces stay as they are."""
        state, code = self.state(), ""
        for word in dict.fromkeys(re.findall(r"\{(\w+)\}", text)) if state else ():
            attribute = state["style"] == "attribute"
            if word in state["fields"] and word != "messages":
                annotation = state["fields"][word][0].annotation
                value = self.reading(state, word, given)
                if kind_of(annotation) != "text":
                    value = f"{given}.{word}" if attribute else f"{given}.get({literal(word)}, {literal('')})" if may_miss(annotation) else f"{given}[{literal(word)}]"
                    value = f"str({value})"
            elif word == LAST_WORD and state["messages"]:
                value = f"{given}.messages[-1].text" if attribute else f'{given}["messages"][-1].text'
            else:
                continue
            code += f".replace({literal('{' + word + '}')}, {value})"
        return code

    def model_code(self, name: str, state: dict, prompt: str, text: str, typed: str, llm: str, reads: str, writes: str,
                   answer: tuple[str, list[str]] | None = None) -> str:
        """The function of a model with a prompt. `answer` is the class with the fields it fills in, when there are several."""
        said, talk = prompt + self.fill(text), "state.messages" if state["style"] == "attribute" else 'state["messages"]'
        if reads == ALONE:
            ask = f"[HumanMessage({said})]"
        elif reads == "messages":
            ask = f"[SystemMessage({said}), *{talk}]"
        else:
            ask = f"[SystemMessage({said}), HumanMessage({f'{talk}[-1].text' if reads == LAST else self.reading(state, reads)})]"
        if answer:
            given = ", ".join(f"{literal(one)}: answer.{one}" for one in answer[1])
            body = f"    answer = await llm.with_structured_output({answer[0]}).ainvoke({ask})\n    return {{{given}}}\n"
        elif writes == "messages":
            body = f'    return {{"messages": [await llm.ainvoke({ask})]}}\n'
        else:
            body = f'    answer = await llm.ainvoke({ask})\n    return {{"{writes}": answer.text}}\n'
        return f"async def {name}({typed}, config: RunnableConfig):\n    llm = {llm}\n{body}"

    def model_of(self, name: str) -> tuple[str, str, str, tuple[str, list[str]] | None] | None:
        """What a model gets, where its answer goes, the code of the model, and the class of an answer with several fields, when its function is still as it was made here."""
        function, there, state = self.function(name), self.prompt_at(name), self.state()
        if not function or not there or not state or not function.args.args:
            return None
        llm = next((n.value for n in function.body if assigns(n) == "llm"), None)
        bare = unfilled(there[1])
        if llm is None or not isinstance(bare, ast.Name):
            return None
        typed, code = self.source.of(function.args.args[0]), self.source.of(llm)
        for reads in [*(["messages", LAST] if state["messages"] else []), *state["texts"], ALONE]:
            for writes in [*(["messages"] if state["messages"] else []), *state["texts"]]:
                if same(function, self.model_code(function.name, state, bare.id, there[0].value, typed, code, reads, writes)):
                    return reads, writes, code, None
            made = self.answer_of(function)
            answer = (made.name, [n.target.id for n in made.body]) if made else None
            if answer and set(answer[1]) <= set(self.answerable(state)) and same(function, self.model_code(function.name, state, bare.id, there[0].value, typed, code, reads, SEVERAL, answer)):
                return reads, SEVERAL, code, answer
        return None

    def answer_of(self, function) -> ast.ClassDef | None:
        """The class that says which fields a model fills in."""
        names = {c.args[0].id for c in ast.walk(function) if called(c) == "with_structured_output" and c.args and isinstance(c.args[0], ast.Name)} if function else set()
        return next((n for n in self.source.tree.body if isinstance(n, ast.ClassDef) and {n.name} == names and [getattr(b, "id", "") for b in n.bases] == ["BaseModel"]
                     and all(isinstance(line, ast.AnnAssign) and isinstance(line.target, ast.Name) for line in n.body)), None)

    def tool_part(self, name: str) -> tuple[ast.Expr, str, str] | None:
        """For a model that uses tools_condition and nothing else: that line, the node with its tools, and where it goes without them."""
        lines = self.decisions.get(name, [])
        if len(lines) != 1 or self.after(name) or self.targets.get(name) is None:
            return None
        call = lines[0].value
        if len(call.args) < 2 or getattr(call.args[1], "id", "") != "tools_condition":
            return None
        ends = call.args[2] if len(call.args) > 2 else option(call, "path_map")
        if ends is None:
            return lines[0], "tools", END
        if not isinstance(ends, ast.Dict):
            return None
        where = {self.name(k, "") if k else "": self.name(v, "") for k, v in zip(ends.keys, ends.values)}
        return (lines[0], where["tools"], where[END]) if set(where) == {"tools", END} else None

    def tool_line(self, model: str, tools: str, goes: str) -> str:
        """The answers of tools_condition are "tools" and END."""
        ends = f'{{"tools": {literal(tools)}, {self.words(END)}: {self.words(goes)}}}'
        return f"{self.builder}.add_conditional_edges({literal(model)}, tools_condition{'' if (tools, goes) == ('tools', END) else ', ' + ends})\n"

    def state(self) -> dict | None:
        """The fields of the state that are text, whether it has messages, and how one of them is read."""
        call = self.made.value
        schema = call.args[0] if call.args else option(call, "state_schema")
        if not isinstance(schema, ast.Name):
            return None
        source, name = self.source, schema.id
        texts, fields, messages, style, found_last = [], {}, False, "item", None
        last_source = source
        for _ in range(5):  # a class can come from another file, or build on another class
            found = next((n for n in source.tree.body if isinstance(n, ast.ClassDef) and n.name == name), None)
            if found is None:
                brought = next(((n, a.name) for n in source.tree.body if isinstance(n, ast.ImportFrom) and n.module
                                for a in n.names if (a.asname or a.name) == name), None)
                if brought is None:
                    return None
                node, name = brought
                if node.module.startswith("langgraph") and name == "MessagesState":
                    return {"texts": texts, "fields": fields, "messages": True, "style": "item", "source": last_source, "class": found_last}
                path = self.project.module(node.module) if not node.level else None
                if path is None:
                    return None
                try:
                    source = self.project.source(path)
                except FileProblem:
                    return None
                continue
            found_last, last_source = found, source
            for line in found.body:
                if isinstance(line, ast.AnnAssign) and isinstance(line.target, ast.Name):
                    fields.setdefault(line.target.id, (line, source))
                    if line.target.id == "messages":
                        messages = True
                    elif ast.unparse(line.annotation) in ("str", "str | None", "Optional[str]", "NotRequired[str]"):
                        texts.append(line.target.id)
            bases = [b for b in found.bases if isinstance(b, ast.Name)]
            if any(b.id == "BaseModel" for b in bases) or any("dataclass" in ast.unparse(d) for d in found.decorator_list):
                style = "attribute"
            elif not any(b.id == "TypedDict" for b in bases):
                if len(bases) != 1:
                    return None
                name = bases[0].id
                continue
            return {"texts": texts, "fields": fields, "messages": messages, "style": style, "source": source, "class": found}
        return None

    def shared(self) -> set[str]:
        """The names in the state. LangGraph refuses a node with one of them."""
        state = self.state()
        return {*state["fields"], *(["messages"] if state["messages"] else [])} if state else set()

    def typed(self) -> str:
        """The state as the argument of a function."""
        call = self.made.value
        schema = call.args[0] if call.args else option(call, "state_schema")
        return f"state: {schema.id}" if isinstance(schema, ast.Name) else "state"

    def llm(self) -> str | None:
        """The model another node of this file uses, as source that also works elsewhere in it."""
        chat = {a.asname or a.name for n in self.source.tree.body if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("langchain")
                for a in n.names if a.name.startswith("Chat") and not a.name.endswith("Template")}
        bound = self.source.bound() | {"None", "True", "False", "str", "int", "float"}
        for call in ast.walk(self.source.tree):
            if not isinstance(call, ast.Call) or getattr(call.func, "id", "") not in chat:
                continue
            others = [k for k in call.keywords if k.arg not in ("model", "model_name")]
            if call.args or any(k.arg is None for k in others) or any(
                n.id not in bound for k in others for n in ast.walk(k.value) if isinstance(n, ast.Name)
            ):
                continue
            named = option(call, "model") or option(call, "model_name")
            standard = re.search(r"""\.get\(["']model["'], ?([\w.]+|"[^"]*"|'[^']*')\)""", self.source.text)
            if text_in(named) is not None or isinstance(named, ast.Name) and named.id in self.source.bound():
                name = self.source.of(named)
            elif standard:
                name = standard[1]
            elif self.agent.model:
                name = literal(self.agent.model)
            else:
                continue
            rest = "".join(f", {self.source.of(k)}" for k in others)
            return f'{call.func.id}(model=config["configurable"].get("model", {name}){rest})'
        return None

    def function(self, name: str):
        """The function behind a node, when it is in the same file."""
        does = self.does.get(name)
        return next((n for n in self.source.tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and isinstance(does, ast.Name) and n.name == does.id), None)

    def chat_call(self, name: str) -> ast.Call | None:
        function = self.function(name)
        found = [c for c in ast.walk(function) if isinstance(c, ast.Call) and called(c).startswith("Chat") and not called(c).endswith("Template")
                 and isinstance(c.func, ast.Name)] if function else []
        return found[0] if len(found) == 1 else None

    def can_have_tools(self, name: str) -> bool:
        function = self.function(name)
        return (self.chat_call(name) is not None and "bind_tools" not in self.source.of(function)
                and name not in self.decisions and len(self.after(name)) <= 1 and name not in self.joined)

    # ---------- doing it ----------

    def apply(self, action: str, at: str, values: dict) -> str:
        values = filled(self.offers().of(action, at), values)
        self.want()
        said = getattr(self, f"do_{action}")(at, values)
        self.again()
        for _ in range(4):  # a new line can turn a way out into a way back, which has to count its rounds
            if not self.count_rounds():
                break
            self.again()
        if not self.after(START) and START not in self.decisions:
            raise FileProblem("Nothing would come after Start. Connect Start to another node first", 422)
        return said

    def again(self) -> None:
        """Reads the new text, which must say exactly what was asked for."""
        self.project.write(self.source.path, self.source.done())
        nodes, edges, ways = self.want_nodes, self.want_edges, self.want_ways
        self.read()
        if (set(self.nodes), set(self.edges), {n: r.goes() for n, r in self.routers.items()}) != (nodes, edges, ways):
            raise unusual("the change did not come out right")

    def want(self, nodes: set[str] = frozenset(), edges=frozenset(), without: str | None = None, gone=frozenset()) -> None:
        self.want_nodes = (set(self.nodes) | set(nodes)) - {without}
        self.want_edges = (set(self.edges) | set(edges)) - set(gone)
        self.want_ways = {n: r.goes() for n, r in self.routers.items() if n != without}

    def words(self, name: str) -> str:
        """A node's name as source."""
        if name in NAMES:
            constant = "START" if name == START else "END"
            self.source.need("langgraph.graph", constant)
            return constant
        return literal(name)

    def edge(self, a: str, b: str) -> str:
        return f"{self.builder}.add_edge({self.words(a)}, {self.words(b)})\n"

    def last(self, statements) -> ast.stmt:
        return max([self.made, *statements], key=lambda s: s.lineno)

    def add_edges(self, pairs: list[tuple[str, str]]) -> None:
        last = self.last([*self.nodes.values(), *self.edges.values(), *(d for ds in self.decisions.values() for d in ds)])
        self.source.add_after(last, "".join(self.edge(a, b) for a, b in pairs))

    # ---------- routers ----------

    def leads(self, a: str, b: str) -> bool:
        """Whether a run can come from a to b, on any line."""
        seen, open_ = set(), [a]
        while open_:
            if (one := open_.pop()) == b:
                return True
            if one not in seen:
                seen.add(one)
                open_ += [*self.after(one), *(self.targets.get(one) or ()), *(y for x, y in self.waits if x == one)]
        return False

    def count_rounds(self) -> bool:
        """Lets each router count its rounds when, and only when, it can go back. Says whether something changed."""
        self.want()
        for name, router in self.routers.items():
            back = {to for to in router.targets() if self.leads(to, name)}
            if router.otherwise in back:
                raise FileProblem(f"{name} could go round for ever: Otherwise must lead on to the end, not back", 422)
            if back != router.back():
                state = self.state()
                if back and state is None:
                    raise FileProblem(f"{name} cannot count its rounds, as the state of this graph is not a class in the agent's files", 422)
                router.set_back(back)
                if back:
                    self.count_in(state, router.counter)
                self.write_router(router)
                return True
        return False

    def count_in(self, state: dict, field: str) -> None:
        """Adds a number to the state of the graph."""
        source, made = state["source"], state["class"]
        here = source if source.path != self.source.path else self.source
        if made is not None and any(isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == field for n in made.body):
            return
        attribute = state["style"] == "attribute"
        if not attribute:
            (here if made is not None else self.source).need("typing", "NotRequired")
        self.put_field(state, here, f"{field}: int = 0" if attribute else f"{field}: NotRequired[int]")
        if made is not None and here is not self.source:
            self.project.write(here.path, here.done())

    def put_field(self, state: dict, here: Source, line: str) -> None:
        """Adds a line to the class of the state, which is in the file `here`."""
        made = state["class"]
        if made is None:  # LangGraph's own state for chats: one with a field more is made from it
            schema = self.made.value.args[0] if self.made.value.args else option(self.made.value, "state_schema")
            name = self.constant("State")
            self.source.put_before(self.made, f"class {name}({schema.id}):\n    {line}\n")
            self.source.replace(schema, name)
            return
        lines = [n for n in made.body if isinstance(n, ast.AnnAssign)] or made.body
        here.add_after(lines[-1], " " * lines[-1].col_offset + line + "\n")

    def do_add_field(self, at: str, values: dict) -> str:
        return State(self).add(values)

    def do_change_field(self, at: str, values: dict) -> str:
        return State(self).change(at.removeprefix(LIST), values)

    def do_remove_field(self, at: str, values: dict) -> str:
        return State(self).remove(at.removeprefix(LIST))

    def write_router(self, router: Router) -> None:
        """Its table and its node, as the router is now."""
        state = self.state()
        style = state["style"] if state else "item"
        self.source.replace_lines(router.table, router.table_code(self.words))
        self.source.replace(router.most.value, str(router.rounds))
        if router.config:
            self.source.need("langchain_core.runnables", "RunnableConfig")
        # Its own first argument, as the class of the state may be made below it by now.
        self.source.replace_lines(router.function, router.node_code(style, self.source.of(router.function.args.args[0])))
        self.source.replace_lines(self.nodes[router.name], router.line_code(self.builder, self.words))
        self.want_ways[router.name] = router.goes()

    def make_router(self, values: dict) -> Router:
        name, source, how = self.new_name(values["name"]), self.source, values["how"]
        router = Router(name, how)
        for one in router.names():
            if one in source.bound():
                raise FileProblem(f"{source.path} already uses the name {one}. Choose another name for the router")
        router.fill(values)
        state = self.state()
        source.need("langgraph.types", "Command")
        if how == "code":
            piece = Piece(values["code"], router.chooser)
            piece.settle(source, source)
            code = piece.code()
            router.awaits, router.config = piece.is_async, "config" in piece.arguments
            if router.config:
                source.need("langchain_core.runnables", "RunnableConfig")
        else:
            llm = ""
            if how == "model":
                source.need("langchain_core.messages", "HumanMessage", "SystemMessage")
                source.need("langchain_core.runnables", "RunnableConfig")
                llm, router.awaits, router.config = self.llm() or self.new_llm(values), True, True
            if how == "person":
                source.need("langgraph.types", "interrupt")
            code = chooser(router.chooser, how, state, values["shows"] if how == "person" else values["reads"], self.typed(), llm, router.ways_name, values.get("question", ""))
        style = state["style"] if state else "item"
        source.put_before(self.made, f"{router.table_code(self.words)}\n\n{code}\n\n{router.node_code(style, self.typed())}")
        source.add_after(self.last(self.nodes.values()), router.line_code(self.builder, self.words))
        return router

    def do_router(self, at: str, values: dict) -> str:
        a = values["after"]
        after, part = self.after(a), self.tool_part(a)
        if len(after) > 1 or a in self.decisions and not part:
            raise FileProblem(f"Several nodes can follow {NAMES.get(a, a)}. Add the router on one of its lines", 422)
        router = self.make_router(values)
        if part or after:
            return self.lead(a, part[2] if part else after[0], router)
        self.add_edges([(a, router.name)])
        self.want({router.name}, [(a, router.name)])
        self.want_ways[router.name] = router.goes()
        return ""

    def do_router_between(self, at: str, values: dict) -> str:
        a, _, b = at.partition(" → ")
        return self.lead(a, b, self.make_router(values))

    def lead(self, a: str, b: str, router: Router) -> str:
        """The line from a to b now goes to the router."""
        name = router.name
        if part := self.tool_part(a):
            self.source.replace_lines(part[0], self.tool_line(a, part[1], name))
            self.want({name})
        elif a in self.routers:
            self.want({name})
            self.aim(a, b, name)
        elif (a, b) not in self.edges:
            self.want({name})
            self.aim_map(a, b, name)
        else:
            self.source.replace_lines(self.edges[a, b], self.edge(a, name))
            self.want({name}, [(a, name)], gone=[(a, b)])
        self.want_ways[name] = router.goes()
        return "" if b in router.targets() else f"No way out goes to {NAMES.get(b, b)}, which came next until now"

    def aim(self, name: str, old: str, new: str) -> None:
        """Every way of a router that went to `old` goes to `new`."""
        router = self.routers[name]
        router.aim(old, new)
        self.write_router(router)

    def aim_map(self, name: str, old: str, new: str) -> None:
        for _, to, place in self.map_of(name):
            if to == old:
                self.source.replace(place, self.words(new))

    def do_map(self, at: str, values: dict) -> str:
        there = self.map_of(at)
        goes = {values[f"to_{i}"] for i in range(len(there))}
        for i, (_, to, place) in enumerate(there):
            if values[f"to_{i}"] != to:
                self.source.replace(place, self.words(values[f"to_{i}"]))
        others = {to for a, to in self.edges if a != at} | {to for n, ends in self.targets.items() if n != at for to in ends or ()}
        lost = sorted({to for _, to, _ in there} - goes - others - {END, *self.after(at)})
        return f"Nothing leads to {', '.join(lost)} then" if lost else ""

    def do_limits(self, at: str, values: dict) -> str:
        tries, seconds = values["tries"], values.get("seconds", "")
        if not re.fullmatch(r"[1-9][0-9]?", tries):
            raise FileProblem("Tries is a number from 1 to 99")
        if seconds and not (re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,3})?", seconds) and float(seconds)):
            raise FileProblem("Seconds is a number above 0")
        policy = option(self.nodes[at].value, "retry_policy")
        if policy is not None and tries != "1":
            self.source.set_option(policy, "max_attempts", tries)
        else:
            if tries != "1":
                self.source.need("langgraph.types", "RetryPolicy")
            self.limit(at, "retry_policy", f"RetryPolicy(max_attempts={tries})" if tries != "1" else "")
        if "seconds" in values:
            self.again()  # two changes at the same place cannot be made at once
            self.limit(at, "timeout", seconds)
        return ""

    def limit(self, at: str, name: str, value: str) -> None:
        call = self.nodes[at].value
        self.source.set_option(call, name, value) if value else self.source.drop_option(call, name)

    def do_ways(self, at: str, values: dict) -> str:
        router = self.routers[at]
        router.fill(values)
        if "code" in values and values["code"].strip() != text_of(self.source, router.choose).strip():
            piece = Piece(values["code"], router.chooser)
            piece.settle(self.source, self.source, but=router.chooser)
            router.awaits, router.config = piece.is_async, "config" in piece.arguments
            self.source.replace_lines(router.choose, piece.code())
        self.write_router(router)
        return ""

    # ---------- nodes ----------

    def do_code(self, at: str, values: dict) -> str:
        source, function = self.written(at)
        change_function(self.project, self.source, source, function, values["code"])
        others = [n for n in self.nodes if n != at and self.written(n) and self.written(n)[1].name == function.name]
        return f"{', '.join(others)} runs the same function" if others else ""

    def do_tool(self, at: str, values: dict) -> str:
        listed = self.tool_list(self.does[values["owner"]])
        place = next(s for s in self.source.tree.body if s.lineno <= listed.lineno <= s.end_lineno)
        name = new_tool(self.project, self.source, values, TOOL, place)
        self.source.set_list(listed, [*names_in(listed), name])
        return ""

    def do_add(self, at: str, values: dict) -> str:
        if values["what"] == "tools":
            return self.give_tools(self.new_name(values["name"]), values)
        name = self.new_name(values["name"], values)
        self.make_node(name, values)
        return self.put_after(name, values["after"], values)

    def put_after(self, name: str, before: str, values: dict | None = None) -> str:
        """The lines of a new node that comes after another one, or on one way out of a router."""
        if WAY in before:
            start, way = before.split(WAY, 1)
            if way == MORE:
                way = self.new_way(start, name, values or {})
            to = self.way_to(start, way)
            self.aim_way(start, way, name)
            if start in self.routers:
                self.write_router(self.routers[start])
            self.add_edges([(name, to)])
            self.want({name}, [(name, to)])
            return ""
        after = self.after(before)
        if part := self.tool_part(before):
            return self.put_between(name, before, part[2])
        if len(after) == 1:
            return self.put_between(name, before, after[0])
        pairs = [(before, name), (name, END)]
        self.add_edges(pairs)
        self.want({name}, pairs)
        others = len(after) > 1 or before in self.decisions
        return f"{name} runs beside the others that follow {NAMES.get(before, before)}" if others else ""

    def do_copy(self, at: str, values: dict) -> str:
        """The same node once more, with a function and a prompt of its own, so that changing one leaves the other as it is."""
        there, function = self.written(at)
        name, text = self.new_name(values["name"]), text_of(there, function)
        prompt = self.prompt(at)
        made = next((s for s in self.source.tree.body if isinstance(s, ast.Assign) and s.value is prompt), None) if prompt is not None else None
        if made is not None:
            own, piece = self.constant(f"{name.upper()}_PROMPT"), Source("The code", text)
            for used in piece.used(made.targets[0].id):
                piece.replace(used, own)
            text = f"{own} = {self.source.of(prompt)}\n\n\n{piece.done()}"
        put_function(self.project, self.source, Piece(text, name), there.path, self.made if there is self.source else None)
        self.source.add_after(self.last(self.nodes.values()), f"{self.builder}.add_node({literal(name)}, {name})\n")
        return self.put_after(name, values["after"])

    def do_rename(self, at: str, values: dict) -> str:
        """Another name in the graph. What a condition of the author answers stays as it is, and is led to the new name."""
        new, source, does = values["name"], self.source, self.does[at]
        if new == at:
            raise FileProblem("Write another name")
        self.new_name(new, {"function": f":{does.id}"} if isinstance(does, ast.Name) else None)
        done: set[int] = set()  # constants that are taken care of

        def put(node: ast.expr | None) -> None:
            for one in node.elts if isinstance(node, (ast.List, ast.Tuple)) else [node]:
                if text_in(one) == at:
                    source.replace(one, literal(new))
                    done.add(id(one))

        for start, ends in self.targets.items():
            own = self.written(start) if start in self.nodes else None
            if start not in self.routers and ends and at in ends and option(self.nodes[start].value if start in self.nodes else self.made.value, "destinations") is not None:
                raise FileProblem(f"{start} says itself that {at} comes next{f', in {own[0].path}' if own else ''}. Change that in the code first", 422)
        for start in self.nodes:
            there = self.written(start) if start not in self.routers else None
            if there and any(called(c) in ("Command", "Send") and any(text_in(n) == at for n in ast.walk(c)) for c in ast.walk(there[1])):
                raise FileProblem(f"{start} says itself that {at} comes next, in {there[0].path}. Change that in the code first", 422)
        for statement in self.body:
            call = statement.value if isinstance(statement, ast.Expr) else None
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute) or getattr(call.func.value, "id", "") != self.builder:
                continue
            what, given = call.func.attr, [*call.args, *(k.value for k in call.keywords)]
            if what == "add_node" and statement is self.nodes[at]:
                first = call.args[0] if call.args else option(call, "node")
                if isinstance(first, ast.Name) and first is does:
                    start, _ = source.span(first)
                    source.changes.append((start, start, f"{literal(new)}, " if call.args else f"{literal(new)}, action="))
                else:
                    put(first)
            elif what in ("add_edge", "set_entry_point", "set_finish_point"):
                for one in given:
                    put(one)
            elif what in ("add_conditional_edges", "set_conditional_entry_point"):
                self.rename_ways(statement, at, new, put, done)
        moved = {(new if a == at else a, new if b == at else b): (a, b) for a, b in self.edges if at in (a, b)}
        self.want({new}, moved, without=at, gone=moved.values())
        for name, router in self.routers.items():
            if at in router.targets():
                self.aim(name, at, new)
                self.want_ways[name] = router.goes()
        skip = {n for r in self.routers.values() for s in (r.table, r.function, r.choose, self.nodes[r.name]) if s is not None for n in range(s.lineno, s.end_lineno + 1)}
        other = next((n for n in ast.walk(source.tree) if text_in(n) == at and id(n) not in done and n.lineno not in skip), None)
        notes = [f"Line {other.lineno} of {source.path} still names {at}"] if other else []
        if any(at in one.uses + one.avoids for one in self.tests()):
            notes.append(f"A test names {at}. Change that under Tests too")
        return ". ".join(notes)

    def rename_ways(self, statement: ast.Expr, old: str, new: str, put, done: set[int]) -> None:
        """The line of a condition that starts at a node, or can lead to it."""
        source, call = self.source, statement.value
        entry = call.func.attr == "set_conditional_entry_point"
        arg = lambda i, name: call.args[i] if len(call.args) > i else option(call, name)
        path, ends = arg(0 if entry else 1, "path"), arg(1 if entry else 2, "path_map")
        if not entry:
            put(arg(0, "source"))
        if isinstance(ends, ast.Dict):
            for key, to in zip(ends.keys, ends.values):
                put(to)
                done.add(id(key))
            return
        if isinstance(ends, (ast.List, ast.Tuple)):
            answers = ends.elts
        elif ends is None and getattr(path, "id", "") == "tools_condition":
            if old == "tools":
                source.set_option(call, "path_map", f'{{"tools": {literal(new)}, {self.words(END)}: {self.words(END)}}}')
            return
        else:
            there = function_in(self.project, source, path.id) if isinstance(path, ast.Name) else None
            back = there[1].returns if there else None
            listed = back.slice if isinstance(back, ast.Subscript) and getattr(back.value, "id", getattr(back.value, "attr", "")) == "Literal" else None
            answers = listed.elts if isinstance(listed, ast.Tuple) else [listed] if listed is not None else []
            if ends is not None or not answers or any(text_in(one) is None for one in answers):
                raise FileProblem(f"Line {statement.lineno} of {source.path} does not list where it can go, which may be {old}. Change the name in the code", 422)
            if there[0] is source:
                done.update(id(n) for n in ast.walk(there[1]))
        done.update(map(id, answers))
        if any(text_in(one) == old for one in answers):
            text = "{" + ", ".join(f"{literal(one.value) if ends is None else source.of(one)}: {literal(new) if text_in(one) == old else self.words(one.value) if ends is None else source.of(one)}" for one in answers) + "}"
            source.replace(ends, text) if ends is not None else source.set_option(call, "path_map", text)

    def tests(self) -> list:
        from dock import cases  # which knows the agents, which know this editor

        try:
            return cases.read(self.project.root)[0]
        except FileProblem:
            return []

    def do_between(self, at: str, values: dict) -> str:
        a, _, b = at.partition(" → ")
        name = self.new_name(values["name"], values)
        self.make_node(name, values)
        return self.put_between(name, a, b)

    def put_between(self, name: str, a: str, b: str) -> str:
        if part := self.tool_part(a):
            self.source.replace_lines(part[0], self.tool_line(a, part[1], name) + self.edge(name, b))
            self.want({name}, [(name, b)])
            return ""
        if a in self.routers:
            self.add_edges([(name, b)])
            self.want({name}, [(name, b)])
            self.aim(a, b, name)
            return ""
        if (a, b) not in self.edges:
            self.add_edges([(name, b)])
            self.want({name}, [(name, b)])
            self.aim_map(a, b, name)
            return ""
        self.source.replace_lines(self.edges[a, b], self.edge(a, name) + self.edge(name, b))
        self.want({name}, [(a, name), (name, b)], gone=[(a, b)])
        return ""

    def new_name(self, name: str, values: dict | None = None) -> str:
        good_name(name)
        if name in self.nodes:
            raise FileProblem(f"There is already a node {name}")
        if name in self.shared():
            raise FileProblem(f"The state has a field called {name}. A node needs another name")
        own = values and values.get("function", "").rpartition(":")[2] == name  # the function it runs may have its name
        if name in self.source.bound() and not own:
            raise FileProblem(f"{self.source.path} already uses the name {name}. Choose another one")
        return name

    def free(self, name: str) -> str:
        """A name for a node that nothing has yet."""
        number, one = 2, name
        while one in self.nodes or one in self.source.bound() or one in self.shared():
            one, number = f"{name}_{number}", number + 1
        return one

    def constant(self, name: str) -> str:
        while name in self.source.bound():
            name += "_"
        return name

    def make_node(self, name: str, values: dict) -> None:
        source, state, typed, runs = self.source, self.state(), self.typed(), name
        if values["what"] == "function":
            put_function(self.project, source, Piece(values["code"], name), values["file"], self.made)
            code = ""
        elif values["what"] == "found":
            path, _, runs = values["function"].rpartition(":")
            code = ""
            if path != source.path:
                source.need(path.removesuffix(".py").replace("/", "."), runs)
        elif values["what"] == "ask":
            source.need("langgraph.types", "interrupt")
            wait, question = "    # The run waits here until the person answers.\n", literal(values["question"])
            if state["messages"]:
                source.need("langchain_core.messages", "HumanMessage")
                body = f'    question = {question}\n{wait}    answer = interrupt(question)\n    return {{"messages": [HumanMessage(f"{{question}}\\nMy answer: {{answer}}")]}}\n'
            else:
                body = f'{wait}    return {{"{values["writes"]}": interrupt({question})}}\n'
            code = f"def {name}({typed}):\n{body}"
        elif values["what"] == "agent":
            self.project.mate(values["agent"])
            source.need("dock_tools", "ask_agent")
            asked = lambda text: f"await ask_agent({literal(values['agent'])}, {text})"
            if state["messages"]:
                source.need("langchain_core.messages", "AIMessage")
                last = 'state.messages[-1].text' if state["style"] == "attribute" else 'state["messages"][-1].text'
                body = f'    return {{"messages": [AIMessage({asked(last)})]}}\n'
            else:
                body = f'    return {{"{values["writes"]}": {asked(self.reading(state, values["reads"]))}}}\n'
            code = f"async def {name}({typed}):\n{body}"
        else:
            prompt, reads = self.constant(f"{name.upper()}_PROMPT"), values["reads"]
            self.need_messages(reads)
            answer, extra = None, ""
            if values["writes"] == SEVERAL:
                answer = self.constant("".join(part[:1].upper() + part[1:] for part in name.split("_")) + "Answer"), self.fills(name, state, values)
                extra = self.answer_class(answer[0], state, answer[1]) + "\n\n"
            made = self.model_code(name, state, prompt, values["prompt"], typed, self.llm() or self.new_llm(values), reads, values["writes"], answer)
            code = f"{prompt} = {literal(values['prompt'])}\n\n\n{extra}{made}"
        if code:
            source.put_before(self.made, code)
        source.add_after(self.last(self.nodes.values()), f"{self.builder}.add_node({literal(name)}, {runs})\n")

    def need_messages(self, reads: str) -> None:
        self.source.need("langchain_core.runnables", "RunnableConfig")
        self.source.need("langchain_core.messages", *([] if reads == ALONE else ["SystemMessage"]), *([] if reads == "messages" else ["HumanMessage"]))

    @staticmethod
    def reading(state: dict, field: str, given: str = "state") -> str:
        """A field of the state that is text, as source."""
        attribute = state["style"] == "attribute"
        if may_miss(state["fields"][field][0].annotation):  # nobody may have filled it in yet
            return f'{f"{given}.{field}" if attribute else f"{given}.get({literal(field)})"} or ""'
        return f"{given}.{field}" if attribute else f'{given}["{field}"]'

    def new_llm(self, values: dict) -> str:
        model = Model(values)
        about = model.about
        self.source.need(about["module"], about["class"])
        if model.key:
            self.source.need_module("os")
            self.project.variable(model.key)
        self.project.package(about["package"])
        return f'{about["class"]}(model=config["configurable"].get("model", {literal(model.name)}), {model.arguments()}, stream_usage=True)'

    def give_tools(self, name: str, values: dict) -> str:
        source, model, tools, servers = self.source, values["after"], values["tools"], values.get("servers") or []
        if not tools and not servers:
            raise FileProblem("Choose at least one of the tools")
        listed = self.constant(name.upper())
        self.project.tools(source, tools, TOOL)
        source.need("langgraph.prebuilt", "ToolNode", "tools_condition")
        call = self.chat_call(model)
        source.changes.append((source.span(call)[1],) * 2 + (f".bind_tools({listed})",))
        source.add_before(self.function(model), f"{listed} = [{', '.join([*tools, *self.of_servers(servers)])}]\n\n\n")
        source.add_after(self.last(self.nodes.values()), f"{self.builder}.add_node({literal(name)}, ToolNode({listed}))\n")
        after = self.after(model)
        goes = after[0] if after else END
        lines = self.tool_line(model, name, goes) + self.edge(name, model)
        if after:
            source.replace_lines(self.edges[model, goes], lines)
        else:
            source.add_after(self.last([*self.nodes.values(), *self.edges.values()]), lines)
        self.want({name}, [(name, model)], gone=[(model, goes)])
        return f"{model} can use the tools, and goes on when it needs none"

    def of_servers(self, names: list[str]) -> list[str]:
        if names:
            self.source.need("dock_tools", "mcp_tools")
        return [f'*mcp_tools("{name}")' for name in names]

    def do_connect(self, at: str, values: dict) -> str:
        to = values["to"]
        if self.reaches(to, at):
            raise FileProblem(f"This would go round for ever. For a way back from {at}, add a router after it", 422)
        pair = (at, to)
        if to != END and (at, END) in self.edges:  # it no longer ends there
            self.source.replace_lines(self.edges[at, END], self.edge(*pair))
            self.want(edges=[pair], gone=[(at, END)])
        else:
            self.add_edges([pair])
            self.want(edges=[pair])
        return ""

    def reaches(self, a: str, b: str) -> bool:
        """Whether the lines that are always taken lead from a to b."""
        seen, open_ = set(), [a]
        while open_:
            if (one := open_.pop()) == b:
                return True
            if one not in seen:
                seen.add(one)
                open_ += self.after(one)
        return False

    def do_disconnect(self, at: str, values: dict) -> str:
        a, _, b = at.partition(" → ")
        self.source.drop(self.edges[a, b])
        self.want(gone=[(a, b)])
        if b == END or any(to == b for (one, to) in self.edges if one != a) or any(t is None or b in t for t in self.targets.values()):
            return ""
        return f"Nothing leads to {b} then"

    def do_remove(self, at: str, values: dict) -> str:
        source = self.source
        if len(self.nodes) == 1:
            raise FileProblem("A graph needs at least one node", 422)
        if at in self.routers:
            return self.take_router(at)
        if self.does[at] is not None and called(self.does[at]) == "ToolNode":
            for model in self.nodes:
                if (part := self.tool_part(model)) and part[1] == at and self.after(at) == [model]:
                    return self.take_tools(at, model, *part)
        parts = {m: part for m in self.nodes if (part := self.tool_part(m)) and part[2] == at and m != at}
        for start, ends in self.targets.items():
            if ends and at in ends and start not in parts and start not in self.routers:
                raise FileProblem(f"{NAMES.get(start, start)} decides whether to go to {at}. Change that decision in the code first", 422)
        if at in self.joined:
            raise FileProblem(f"{at} is part of a line that waits for several nodes. Change it in the code first", 422)
        before, after = [a for a, b in self.edges if b == at], self.after(at)
        if parts and (len(after) > 1 or at in self.decisions):
            raise FileProblem(f"{at} is followed by several nodes. Change that in the code first", 422)
        for model, part in parts.items():
            source.replace_lines(part[0], self.tool_line(model, part[1], after[0] if after else END))
        if part := self.tool_part(at):
            raise FileProblem(f"Remove {part[1]} first, the tools of {at}", 422)
        if at in self.decisions and before:
            raise FileProblem(f"{at} decides what comes next. Change that in the code first", 422)
        # What came before it goes on to what came after it.
        healed = [(a, b) for a in before for b in after if a != b and (a, b) not in self.edges]
        if any(b != END for _, b in healed):
            healed = [(a, b) for a, b in healed if b != END]
        gone = [pair for pair in self.edges if at in pair]
        for pair in gone:
            if pair[1] == at and pair[0] in {a for a, _ in healed}:
                source.replace_lines(self.edges[pair], "".join(self.edge(a, b) for a, b in healed if a == pair[0]))
            else:
                source.drop(self.edges[pair])
        for decision in self.decisions.get(at, []):
            source.drop(decision)
        source.drop(self.nodes[at])
        self.want(without=at, edges=healed, gone=gone)
        for name, router in self.routers.items():
            if name != at and at in router.targets():
                self.aim(name, at, values["instead"])
        said = self.clean_up(at)
        free = next((start for start, ends in self.targets.items() if ends is None and start != at), None)
        return said or (f"{NAMES.get(free, free)} decides in the code where to go. Check that it does not choose {at}" if free else "")

    def take_router(self, at: str) -> str:
        """Removes a router. What led to it goes where it went when nothing fitted."""
        source, router = self.source, self.routers[at]
        to, before = router.otherwise, [a for a, b in self.edges if b == at]
        for a in before:
            if (a, to) in self.edges:
                source.drop(self.edges[a, at])
            else:
                source.replace_lines(self.edges[a, at], self.edge(a, to))
        self.want(without=at, edges=[(a, to) for a in before], gone=[(a, at) for a in before])
        for model in self.nodes:
            if (part := self.tool_part(model)) and part[2] == at:
                source.replace_lines(part[0], self.tool_line(model, part[1], to))
        for name, other in self.routers.items():
            if name != at and at in other.targets():
                self.aim(name, at, to)
        for one in (self.nodes[at], router.function, router.choose, router.most):
            source.drop(one)
        start, end = source.whole_lines(router.table)
        while start and source.text.rfind("\n", 0, start - 1) + 1 < start and source.text[source.text.rfind("\n", 0, start - 1) + 1:start].startswith("#"):
            start = source.text.rfind("\n", 0, start - 1) + 1  # what is said about the table goes too
        source.changes.append((start, end, ""))
        state = self.state()
        if state and state["class"] is not None:
            made, there = state["class"], self.source if state["source"].path == source.path else state["source"]
            field = next((n for n in made.body if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == router.counter), None)
            if field is not None and len(made.body) > 1:
                there.drop(field)
                if there is not source:
                    self.project.write(there.path, there.done())
        lost = sorted(t for t in router.targets() - {to, END} if not any(b == t for a, b in self.edges if a != at) and not any(
            ends is None or t in ends for n, ends in self.targets.items() if n != at))
        return f"Nothing leads to {', '.join(lost)} then" if lost else ""

    def take_tools(self, name: str, model: str, decision: ast.Expr, _, goes: str) -> str:
        """Removes a node with tools from the model that uses it."""
        source = self.source
        function = self.function(model)
        binds = [c for c in ast.walk(function) if called(c) == "bind_tools"] if function else []
        if len(binds) != 1:
            raise FileProblem(f"{model} is given its tools in a way that can only be changed in the code", 422)
        source.changes.append((source.span(binds[0].func.value)[1], source.span(binds[0])[1], ""))
        source.replace_lines(decision, self.edge(model, goes))
        source.drop(self.edges[name, model])
        source.drop(self.nodes[name])
        listed = {n.id for n in (*ast.walk(binds[0].args[0] if binds[0].args else binds[0]), *ast.walk(self.does[name])) if isinstance(n, ast.Name)}
        for one in listed:
            there = self.assigned(one)
            if there and len(source.used(one)) == 3:  # made, bound and run
                source.drop(there)
        self.want(without=name, edges=[(model, goes)], gone=[(name, model)])
        return ""

    def do_change(self, at: str, values: dict) -> str:
        source, does = self.source, self.does[at]
        self.want()
        if "prompt" in values:
            constant, used = self.prompt_at(at)
            text, bare, function, now = values["prompt"], unfilled(used), self.function(at), self.model_of(at)
            if now and "reads" in values:
                self.need_messages(values["reads"])
                source.replace(constant, literal(text))
                state, there, answer, extra = self.state(), self.answer_of(function), None, ""
                if values["writes"] == SEVERAL:
                    name = there.name if there else self.constant("".join(part[:1].upper() + part[1:] for part in function.name.split("_")) + "Answer")
                    answer = name, self.fills(at, state, values)
                    if there:
                        source.replace_lines(there, self.answer_class(name, state, answer[1]))
                    else:
                        extra = self.answer_class(name, state, answer[1]) + "\n\n"
                elif there and len(source.used(there.name)) == 1:
                    source.drop(there)
                source.replace_lines(function, extra + self.model_code(function.name, state, bare.id, text, source.of(function.args.args[0]), now[2], values["reads"], values["writes"], answer))
                return ""
            given = next((a.arg for a in [*function.args.posonlyargs, *function.args.args]), "state")
            source.replace(used, (literal(text) if bare is constant else source.of(bare)) + self.fill(text, given))
            if bare is not constant:
                source.replace(constant, literal(text))
            return ""
        listed = self.tool_list(does)
        there, chosen = names_in(listed), values["tools"]
        self.project.tools(source, [t for t in chosen if t not in there], TOOL)
        kept = [t for t in there if t not in TOOLS or t in chosen] + [t for t in chosen if t not in there]
        if "servers" in values:
            before = {name: ast.unparse(e) for e in listed.elts if (name := from_server(e))}
            offered, wanted = {s.name for s in self.agent.servers}, values["servers"]
            kept = [t for t in kept if t not in [code for name, code in before.items() if name in offered and name not in wanted]]
            kept += self.of_servers([name for name in wanted if name not in before])
        if not kept:
            raise FileProblem("Choose at least one of the tools")
        source.set_list(listed, kept)
        return ""

    def clean_up(self, name: str) -> str:
        """Removes the node's own function and prompt when nothing else uses them; says when the name is still somewhere."""
        source, function = self.source, self.function(name)
        if function and len(source.used(function.name)) == 1:
            source.drop(function)
            inside = {id(n) for n in ast.walk(function)}
            if (answer := self.answer_of(function)) and len(source.used(answer.name)) == 1:
                source.drop(answer)
            for statement in source.tree.body:
                target = statement.targets[0] if isinstance(statement, ast.Assign) and len(statement.targets) == 1 else None
                used = source.used(target.id) if isinstance(target, ast.Name) else []
                if len(used) == 2 and used and any(id(n) in inside for n in used) and text_in(statement.value) is not None:
                    source.drop(statement)
        taken = {s.lineno for s in [self.nodes[name], *self.decisions.get(name, []), *(s for p, s in self.edges.items() if name in p)]}
        other = next((n for n in ast.walk(source.tree) if text_in(n) == name and n.lineno not in taken), None)
        return f"Line {other.lineno} of {source.path} still names {name}" if other else ""
