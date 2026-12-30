"""The state of a LangGraph graph: its fields, which nodes use each one, and adding, changing and removing them."""

from __future__ import annotations

import ast

import yaml

from dock import starters
from dock.edit import Action, Field, Project
from dock.edit.pieces import FUNCTIONS, function_in, good_name, python_files
from dock.edit.source import Source, called, option, text_in
from dock.files import FileProblem

ANSWERS = {"text": "str", "whole": "int", "number": "float", "yes": "bool", "list": "list[str]", "grows": "list[str]"}  # what a model can fill in, as it is asked for
LIST = "state:"  # the place of the whole state; a field is at state:<name>. No node can have : in its name
GROWS = "Annotated[list, operator.add]"
# By kind: its name on the page, its type in Python, and how it starts where a value is needed.
KINDS = {
    "text": ("Text", "str", '""'),
    "whole": ("Whole number", "int", "0"),
    "number": ("Number", "float", "0.0"),
    "yes": ("Yes or no", "bool", "False"),
    "list": ("List", "list", "[]"),
    "grows": ("List that grows", GROWS, "[]"),
    "data": ("Data", "dict", "{}"),
}
CHOICES = [(kind, name) for kind, (name, _, _) in KINDS.items()]


def bare(annotation: ast.expr) -> ast.expr:
    """The type itself, without what says that it may be missing."""
    if isinstance(annotation, ast.Subscript) and ast.unparse(annotation.value).split(".")[-1] in ("NotRequired", "Required", "Optional"):
        return bare(annotation.slice)
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr) and isinstance(annotation.right, ast.Constant) and annotation.right.value is None:
        return bare(annotation.left)
    return annotation


def kind_of(annotation: ast.expr) -> str:
    """Empty for a type that the page does not know."""
    written = ast.unparse(bare(annotation))
    return next((kind for kind, (_, code, _) in KINDS.items() if code == written), "")


def may_miss(annotation: ast.expr) -> bool:
    return bare(annotation) is not annotation


class Uses:
    """What one function does with the state it is given."""

    def __init__(self, function: ast.stmt | None, attribute: bool, only_named: bool = False) -> None:
        self.reads: dict[str, list[ast.AST]] = {}
        self.writes: dict[str, list[ast.AST]] = {}
        self.whole = function is None  # it does more with it than can be read here
        if function is None:
            return
        given = [*function.args.posonlyargs, *function.args.args]
        name = given[0].arg if given else None
        above = {id(child): node for node in ast.walk(function) for child in ast.iter_child_nodes(node)}
        for one in ast.walk(function):
            if isinstance(one, ast.Name) and one.id == name and not self.read(one, above, attribute):
                self.whole = True
            elif called(one) == "Command" and (update := option(one, "update")) is not None:
                self.write(update)
        for value in returned(function):
            if called(value) != "Command":
                self.write(value)
        if only_named:
            self.whole = False

    def read(self, state: ast.Name, above: dict, attribute: bool) -> bool:
        user = above[id(state)]
        if isinstance(user, ast.Subscript) and user.value is state and isinstance(user.ctx, ast.Load):
            key = user.slice
        elif isinstance(user, ast.Attribute) and attribute and isinstance(user.ctx, ast.Load):
            self.reads.setdefault(user.attr, []).append(user)
            return True
        elif isinstance(user, ast.Attribute) and user.attr == "get" and isinstance(call := above[id(user)], ast.Call) and call.func is user and call.args:
            key = call.args[0]
        else:
            return False
        if (name := text_in(key)) is None:
            return False
        self.reads.setdefault(name, []).append(key)
        return True

    def write(self, value: ast.expr) -> None:
        if not isinstance(value, ast.Dict):
            self.whole = self.whole or not (isinstance(value, ast.Constant) and value.value is None)
            return
        for key in value.keys:
            if (name := text_in(key)) is None:
                self.whole = True
            else:
                self.writes.setdefault(name, []).append(key)


