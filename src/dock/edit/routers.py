"""Routers of a LangGraph graph: a node that chooses which one comes next, with its ways out in a table that can be read again.

The code of a router called `choose` is: CHOOSE_WAYS, the table; choose_way, which names a way; and choose, the node.
"""

from __future__ import annotations

import ast
import re

from dock.edit.source import text_in
from dock.files import FileProblem
from dock.starters import literal

START, END = "__start__", "__end__"
OTHERWISE = "otherwise"
RULES = {"rounds": 5}
NOTHING = "nothing"  # that a person sees beside the question
KEYS = {"rule": ("contains", "is"), "model": ("when",), "person": (), "code": ()}
ASKS = {"rule": "test", "model": "about", "person": "", "code": ""}


class Router:
    def __init__(self, name: str, how: str) -> None:
        self.name, self.how = name, how
        self.ways: dict[str, dict] = {}  # by name, `otherwise` too: `to`, and what it needs
        self.rounds = RULES["rounds"]
        self.awaits = self.config = False  # what the function that chooses needs
        # Where it is in the file, once it is there.
        self.table = self.choose = self.function = self.most = None

    ways_name = property(lambda self: f"{self.name.upper()}_WAYS")
    rounds_name = property(lambda self: f"{self.name.upper()}_ROUNDS")
    chooser = property(lambda self: f"{self.name}_way")
    counter = property(lambda self: f"{self.name}_rounds")
    otherwise = property(lambda self: self.ways[OTHERWISE]["to"])
    ask = property(lambda self: ASKS[self.how])

    def names(self) -> list[str]:
        return [self.name, self.ways_name, self.rounds_name, self.chooser]

    def goes(self) -> dict[str, str]:
        return {name: way["to"] for name, way in self.ways.items()}

    def targets(self) -> set[str]:
        return set(self.goes().values())

    def back(self) -> set[str]:
        return {way["to"] for way in self.ways.values() if way.get("back")}

    def set_back(self, targets: set[str]) -> None:
        for way in self.ways.values():
            way.pop("back", None)
            if way["to"] in targets:
                way["back"] = True

    def aim(self, old: str, new: str) -> None:
        for way in self.ways.values():
            if way["to"] == old:
                way["to"] = new

    def fill(self, values: dict) -> None:
        """What a person filled in."""
        if not re.fullmatch(r"[1-9][0-9]{0,2}", values["rounds"]):
            raise FileProblem("Most rounds is a number from 1 to 999")
        known = self.back()
        self.rounds = int(values["rounds"])
        self.ways = {}
        for way in values["ways"]:
            key = {"test": way.get("test"), "about": "when", "": None}[self.ask]
            self.ways[way["name"]] = {"to": way["to"], **({key: way["text"]} if key else {})}
        self.ways[OTHERWISE] = {"to": values["otherwise"]}
        self.set_back(known)  # worked out again afterwards

    def for_page(self) -> list[dict]:
        found = []
        for name, way in self.ways.items():
            if name != OTHERWISE:
                key = next((k for k in KEYS[self.how] if k in way), "")
                found.append({"name": name, "to": way["to"], "text": way.get(key, ""), "test": key if self.how == "rule" else ""})
        return found

    # ---------- its code ----------

    def table_code(self, words) -> str:
        head = f"# The ways out of {self.name}: where each one goes{', and when' if self.ask else ''}.\n" if self.table is None else ""
        lines = ""
        for name, way in self.ways.items():
            rest = "".join(f", {literal(k)}: {v if v is True else literal(v)}" for k, v in way.items() if k != "to")
            lines += f'    {literal(name)}: {{"to": {words(way["to"])}{rest}}},\n'
        most = f"{self.rounds_name} = {self.rounds}  # how often in a row it may go back\n" if self.most is None else ""
        return f"{head}{self.ways_name} = {{\n{lines}}}\n{most}"

    def node_code(self, style: str, typed: str) -> str:
        head = f"{'async ' if self.awaits else ''}def {self.name}({typed}{', config: RunnableConfig' if self.config else ''}) -> Command:\n"
        call = f"{'await ' if self.awaits else ''}{self.chooser}(state{', config' if self.config else ''})"
        body = f'    way = {self.ways_name}.get({call}, {self.ways_name}["{OTHERWISE}"])\n'
        if not self.back():
            return f'{head}{body}    return Command(goto=way["to"])\n'
        rounds = f"state.{self.counter}" if style == "attribute" else f'state.get("{self.counter}", 0)'
        return (f'{head}{body}    rounds = {rounds} + 1 if way.get("back") else 0\n'
                f"    if rounds > {self.rounds_name}:\n"
                f'        way, rounds = {self.ways_name}["{OTHERWISE}"], 0\n'
                f'    return Command(goto=way["to"], update={{"{self.counter}": rounds}})\n')

    def line_code(self, builder: str, words) -> str:
        labels: dict[str, list[str]] = {}
        for name, way in self.ways.items():
            labels.setdefault(way["to"], []).append(name)
        ends = ", ".join(f"{words(to)}: {literal(', '.join(names))}" for to, names in labels.items())
        return f"{builder}.add_node({literal(self.name)}, {self.name}, destinations={{{ends}}})\n"


