"""The agents of a Google ADK tree: add, change and remove them, with their instructions and tools."""

from __future__ import annotations

import ast
import re
from dataclasses import replace

from dock.edit import Action, Field, Offers, Project, filled, tools_field
from dock.edit.calls import Scope, all_names, fill, set_tools, shown, variable, written
from dock.edit.pieces import can_take, new_tool, tool_fields
from dock.edit.source import called, names_in, option, text_in
from dock.files import FileProblem
from dock.starters import literal

MODELS, FLOWS = ("LlmAgent", "Agent"), ("SequentialAgent", "ParallelAgent", "LoopAgent")
IN_ORDER = ("SequentialAgent", "LoopAgent")
WAY, FIRST, AFTER = " → ", "first", "after"  # a place in a flow, as in `writer → after`
PLACE = re.compile(r"\{(\w+)\??}")  # what ADK fills in from the state
WAYS = {"SequentialAgent": "Runs last in", "ParallelAgent": "Runs side by side in", "LoopAgent": "Runs last in each round of"}


class Editor:
    MODELS, FLOWS = MODELS, FLOWS
    LIST, INSTRUCTIONS, ABOUT, TOOL = "sub_agents", "instruction", "description", ""  # what the framework calls them
    SHARED = False  # whether one agent may be under several
    WRAPS = "google.adk.tools", "AgentTool"  # what makes a tool of an agent; None when an agent can do that itself

    def __init__(self, agent, project: Project) -> None:
        self.project = project
        module, _, self.entry = agent.entry.partition(":")
        path = project.module(module)
        if path is None:
            raise FileProblem(f"This agent can only be changed in the code: {module} is not a file of this agent", 422)
        self.source = project.source(path)
        self.read()

    def read(self) -> None:
        self.scope = Scope(self.source, self.entry, " ".join((*self.MODELS, *self.FLOWS)))
        self.names: dict[str, str] = {}  # the agent's name -> its variable, "" for one that is returned at once
        self.under: dict[str, tuple[str, list[str]]] = {}  # variable -> the name above it, and all at its side
        self.root = self.walk("", self.scope.call, set())

    def walk(self, variable_: str, call: ast.Call, seen: set[str]) -> str:
        name = text_in(option(call, "name"))
        if name is None or called(call) not in (*self.MODELS, *self.FLOWS) or name in self.names:
            raise FileProblem(f"This agent can only be changed in the code: see line {call.lineno} of {self.source.path}", 422)
        self.names[name] = variable_
        self.calls = getattr(self, "calls", {}) if len(self.names) > 1 else {}
        self.calls[name] = call
        listed = self.scope.listed(call, self.LIST)
        for one in listed or ():
            if self.SHARED and one in self.under:
                continue
            if one in seen:
                raise FileProblem(f"This agent can only be changed in the code: {one} is used twice", 422)
            self.under[one] = (name, listed)
            self.walk(one, self.scope.of[one][1], seen | {one})
        return name

    # ---------- what can be done ----------

    def path(self, name: str) -> str:
        """Its place in the picture: inside the flows above it, but not inside the first agent itself."""
        parts, one = [name], name
        while self.names[one]:
            one = self.under[self.names[one]][0]
            if called(self.calls[one]) in self.FLOWS and one != self.root:
                parts.insert(0, one)
        return ":".join(parts)

    def places(self, but: str = "") -> list[tuple[str, str]]:
        """Where an agent can be: under another one, or at a place in a flow. `but` is the one that moves."""
        found, own = [], self.names.get(but)
        for name, call in self.calls.items():
            beside = self.scope.listed(call, self.LIST)
            if beside is None or but and name in self.below(but):
                continue
            beside, here, what = [self.named(one) for one in beside if one != own], self.path(name), called(call)
            if what not in IN_ORDER or not beside:
                found.append((here, f"{WAYS.get(what, 'Handed over to by')} {name}"))
                continue
            found.append((f"{self.path(beside[-1])}{WAY}{AFTER}", f"Runs last in {name}"))
            found += [(f"{self.path(one)}{WAY}{AFTER}", f"Runs after {one} in {name}") for one in beside[:-1]]
            found.append((f"{here}{WAY}{FIRST}", f"Runs first in {name}"))
        return found

    def place(self, place: str) -> tuple[str, str | None]:
        """The agent above, and the one before in its flow: "" for the first place, None where the order says nothing."""
        name, _, where = place.partition(WAY)
        name = name.rsplit(":", 1)[-1]
        return (self.under[self.names[name]][0], name) if where == AFTER else (name, "" if where == FIRST else None)

    def named(self, own: str) -> str:
        """The name of the agent in a variable."""
        return next(name for name, variable_ in self.names.items() if variable_ == own)

    def below(self, name: str) -> set[str]:
        """An agent and all under it."""
        found, open_ = set(), [name]
        while open_:
            if (one := open_.pop()) not in found:
                found.add(one)
                open_ += [self.named(n) for n in self.scope.listed(self.calls[one], self.LIST) or ()]
        return found

    def line_fields(self, name: str) -> list[Field]:
        """Where an agent is now."""
        above, beside = self.under[self.names[name]]
        at = beside.index(self.names[name])
        now = self.path(above)
        if called(self.calls[above]) in IN_ORDER and len(beside) > 1:
            now = f"{self.path(self.named(beside[at - 1]))}{WAY}{AFTER}" if at else f"{now}{WAY}{FIRST}"
        places = self.places(name)
        return [Field("from", "Where", "choice", now, choices=places)] if len(places) > 1 and now in dict(places) else []

    def fields(self) -> list[Field]:
        return [Field(self.INSTRUCTIONS, "Instructions", "text", words="prompt"),
                Field(self.ABOUT, "Description", note="Other agents read it to know when to hand over", required=False),
                Field("include_contents", "Gets", "choice", "default", choices=[("default", "The whole conversation"), ("none", "Only the newest message")]),
                Field("output_key", "Answer is kept as", note="Such as summary. Others can use it, as in {summary?}", required=False), tools_field()]

    def shared(self) -> dict | None:
        """What agents keep for each other."""
        writes, reads = self.kept(), {}
        for name, call in self.calls.items():
            for word in PLACE.findall(text_in(option(call, self.INSTRUCTIONS)) or ""):
                reads.setdefault(word, []).append(self.path(name))
        return {"fields": [{"at": f"state:{key}", "name": key, "type": "Text", "note": "", "reads": list(dict.fromkeys(reads.get(key, []))), "writes": [self.path(n) for n in names],
                            "prompt": f"{{{key}?}}", "code": ""} for key, names in writes.items()], "unclear": []} if writes else None

    def kept(self) -> dict[str, list[str]]:
        """What answers are kept as, and by which agents."""
        found: dict[str, list[str]] = {}
        for name, call in self.calls.items():
            if key := text_in(option(call, "output_key")):
                found.setdefault(key, []).append(name)
        return found

    def readers(self, key: str, but: str) -> list[str]:
        """Who names what only this agent keeps. A run fails when nothing fills it in, unless it is written {key?}."""
        if self.kept().get(key) != [but]:
            return []
        return [n for n, c in self.calls.items() if n != but and key in PLACE.findall(text_in(option(c, self.INSTRUCTIONS)) or "")]

    def offers(self) -> Offers:
        found = Offers(file=self.source.path, state=self.shared())
        places = self.places()
        if places and self.model() is not None:
            found.board = [Action("add", "Add agent", [Field("name", "Name", note="Such as fact_checker"), *self.fields(),
                                                       Field("under", "Where", "choice", places[0][0], choices=places)])]
        if takers := [(n, n) for n, c in self.calls.items() if called(c) in self.MODELS and can_take(c)]:
            found.board.append(Action("tool", "New tool", tool_fields(self.project, takers, "For")))
        for name, call in self.calls.items():
            actions = [Action("change", "Change", shown(call, self.fields()))] if called(call) in self.MODELS else []
            if actions and can_take(call) and self.model() is not None:
                actions.append(Action("helper", "Add agent as a tool", [Field("name", "Name", note="Such as fact_checker"), self.fields()[0], replace(self.fields()[1], note="The agent reads it to know when to use this", required=True), tools_field()],
                                      f"{name} asks it, reads its answer, and goes on itself."))
            if actions and option(call, "tools") is not None:
                found.nodes[f"{self.path(name)} tools"] = actions[:1]
            if self.names[name] and (lines := self.line_fields(name)):
                actions.append(Action("lines", "Connections", lines))
            if self.names[name]:
                actions.append(Action("remove", "Remove agent"))
            found.nodes[self.path(name)] = actions
        return found

    def model(self) -> str | None:
        """The model of the first agent that has one, as source."""
        return next((self.source.of(v) for c in self.calls.values() if (v := option(c, "model")) is not None), None)

    # ---------- doing it ----------

    def apply(self, action: str, at: str, values: dict) -> str:
        found = self.offers().of(action, at)
        values = filled(found, values)
        name = at.rsplit(":", 1)[-1].removesuffix(" tools")
        self.want = set(self.names)
        getattr(self, f"do_{action}")(name, values, list(found.fields))
        self.renew()
        if set(self.names) != self.want:
            raise FileProblem("The change did not come out right. Change it in the code", 422)
        return ""

    def renew(self) -> None:
        self.project.write(self.source.path, self.source.done())
        self.source = self.project.source(self.source.path)
        self.read()

    def do_change(self, name: str, values: dict, fields: list) -> None:
        self.check_key(values)
        old, new = text_in(option(self.calls[name], "output_key")), values.get("output_key")
        if old and new is not None and new != old and (readers := self.readers(old, name)):
            if not new:
                raise FileProblem(f"{', '.join(readers)} still {'uses' if len(readers) == 1 else 'use'} {{{old}}}. Change that first", 422)
            for one in readers:
                text = text_in(option(self.calls[one], self.INSTRUCTIONS))
                self.source.set_option(self.calls[one], self.INSTRUCTIONS, literal(re.sub(rf"\{{{old}(\??)}}", rf"{{{new}\1}}", text)))
        fill(self.source, self.calls[name], fields, values)
        if "tools" in values:
            set_tools(self.project, self.source, self.calls[name], values["tools"], self.TOOL)

    def do_tool(self, at: str, values: dict, fields: list) -> None:
        call = self.calls[values["owner"]]
        place = self.scope.function or min((s for s, _ in self.scope.of.values()), key=lambda s: s.lineno)
        name = new_tool(self.project, self.source, values, self.TOOL, place)
        self.scope.set_names(call, "tools", [*(names_in(option(call, "tools")) or []), name])

    def do_helper(self, at: str, values: dict, fields: list) -> None:
        own, call = self.new_agent(at, values), self.calls[at]
        if self.WRAPS:
            self.source.need(*self.WRAPS)
            made = f"{self.WRAPS[1]}({own})"
        else:
            made = f"{own}.as_tool(tool_name={literal(values['name'])}, tool_description={literal(values[self.ABOUT])})"
        self.scope.set_names(call, "tools", [*(names_in(option(call, "tools")) or []), made])

    def do_add(self, at: str, values: dict, fields: list) -> None:
        above, before = self.place(values["under"])
        own, beside = self.new_agent(above, values), list(self.scope.listed(self.calls[above], self.LIST))
        beside.insert(len(beside) if before is None else beside.index(self.names[before]) + 1 if before else 0, own)
        self.scope.set_names(self.calls[above], self.LIST, beside)
        self.want.add(values["name"])

    def do_lines(self, name: str, values: dict, fields: list) -> None:
        own, (above, before) = self.names[name], self.place(values["from"])
        old, now = self.under[own]
        beside = [one for one in self.scope.listed(self.calls[above], self.LIST) if one != own]
        beside.insert(len(beside) if before is None else beside.index(self.names[before]) + 1 if before else 0, own)
        if above != old:
            if len(now) == 1 and called(self.calls[old]) in self.FLOWS:
                raise FileProblem(f"{old} needs at least one agent", 422)
            self.scope.set_names(self.calls[old], self.LIST, [one for one in now if one != own])
            self.bring_up([own], self.statement(above))
        if above != old or beside != now:
            self.scope.set_names(self.calls[above], self.LIST, beside)

    def bring_up(self, agents: list[str], before: ast.stmt) -> None:
        """Moves what makes these agents, and all under them, above a statement that is going to use them."""
        moved: dict[str, ast.stmt] = {}

        def take(own: str) -> None:
            statement, call = self.scope.of[own]
            if own in moved or statement.lineno < before.lineno:
                return
            for one in self.scope.listed(call, self.LIST) or ():
                take(one)
            moved[own] = statement

        for own in agents:
            take(own)
        if not moved:
            return
        later = {n.id for s in self.scope.body if s.lineno >= before.lineno and s not in moved.values() for n in ast.walk(s) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        for statement in moved.values():
            if used := next((n for n in ast.walk(statement) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in later), None):
                raise FileProblem(f"Line {used.lineno} of {self.source.path} uses {used.id}, which is made further down than line {before.lineno}. Move it up in the code first", 422)
        self.source.add_before(before, "".join(self.source.text[slice(*self.source.whole_lines(s))].rstrip("\n") + "\n" for s in moved.values()))
        for statement in moved.values():
            self.source.drop(statement)

    def check_key(self, values: dict) -> None:
        if (key := values.get("output_key")) and not key.isidentifier():
            raise FileProblem("What the answer is kept as has letters, digits and _, and starts with a letter")

    def new_agent(self, before: str, values: dict) -> str:
        """Writes an agent above the one called `before`, and returns its variable."""
        name = values["name"]
        self.check_key(values)
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,60}", name) or name == "user":
            raise FileProblem("The name has letters, digits and _, and starts with a letter")
        if name in self.names or any(text_in(option(call, "name")) == name for _, call in self.scope.of.values()):
            raise FileProblem(f"There is already an agent {name}")
        own = variable(name, "agent", all_names(self.source))
        like = next((c for c in self.calls.values() if called(c) in self.MODELS))
        lines = [("name", literal(name)), ("model", self.model()), *((k, literal(values[k])) for k in (self.ABOUT, self.INSTRUCTIONS) if values[k])]
        lines += [(k, literal(values[k])) for k in ("include_contents", "output_key") if values.get(k) not in (None, "", "default")]
        if values["tools"]:
            self.project.tools(self.source, values["tools"], self.TOOL)
            lines.append(("tools", f"[{', '.join(values['tools'])}]"))
        self.source.add_before(self.statement(before), written(own, self.source.of(like.func), lines, self.scope.indent))
        return own

    def statement(self, name: str) -> ast.stmt:
        own = self.names[name]
        return self.scope.of[own][0] if own else self.scope.statement

    def do_remove(self, name: str, values: dict, fields: list) -> None:
        own = self.names[name]
        above, beside = self.under[own]
        if len(beside) == 1 and called(self.calls[above]) in self.FLOWS:
            raise FileProblem(f"{above} needs at least one agent", 422)
        if self.scope.listed(self.calls[name], self.LIST):
            raise FileProblem(f"Remove the agents under {name} first", 422)
        if other := self.scope.only_in(own, [option(self.calls[above], self.LIST)]):
            raise FileProblem(f"Line {other.lineno} of {self.source.path} still uses {own}. Change that in the code first", 422)
        key = text_in(option(self.calls[name], "output_key"))
        if key and (readers := self.readers(key, name)):
            raise FileProblem(f"{', '.join(readers)} still {'uses' if len(readers) == 1 else 'use'} {{{key}}}. Change that first", 422)
        self.scope.set_names(self.calls[above], self.LIST, [one for one in beside if one != own])
        self.source.drop(self.scope.of[own][0])
        self.want.discard(name)