def returned(function: ast.stmt) -> list[ast.expr]:
    """What it returns itself, not what functions inside it do."""
    found, open_ = [], list(function.body)
    while open_:
        one = open_.pop()
        if isinstance(one, ast.Return) and one.value is not None:
            values = [one.value]
            while values:
                value = values.pop()
                if isinstance(value, ast.IfExp):
                    values += [value.body, value.orelse]
                else:
                    found.append(value)
        elif not isinstance(one, (*FUNCTIONS, ast.ClassDef, ast.Lambda)):
            open_ += ast.iter_child_nodes(one)
    return found


class State:
    """For the editor of a graph, whose `state()` found the class."""

    def __init__(self, editor) -> None:
        self.editor, self.project, self.found = editor, editor.project, editor.state()
        self.attribute = self.found["style"] == "attribute"
        self.fields: dict[str, tuple[ast.AnnAssign, Source]] = self.found["fields"]
        call = editor.made.value
        given = yaml.safe_load(self.project.read("agent.yaml") or "") or {}
        texts = [name for name, (line, _) in self.fields.items() if kind_of(line.annotation) == "text"]
        usual = "messages" if self.found["messages"] else texts[0] if len(texts) == 1 else None
        # A graph with another class for what goes in or out has its own answer to this.
        self.ends = {end: given.get(end) or (usual if option(call, f"{end}_schema") is None else None) for end in ("input", "output")}
        self.unsaid = [end for end, name in self.ends.items() if name and name != "messages" and not given.get(end)]
        self.used: dict[str, list[tuple[Source, Uses]]] = {}
        for node in editor.nodes:
            self.used[node] = self.uses_of(node)

    def uses_of(self, node: str) -> list[tuple[Source, Uses]]:
        editor, does = self.editor, self.editor.does[node]
        if called(does) == "ToolNode":
            return []
        if router := editor.routers.get(node):
            return [(editor.source, Uses(one, self.attribute, only_named=one is router.function)) for one in (router.choose, router.function)]
        names = [does] + [n for d in editor.decisions.get(node, []) if d.value.args for n in d.value.args[1:2] if getattr(n, "id", "") != "tools_condition"]
        found = []
        for one in names:
            there = function_in(self.project, editor.source, one.id) if isinstance(one, ast.Name) else None
            found.append((there[0], Uses(there[1], self.attribute)) if there else (editor.source, Uses(None, self.attribute)))
        return found

    def users(self, name: str, how: str) -> list[str]:
        return [node for node, uses in self.used.items() if any(name in getattr(u, how) for _, u in uses)]

    def unclear(self) -> list[str]:
        return [node for node, uses in self.used.items() if any(u.whole for _, u in uses)]

    # ---------- what can be done ----------

    def for_page(self) -> dict:
        fields = []
        for name, (line, _) in self.fields.items():
            kind = kind_of(line.annotation)
            fields.append({
                "at": LIST + name, "name": name, "type": KINDS[kind][0] if kind else "Messages" if name == "messages" else ast.unparse(bare(line.annotation)),
                "note": self.note(name), "reads": self.users(name, "reads"), "writes": self.users(name, "writes"), **self.words(name, line),
            })
        if self.found["messages"] and "messages" not in self.fields:  # LangGraph's own class has it
            fields.insert(0, {"at": LIST + "messages", "name": "messages", "type": "Messages", "note": self.note("messages"),
                              "reads": self.users("messages", "reads"), "writes": self.users("messages", "writes"), **self.words("messages")})
        return {"fields": fields, "unclear": self.unclear()}

    def words(self, name: str, line: ast.AnnAssign | None = None) -> dict[str, str]:
        """How a prompt and how code name a field."""
        if any(router.counter == name for router in self.editor.routers.values()):
            return {"prompt": "", "code": ""}  # only its router needs it
        prompt = "{" + ("last_message" if name == "messages" else name) + "}"
        if self.attribute:
            return {"prompt": prompt, "code": f"state.{name}"}
        return {"prompt": prompt, "code": f'state.get("{name}")' if line is not None and may_miss(line.annotation) else f'state["{name}"]'}

    def note(self, name: str) -> str:
        router = next((r.name for r in self.editor.routers.values() if r.counter == name), None)
        if router:
            return f"Counts the rounds of {router}"
        ends = [end for end in ("input", "output") if self.ends[end] == name]
        return {2: "Your message, and the reply", 0: ""}.get(len(ends), "Your message" if ends == ["input"] else "The reply")

    def offers(self) -> dict[str, list[Action]]:
        found = {LIST: [Action("add_field", "Add field", [
            Field("name", "Name", note="Such as city"),
            Field("kind", "What it holds", "choice", "text", "A list that grows keeps what was in it. In any other field the newest value counts", choices=CHOICES),
        ], "It is empty until a node returns a value for it.")]}
        counters = {r.counter for r in self.editor.routers.values()}
        for name, (line, _) in self.fields.items():
            if name in counters or name == "messages":
                continue
            fields, kind, end = [Field("name", "Name", value=name)], kind_of(line.annotation), name in self.ends.values()
            if kind and not end:
                fields.append(Field("kind", "What it holds", "choice", kind, choices=CHOICES))
            found[LIST + name] = [Action("change_field", "Change field", fields), *([] if end else [Action("remove_field", "Remove field")])]
        return found

    # ---------- doing it ----------

    def source_of(self, path: str, known: dict[str, Source]) -> Source:
        """One for each file, so that all changes to it come together."""
        if path == self.editor.source.path:
            return self.editor.source
        return known.setdefault(path, self.project.source(path))

    def save(self, known: dict[str, Source]) -> None:
        for path, source in known.items():
            self.project.write(path, source.done())

    def new_name(self, name: str) -> str:
        good_name(name)
        if name in self.editor.shared():
            raise FileProblem(f"There is already a field called {name}")
        if name == "messages":
            raise FileProblem("messages is kept for a conversation. Choose another name")
        if name in self.editor.nodes:
            raise FileProblem(f"There is a node called {name}. A field needs another name")
        return name

    def typed(self, kind: str, source: Source) -> str:
        code = KINDS[kind][1]
        if kind == "grows":
            source.need("typing", "Annotated")
            source.need_module("operator")
        if not self.attribute:
            source.need("typing", "NotRequired")
            return f"NotRequired[{code}]"
        return code

    def start(self, kind: str, source: Source) -> str:
        """How it starts, for a class whose fields need a value."""
        first, made = KINDS[kind][2], self.found["class"]
        if first in ("[]", "{}") and any("dataclass" in ast.unparse(d) for d in made.decorator_list):
            source.need("dataclasses", "field")
            return f"field(default_factory={'list' if first == '[]' else 'dict'})"
        return first

    def add(self, values: dict) -> str:
        return self.add_all([values["name"]], values["kind"])

    def add_all(self, names: list[str], kind: str) -> str:
        names, known = [self.new_name(name) for name in names], {}
        source = self.source_of(self.found["source"].path, known) if self.found["class"] else self.editor.source
        rest = f" = {self.start(kind, source)}" if self.attribute else ""
        typed, made = self.typed(kind, source), self.found["class"]
        indent = made.body[0].col_offset if made else 4
        self.editor.put_field(self.found, source, f"\n{' ' * indent}".join(f"{name}: {typed}{rest}" for name in names))
        self.save(known)
        # With one more field it would no longer be clear which one gets the message.
        for end in self.unsaid:
            self.set_end(end, self.ends[end])
        return ""

    def set_end(self, end: str, name: str) -> None:
        self.project.write("agent.yaml", starters.with_setting(self.project.read("agent.yaml") or "", end, name))

    def change(self, name: str, values: dict) -> str:
        line, there = self.fields[name]
        known: dict[str, Source] = {}
        source, new = self.source_of(there.path, known), values["name"]
        kind = values.get("kind")
        if kind and kind != kind_of(line.annotation):
            self.retype(line, kind, source)
            for made, _ in self.answers(name):
                self.editor.source.replace(made.annotation, ANSWERS.get(kind, "str"))
        said = ""
        if new != name:
            self.new_name(new)
            self.elsewhere(name)
            source.replace(line.target, new)
            for one, uses in (pair for pairs in self.used.values() for pair in pairs):
                into = self.source_of(one.path, known)
                for place in {id(p): p for p in [*uses.reads.get(name, []), *uses.writes.get(name, [])]}.values():
                    if isinstance(place, ast.Attribute):
                        end = into.span(place)[1]
                        change = (end - len(name), end, new)
                    else:
                        quote = "'" if into.of(place).endswith("'") else '"'  # as it was: inside f"…" older Pythons take no other
                        change = (*into.span(place), quote + new + quote)
                    if change not in into.changes:  # two nodes can share a function
                        into.changes.append(change)
            for node in self.editor.nodes:
                self.rename_in_prompt(node, name, new)
            for made, given in self.answers(name):
                self.editor.source.replace(made.target, new)
                for one in given:
                    end = self.editor.source.span(one)[1]
                    self.editor.source.changes.append((end - len(name), end, new))
            for end, field in self.ends.items():
                if field == name and end not in self.unsaid:
                    self.set_end(end, new)
            said = "In conversations from before, this field starts empty."
            if unclear := self.unclear():
                said += f" {', '.join(unclear)} may use it in a way that cannot be read here, so look at the code."
        self.save(known)
        return said

    def answers(self, name: str) -> list[tuple[ast.AnnAssign, list[ast.Attribute]]]:
        """Where models fill in this field among several: the line of the class, and where its value is read."""
        found = {}
        for node in self.editor.nodes:
            now, function = self.editor.model_of(node), self.editor.function(node)
            if now and now[3] and name in now[3][1]:
                line = next(n for n in self.editor.answer_of(function).body if n.target.id == name)
                found[id(line)] = line, [n for n in ast.walk(function) if isinstance(n, ast.Attribute) and n.attr == name and getattr(n.value, "id", "") == "answer"]
        return list(found.values())

    def rename_in_prompt(self, node: str, name: str, new: str) -> None:
        """`{draft}` in a prompt, and where the function fills it in."""
        old, source, there = "{" + name + "}", self.editor.source, self.editor.prompt_at(node)
        if there is None or old not in there[0].value:
            return
        keys = [one for one in ast.walk(there[1]) if text_in(one) == old and one is not there[0]]
        if not keys:
            return
        for one, text in [(there[0], there[0].value.replace(old, "{" + new + "}")), *((key, "{" + new + "}") for key in keys)]:
            change = (*source.span(one), starters.literal(text))
            if change not in source.changes:
                source.changes.append(change)

    def retype(self, line: ast.AnnAssign, kind: str, source: Source) -> None:
        source.replace(line.annotation, self.typed(kind, source))
        if self.attribute and line.value is not None:
            source.replace(line.value, self.start(kind, source))

    def elsewhere(self, name: str) -> None:
        """Refuses a new name when the old one also stands somewhere that nobody can be sure about."""
        known = {(source.path, p.lineno, p.col_offset) for pairs in self.used.values() for source, uses in pairs
                 for p in [*uses.reads.get(name, []), *uses.writes.get(name, [])]}
        known |= {(self.editor.source.path, p.lineno, p.col_offset) for _, given in self.answers(name) for p in given}
        for path in python_files(self.project):
            try:
                source = self.editor.source if path == self.editor.source.path else self.project.source(path)
            except FileProblem:
                continue
            for one in ast.walk(source.tree):
                if (text_in(one) == name or self.attribute and isinstance(one, ast.Attribute) and one.attr == name) and (path, one.lineno, one.col_offset) not in known:
                    raise FileProblem(f"Line {one.lineno} of {path} also has {name}, and it is not clear what for. Change the name in the code", 422)

    def remove(self, name: str) -> str:
        users = list(dict.fromkeys([*self.users(name, "reads"), *self.users(name, "writes")]))
        if users:
            raise FileProblem(f"{', '.join(users)} still {'uses' if len(users) == 1 else 'use'} {name}. Change that first", 422)
        line, there = self.fields[name]
        owner = next(n for n in ast.walk(there.tree) if isinstance(n, ast.ClassDef) and line in n.body)
        if len(owner.body) == 1:
            raise FileProblem("The state needs at least one field", 422)
        known: dict[str, Source] = {}
        source = self.source_of(there.path, known)
        source.drop(line)
        self.save(known)
        unclear = self.unclear()
        return f"{', '.join(unclear)} may use it in a way that cannot be read here, so look at the code." if unclear else ""