def chooser(name: str, how: str, state: dict | None, reads: str, typed: str = "state", llm: str = "", ways: str = "", question: str = "") -> str:
    """The function that names a way out."""
    if how == "code":
        return f'def {name}({typed}) -> str:\n    # Return the name of one of the ways out.\n    return "{OTHERWISE}"\n'
    attribute = bool(state) and state["style"] == "attribute"
    if reads == "messages":
        text = f"{'state.messages' if attribute else 'state["messages"]'}[-1].text"
    else:
        text = f"{f'state.{reads}' if attribute else f'state.get("{reads}")'} or \"\""
    if how == "rule":
        return (f"def {name}({typed}) -> str:\n    text = ({text}).strip().casefold()\n"
                f"    for name, way in {ways}.items():\n"
                f'        if "is" in way and text == way["is"].casefold() or "contains" in way and way["contains"].casefold() in text:\n'
                f'            return name\n    return "{OTHERWISE}"\n')
    if how == "person":
        asked = literal(question) if reads == NOTHING else f"{literal(question)} + \"\\n\\n\" + ({text})"
        return (f"def {name}({typed}) -> str:\n    # The run waits here until the person answers.\n"
                f'    names = [name for name in {ways} if name != "{OTHERWISE}"]\n'
                f'    said = interrupt({{"question": {asked}, "choices": names}})\n'
                f'    return next((name for name in names if name.casefold() == str(said).strip().casefold()), "{OTHERWISE}")\n')
    return (f"async def {name}({typed}, config: RunnableConfig) -> str:\n"
            f'    ways = "\\n".join(f"{{name}}: {{way[\'when\']}}" for name, way in {ways}.items() if "when" in way)\n'
            f'    ask = f"Which of these fits the text best? Answer with its name only, or with {OTHERWISE} when none fits.\\n\\n{{ways}}"\n'
            f"    llm = {llm}\n"
            f'    # "nostream" keeps its answer out of the reply.\n'
            f'    answer = await llm.with_config(tags=["nostream"]).ainvoke([SystemMessage(ask), HumanMessage({text})])\n'
            f"    said = answer.text.strip().strip(\"\\\"'.*`\").casefold()\n"
            f'    return next((name for name in {ways} if name.casefold() == said), "{OTHERWISE}")\n')


def same(function: ast.stmt, code: str) -> bool:
    try:
        return ast.dump(function) == ast.dump(ast.parse(code).body[0])
    except SyntaxError:
        return False


def routers_in(editor) -> dict[str, Router]:
    """The routers that were made here and are still as they were. Any other is an ordinary node."""
    source, found = editor.source, {}
    functions = {n.name: n for n in source.tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for name, does in editor.does.items():
        router = Router(name, "code")
        function, choose, table = functions.get(name), functions.get(router.chooser), editor.assigned(router.ways_name)
        most = editor.assigned(router.rounds_name)
        if not (isinstance(does, ast.Name) and does.id == name and function and choose and table and most and isinstance(table.value, ast.Dict)):
            continue
        for key, value in zip(table.value.keys, table.value.values):
            way = {}
            for k, v in zip(value.keys, value.values) if isinstance(value, ast.Dict) else ():
                if text_in(k) == "to" and isinstance(v, ast.Name) and v.id in ("START", "END"):
                    way["to"] = END
                elif isinstance(v, ast.Constant):
                    way[text_in(k)] = v.value
            router.ways[text_in(key)] = way
        if None in router.ways or OTHERWISE not in router.ways or not all(isinstance(w.get("to"), str) for w in router.ways.values()):
            continue
        keys = {k for way in router.ways.values() for k in way}
        router.how = "rule" if keys & {"contains", "is"} else "model" if "when" in keys else "code"
        if not isinstance(most.value, ast.Constant) or not isinstance(most.value.value, int):
            continue
        router.rounds = most.value.value
        arguments = [a.arg for a in [*choose.args.args, *choose.args.kwonlyargs]]
        router.awaits, router.config = isinstance(choose, ast.AsyncFunctionDef), "config" in arguments
        state, first = editor.state(), next(iter(function.args.args), None)
        typed = f"state: {ast.unparse(first.annotation)}" if first is not None and first.annotation is not None else "state"
        if not same(function, router.node_code(state["style"] if state else "item", typed)):
            continue
        router.table, router.choose, router.function, router.most = table, choose, function, most
        found[name] = router
    return found
