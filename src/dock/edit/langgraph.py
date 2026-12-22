"""Nodes and lines of a LangGraph graph: add, connect and remove them in the file that builds it."""

from __future__ import annotations

import ast
import keyword
import re

from dock.edit import Action, Field, Offers, Project, filled, model_fields, tools_field
from dock.edit.source import called, names_in, option, text_in
from dock.files import FileProblem
from dock.starters import TOOLS, Model, literal

START, END = "__start__", "__end__"
NAMES = {START: "Start", END: "End"}
BUILDS = {"add_node", "add_edge", "add_conditional_edges", "add_sequence", "set_entry_point", "set_finish_point", "set_conditional_entry_point"}
TOOL = "from langchain_core.tools import tool"
TOOL_NODE = {"what": "tools"}
MODEL = {"what": "model"}


def unusual(what: str) -> FileProblem:
    return FileProblem(f"This graph is built in a way that can only be changed in the code: {what}", 422)


class Editor:
    def __init__(self, agent, project: Project) -> None:
        self.agent, self.project = agent, project
        module, _, self.builder = agent.entry.partition(":")
        path = project.module(module)
        if path is None:
            raise unusual(f"{module} is not a file of this agent")
        self.source = project.source(path)
        self.read()

    def read(self) -> None:
        source, builder = self.source, self.builder
        self.nodes: dict[str, ast.Expr] = {}
        self.does: dict[str, ast.expr | None] = {}  # what a node runs
        self.edges: dict[tuple[str, str], ast.Expr] = {}  # those that are always taken
        self.decisions: dict[str, list[ast.Expr]] = {}
        self.targets: dict[str, set[str] | None] = {}  # of decisions; None when the code does not list them
        self.joined: set[str] = set()  # nodes in an edge that waits for several
        made = [n for n in source.tree.body if isinstance(n, (ast.Assign, ast.AnnAssign)) and called(n.value) == "StateGraph"
                and [getattr(t, "id", "") for t in (n.targets if isinstance(n, ast.Assign) else [n.target])] == [builder]]
        if len(made) != 1:
            raise unusual(f"{source.path} has no line such as {builder} = StateGraph(State)")
        self.made = made[0]
        calls = {}
        for statement in source.tree.body:
            call = statement.value if isinstance(statement, ast.Expr) else None
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and getattr(call.func.value, "id", "") == builder:
                calls[call.func] = (statement, call)
        for node in ast.walk(source.tree):
            if isinstance(node, ast.Attribute) and node.attr in BUILDS and node not in calls:
                if getattr(node.value, "id", "") == builder or isinstance(node.value, ast.Call):
                    raise unusual(f"line {node.lineno} of {source.path}")
        for function, (statement, call) in calls.items():
            if function.attr in BUILDS:
                self.take(function.attr, statement, call)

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
        elif what in ("add_edge", "set_entry_point", "set_finish_point"):
            if what == "add_edge":
                start, end = arg(0, "start_key"), arg(1, "end_key")
                if isinstance(start, (ast.List, ast.Tuple)):
                    self.joined |= {self.name(e, line) for e in start.elts} | {self.name(end, line)}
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
        everyone = [START, *self.nodes]
        found.board = [Action("add", "Add node", self.add_fields([(n, NAMES.get(n, n)) for n in everyone]))]
        if first := [(n, n) for n in self.nodes if (START, n) not in self.edges]:
            found.nodes[START] = [Action("connect", "Connect to", [Field("to", "Then goes to", "choice", choices=first)])]
        for name in self.nodes:
            others = [(n, NAMES.get(n, n)) for n in [*self.nodes, END] if n != name and (name, n) not in self.edges]
            found.nodes[name] = [Action("connect", "Connect to", [Field("to", "Then goes to", "choice", choices=others)])] if others else []
            if fields := self.own_fields(name):
                found.nodes[name].insert(0, Action("change", "Change", fields))
            found.nodes[name].append(Action("remove", "Remove node"))
        for a, b in self.edges:
            found.lines[f"{a} → {b}"] = [Action("between", "Add node here", self.add_fields([])), Action("disconnect", "Remove line")]
        for name in self.nodes:
            if part := self.tool_part(name):
                found.lines[f"{name} → {part[2]}"] = [Action("between", "Add node here", self.add_fields([]))]
        found.joins = [START, *self.nodes]
        return found

    def add_fields(self, places: list[tuple[str, str]]) -> list[Field]:
        state = self.state()
        kinds = [("function", "Function")]
        if state and (state["messages"] or state["texts"]):
            kinds.append(("model", "Model with a prompt"))
        models = [(n, n) for n in self.nodes if self.can_have_tools(n)] if state and state["messages"] else []
        if models and places:
            kinds.append(("tools", "Tools for a model"))
        fields = [Field("name", "Name", note="Such as check_facts"), Field("what", "What it is", "choice", "function", choices=kinds)]
        if len(kinds) > 1:
            fields.append(Field("prompt", "Prompt", "text", when=MODEL))
            if not state["messages"]:
                texts = [(n, n) for n in state["texts"]]
                fields += [Field("reads", "Reads", "choice", texts[0][0], "The field of the state it gets", choices=texts, when=MODEL),
                           Field("writes", "Writes", "choice", texts[-1][0], "The field its answer goes in", choices=texts, when=MODEL)]
            if self.llm() is None:
                fields += model_fields(MODEL)
        if models and places:
            fields += [tools_field(required=True, when=TOOL_NODE), Field("after", "Used by", "choice", models[-1][0], choices=models, when=TOOL_NODE)]
        if places:
            ends = [a for a, b in self.edges if b == END]
            before = ends[-1] if ends else places[-1][0]
            for what, _ in kinds:
                if what != "tools":
                    fields.append(Field("after", "Comes after", "choice", before, choices=places, when={"what": what}))
        return fields

    def own_fields(self, name: str) -> list[Field]:
        """The prompt or the tools of a node, when the file has them as a plain text or list."""
        does = self.does[name]
        if called(does) == "ToolNode":
            listed = self.tool_list(does)
            return [tools_field([t for t in TOOLS if t in names_in(listed)], len(set(names_in(listed)) - set(TOOLS)) == 0)] if listed is not None else []
        prompt = self.prompt(name)
        return [Field("prompt", "Prompt", "text", prompt.value.strip())] if prompt is not None else []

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
        function = self.function(name)
        found = [c.args[0] if c.args else option(c, "content") for c in ast.walk(function) if called(c) == "SystemMessage"] if function else []
        if len(found) != 1:
            return None
        there = self.assigned(found[0].id) if isinstance(found[0], ast.Name) else None
        text = there.value if there else found[0]
        return text if text_in(text) is not None else None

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
        texts, messages, style = [], False, "item"
        for _ in range(5):  # a class can come from another file, or build on another class
            found = next((n for n in source.tree.body if isinstance(n, ast.ClassDef) and n.name == name), None)
            if found is None:
                brought = next(((n, a.name) for n in source.tree.body if isinstance(n, ast.ImportFrom) and n.module
                                for a in n.names if (a.asname or a.name) == name), None)
                if brought is None:
                    return None
                node, name = brought
                if node.module.startswith("langgraph") and name == "MessagesState":
                    return {"texts": texts, "messages": True, "style": "item"}
                path = self.project.module(node.module) if not node.level else None
                if path is None:
                    return None
                try:
                    source = self.project.source(path)
                except FileProblem:
                    return None
                continue
            for line in found.body:
                if isinstance(line, ast.AnnAssign) and isinstance(line.target, ast.Name):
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
            return {"texts": texts, "messages": messages, "style": style}
        return None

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
        said = getattr(self, f"do_{action}")(at, values)
        self.project.write(self.source.path, self.source.done())
        # Read again: the new text must say exactly what was asked for.
        self.source = self.project.source(self.source.path)
        nodes, edges = self.want_nodes, self.want_edges
        self.read()
        if (set(self.nodes), set(self.edges)) != (nodes, edges):
            raise unusual("the change did not come out right")
        if not self.after(START) and START not in self.decisions:
            raise FileProblem("Nothing would come after Start. Connect Start to another node first", 422)
        return said

    def want(self, nodes: set[str] = frozenset(), edges=frozenset(), without: str | None = None, gone=frozenset()) -> None:
        self.want_nodes = (set(self.nodes) | set(nodes)) - {without}
        self.want_edges = (set(self.edges) | set(edges)) - set(gone)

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

    def do_add(self, at: str, values: dict) -> str:
        if values["what"] == "tools":
            return self.give_tools(self.new_name(values["name"]), values)
        after = self.after(values["after"])
        name = self.new_name(values["name"])
        self.make_node(name, values)
        if part := self.tool_part(values["after"]):
            return self.put_between(name, values["after"], part[2])
        if len(after) == 1:
            return self.put_between(name, values["after"], after[0])
        pairs = [(values["after"], name), (name, END)]
        self.add_edges(pairs)
        self.want({name}, pairs)
        others = len(after) > 1 or values["after"] in self.decisions
        return f"{name} runs beside the others that follow {NAMES.get(values['after'], values['after'])}" if others else ""

    def do_between(self, at: str, values: dict) -> str:
        a, _, b = at.partition(" → ")
        name = self.new_name(values["name"])
        self.make_node(name, values)
        return self.put_between(name, a, b)

    def put_between(self, name: str, a: str, b: str) -> str:
        if part := self.tool_part(a):
            self.source.replace_lines(part[0], self.tool_line(a, part[1], name) + self.edge(name, b))
            self.want({name}, [(name, b)])
            return ""
        self.source.replace_lines(self.edges[a, b], self.edge(a, name) + self.edge(name, b))
        self.want({name}, [(a, name), (name, b)], gone=[(a, b)])
        return ""

    def new_name(self, name: str) -> str:
        if not re.fullmatch(r"[A-Za-z_]\w{0,60}", name) or keyword.iskeyword(name) or keyword.issoftkeyword(name) or not name.isascii():
            raise FileProblem("The name has letters, digits and _, and starts with a letter")
        if name in self.nodes:
            raise FileProblem(f"There is already a node {name}")
        if name in self.source.bound():
            raise FileProblem(f"{self.source.path} already uses the name {name}. Choose another one")
        return name

    def constant(self, name: str) -> str:
        while name in self.source.bound():
            name += "_"
        return name

    def make_node(self, name: str, values: dict) -> None:
        source, state = self.source, self.state()
        call = self.made.value
        schema = call.args[0] if call.args else option(call, "state_schema")
        typed = f"state: {schema.id}" if isinstance(schema, ast.Name) else "state"
        if values["what"] == "function":
            code = f"def {name}({typed}):\n    # Read what you need from state, and return the fields that change.\n    return {{}}\n"
        else:
            prompt, field = self.constant(f"{name.upper()}_PROMPT"), (lambda f: f"state.{f}" if state["style"] == "attribute" else f'state["{f}"]')
            source.need("langchain_core.runnables", "RunnableConfig")
            source.need("langchain_core.messages", "SystemMessage")
            llm = self.llm() or self.new_llm(values)
            if state["messages"]:
                ask, answer = f"*{field('messages')}", '{"messages": [await llm.ainvoke([SystemMessage(%s), %s])]}'
                body = f"    return {answer % (prompt, ask)}\n"
            else:
                source.need("langchain_core.messages", "HumanMessage")
                body = (f"    answer = await llm.ainvoke([SystemMessage({prompt}), HumanMessage({field(values['reads'])})])\n"
                        f"    return {{\"{values['writes']}\": answer.text}}\n")
            code = f"{prompt} = {literal(values['prompt'])}\n\n\nasync def {name}({typed}, config: RunnableConfig):\n    llm = {llm}\n{body}"
        above = source.text[:source.whole_lines(self.made)[0]]
        source.add_before(self.made, "\n" * (3 - len(above) + len(above.rstrip("\n")) if above.strip() else 0) + code + "\n\n")
        last = self.last(self.nodes.values())
        source.add_after(last, f"{self.builder}.add_node({literal(name)}, {name})\n")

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
        source, model, tools = self.source, values["after"], values["tools"]
        listed = self.constant(name.upper())
        self.project.tools(source, tools, TOOL)
        source.need("langgraph.prebuilt", "ToolNode", "tools_condition")
        call = self.chat_call(model)
        source.changes.append((source.span(call)[1],) * 2 + (f".bind_tools({listed})",))
        source.add_before(self.function(model), f"{listed} = [{', '.join(tools)}]\n\n\n")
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

    def do_connect(self, at: str, values: dict) -> str:
        to = values["to"]
        if self.reaches(to, at):
            raise FileProblem(f"This would go round for ever. A way back from {at} needs a decision, which is written in the code", 422)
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
        if self.does[at] is not None and called(self.does[at]) == "ToolNode":
            for model in self.nodes:
                if (part := self.tool_part(model)) and part[1] == at and self.after(at) == [model]:
                    return self.take_tools(at, model, *part)
        parts = {m: part for m in self.nodes if (part := self.tool_part(m)) and part[2] == at and m != at}
        for start, ends in self.targets.items():
            if ends and at in ends and start not in parts:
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
        said = self.clean_up(at)
        free = next((start for start, ends in self.targets.items() if ends is None and start != at), None)
        return said or (f"{NAMES.get(free, free)} decides in the code where to go. Check that it does not choose {at}" if free else "")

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
            source.replace(self.prompt(at), literal(values["prompt"]))
            return ""
        listed = self.tool_list(does)
        there, chosen = names_in(listed), values["tools"]
        self.project.tools(source, [t for t in chosen if t not in there], TOOL)
        source.set_list(listed, [t for t in there if t not in TOOLS or t in chosen] + [t for t in chosen if t not in there])
        return ""

    def clean_up(self, name: str) -> str:
        """Removes the node's own function and prompt when nothing else uses them; says when the name is still somewhere."""
        source, function = self.source, self.function(name)
        if function and len(source.used(function.name)) == 1:
            source.drop(function)
            inside = {id(n) for n in ast.walk(function)}
            for statement in source.tree.body:
                target = statement.targets[0] if isinstance(statement, ast.Assign) and len(statement.targets) == 1 else None
                used = source.used(target.id) if isinstance(target, ast.Name) else []
                if len(used) == 2 and used and any(id(n) in inside for n in used) and text_in(statement.value) is not None:
                    source.drop(statement)
        taken = {s.lineno for s in [self.nodes[name], *self.decisions.get(name, []), *(s for p, s in self.edges.items() if name in p)]}
        other = next((n for n in ast.walk(source.tree) if text_in(n) == name and n.lineno not in taken), None)
        return f"Line {other.lineno} of {source.path} still names {name}" if other else ""
