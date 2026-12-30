"""Changing an agent on its picture: what can be changed, and the new text of its files.

Each kind that has a picture may bring an editor. It reads the agent's Python without running it, and changes only what it
is sure about; everything else is said in one sentence and left to the code. See docs/design/editing.md.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from dock import files, starters
from dock.edit.source import Source
from dock.files import FileProblem


@dataclass(frozen=True)
class Field:
    """One thing a person fills in. The page draws it by its type and knows nothing else of it."""

    name: str
    label: str
    type: str = "line"  # line, text, code, choice, tools or ways
    value: str | list = ""
    note: str = ""
    required: bool = True
    choices: Sequence[tuple[str, str]] = ()  # of a line: what to suggest; of ways: where they can go
    when: dict[str, str] | None = None  # only shown while other fields have these values
    ask: str = ""  # of ways: what else each one needs, `test` (a rule) or `about` (words for a model)
    words: str = ""  # fields of the state can be put into its text, the way a `prompt` or `code` names them


@dataclass(frozen=True)
class Action:
    id: str
    label: str
    fields: Sequence[Field] = ()
    note: str = ""


@dataclass
class Offers:
    board: list[Action] = field(default_factory=list)
    nodes: dict[str, list[Action]] = field(default_factory=dict)  # by the id of the node
    lines: dict[str, list[Action]] = field(default_factory=dict)  # by "from → to"
    joins: list[str] = field(default_factory=list)  # nodes that a new line can start from
    file: str = ""
    state: dict | None = None  # what the nodes share: `fields`, each with who reads and writes it; its actions are in `nodes`, by `at`

    def of(self, action: str, at: str) -> Action:
        for one in self.nodes.get(at) or self.lines.get(at) or [] if at else self.board:
            if one.id == action:
                return one
        raise FileProblem("This cannot be changed here", 422)

    def for_page(self) -> dict:
        return asdict(self)


class Project:
    """The agent's files while a change is worked out. Nothing is written here."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.known: dict[str, dict | None] = {}
        self.new: dict[str, str] = {}

    def read(self, path: str) -> str | None:
        """The text as it will be, with \\n at the end of lines."""
        if path in self.new:
            return self.new[path]
        if path not in self.known:
            try:
                self.known[path] = files.read(self.root, path)
            except FileProblem as problem:
                if problem.status != 404:
                    raise
                self.known[path] = None
        found = self.known[path]
        return None if found is None else found["text"].replace("\r\n", "\n")

    def write(self, path: str, text: str) -> None:
        if text != self.read(path):
            self.new[path] = text

    def changes(self) -> list[dict]:
        """Every changed file, before and after. A file written on Windows stays that way."""
        found = []
        for path, text in self.new.items():
            old = self.known[path]
            before = old["text"] if old else ""
            windows = before.count("\n") == before.count("\r\n") > 0
            found.append({"path": path, "version": old["version"] if old else None, "before": before,
                          "after": text.replace("\n", "\r\n") if windows else text})
        return found

    # ---------- the agent's other files ----------

    def source(self, path: str) -> Source:
        text = self.read(path)
        if text is None:
            raise FileProblem(f"There is no file {path}", 422)
        return Source(path, text)

    def module(self, name: str) -> str | None:
        """The agent's own file behind the name of a module."""
        base = name.replace(".", "/")
        return next((p for p in (f"{base}.py", f"{base}/__init__.py") if self.read(p) is not None), None)

    def package(self, wanted: str) -> None:
        """Adds a package to pyproject.toml. An agent without that file has no packages of its own."""
        text = self.read("pyproject.toml")
        if text is None:
            return
        name = lambda line: re.split(r"[^\w.-]", line, maxsplit=1)[0].lower().replace("_", "-")
        try:
            listed = tomllib.loads(text)["project"].get("dependencies", [])
            if any(name(one) == name(wanted) for one in listed):
                return
            line = f'"{wanted}",'
            put = lambda m: m[0] + (f"\n  {line}" if text[m.end():m.end() + 1] == "\n" else f"\n  {line}\n" if not listed else f"{line} ")
            changed = re.sub(r"^dependencies\s*=\s*\[", put, text, count=1, flags=re.MULTILINE)
            if tomllib.loads(changed)["project"]["dependencies"] != [wanted, *listed]:
                raise ValueError
        except (tomllib.TOMLDecodeError, KeyError, TypeError, AttributeError, ValueError):
            raise FileProblem(f"Add {wanted} to pyproject.toml first. It could not be done here", 422) from None
        self.write("pyproject.toml", changed)

    def variable(self, name: str) -> None:
        """Lets the agent have an environment variable."""
        text = self.read("agent.yaml") or ""
        listed = (yaml.safe_load(text) or {}).get("env") or []
        if name and name not in listed:
            self.write("agent.yaml", starters.with_setting(text, "env", [*listed, name]))

    def mate(self, agent_id: str) -> None:
        """Lets the agent ask another one."""
        text = self.read("agent.yaml") or ""
        listed = (yaml.safe_load(text) or {}).get("agents") or []
        if agent_id not in listed:
            self.write("agent.yaml", starters.with_setting(text, "agents", {**listed, agent_id: {}} if isinstance(listed, dict) else [*listed, agent_id]))

    def tools(self, source: Source, names: Iterable[str], decorator: str) -> None:
        """Makes the ready tools usable in `source`: writes them to tools.py where they are missing, and imports them."""
        names = list(names)
        ready = {a.asname or a.name for n in source._from("tools") for a in n.names}
        wanted = [n for n in names if n not in ready and n not in source.bound()]
        text = self.read("tools.py")
        there = Source("tools.py", text).bound() if text is not None else set()
        missing = [n for n in wanted if n not in there]
        if missing and text is None:
            self.write("tools.py", starters.tools_file(missing, decorator))
        elif missing:
            self.write("tools.py", starters.more_tools(text, missing, decorator))
        if wanted:
            source.need("tools", *wanted)
        if "current_time" in missing:
            self.package(starters.TIME_ZONES)


def tools_field(value: list[str] = (), required: bool = False, when: dict | None = None) -> Field:
    return Field("tools", "Tools", "tools", list(value), required=required, when=when,
                 choices=[(name, starters.TOOL_NAMES[name]) for name in starters.TOOLS])


def servers_field(servers: list, value: list[str] = (), when: dict | None = None) -> list[Field]:
    """The agent's MCP servers, for the kind of agent whose code has to name them."""
    names = [s.name for s in servers if s.tools or s.ask]
    return [Field("servers", "MCP servers", "tools", list(value), "With the tools allowed in Settings", required=False, when=when, choices=[(n, n) for n in names])] if names else []


def model_fields(when: dict | None = None, providers: tuple[str, ...] = starters.USUAL) -> list[Field]:
    """Which model, for an agent that has none to go by."""
    fields = [Field("provider", "Provider", "choice", providers[0], choices=[(p, starters.PROVIDER_NAMES[p]) for p in providers], when=when)]
    for one in providers:
        model, key = starters.FIRST_MODELS[one]
        mine = {**(when or {}), "provider": one}
        fields += [Field("model", "Model", value=model, when=mine),
                   Field("key", "Key variable", value=key, note="The name of the variable, not the key itself", required=one != "compatible", when=mine)]
        if one == "compatible":
            fields.append(Field("address", "Address", note="Such as http://127.0.0.1:11434/v1", when=mine))
    return fields


def ways_in(one: Field, value) -> list[dict]:
    """The ways out of a router: a name and where it goes, with a rule or a description."""
    if not isinstance(value, list) or not 1 <= len(value) <= starters.MAX_ITEMS or not all(isinstance(v, dict) for v in value):
        raise FileProblem("Add at least one way out" if not value else f"Send a list of at most {starters.MAX_ITEMS} ways out")
    found, names = [], {"otherwise"}
    for way in value:
        name = starters.text_field(way, "name", "The name of a way out", one_line=True)
        if not re.fullmatch(r"\w[\w -]{0,39}", name):
            raise FileProblem("The name of a way out has letters, digits, spaces, - and _")
        if name.casefold() in names:
            raise FileProblem(f"There is more than one way out called {name}")
        names.add(name.casefold())
        if way.get("to") not in [to for to, _ in one.choices]:
            raise FileProblem(f"Choose where {name} goes")
        kept = {"name": name, "to": way["to"]}
        if one.ask:
            kept["text"] = starters.text_field(way, "text", f"The words for {name}", one_line=True)
        if one.ask == "test":
            kept["test"] = way.get("test") or "contains"
            if kept["test"] not in ("contains", "is"):
                raise FileProblem(f"Choose contains or is for {name}")
        found.append(kept)
    return found


def filled(action: Action, values: dict) -> dict:
    """What a person filled in, checked against the fields they were shown. What is left out stays as it is."""
    found: dict = {}
    for one in action.fields:
        if one.when and any(found.get(k) != v for k, v in one.when.items()):
            continue
        if one.name not in values and one.value:
            values = {**values, one.name: one.value}
        if one.type == "tools":
            chosen = values.get(one.name) or []
            if not isinstance(chosen, list) or any(v not in dict(one.choices) for v in chosen):
                raise FileProblem("There is no such tool")
            found[one.name] = [name for name, _ in one.choices if name in chosen]
            if one.required and not found[one.name]:
                raise FileProblem(f"Choose at least one of the {one.label.lower()}")
        elif one.type == "ways":
            found[one.name] = ways_in(one, values.get(one.name))
        elif one.type == "choice":
            found[one.name] = values.get(one.name)
            if found[one.name] not in [value for value, _ in one.choices]:
                raise FileProblem(f"Choose {one.label.lower()}")
        else:
            found[one.name] = starters.text_field(values, one.name, one.label, one.required, one.type == "line")
    return found
