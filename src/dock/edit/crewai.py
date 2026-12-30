"""Members and tasks of a crew: add, change and remove them in the function that builds it."""

from __future__ import annotations

import ast
import re

from dock.edit import Action, Field, Offers, Project, filled, tools_field
from dock.edit.calls import Scope, all_names, fill, set_tools, shown, variable, written
from dock.edit.pieces import can_take, new_tool, tool_fields
from dock.edit.source import names_in, option, text_in
from dock.files import FileProblem
from dock.starters import literal

TOOL = "from crewai.tools import tool"
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_\-]*)}")  # what CrewAI fills in
FIRST = "first"


class Editor:
    def __init__(self, agent, project: Project) -> None:
        self.agent, self.project = agent, project
        module, _, self.entry = agent.entry.partition(":")
        path = project.module(module)
        if path is None:
            raise FileProblem(f"This crew can only be changed in the code: {module} is not a file of this agent", 422)
        self.source = project.source(path)
        self.read()

    def read(self) -> None:
        self.scope = Scope(self.source, self.entry, "Crew")
        members, tasks = (self.scope.listed(self.scope.call, name) for name in ("agents", "tasks"))
        if not members or not tasks:
            raise FileProblem(f"This crew can only be changed in the code: {self.source.path} does not list its agents and tasks by name", 422)
        self.members, self.tasks = members, tasks

    def call(self, name: str) -> ast.Call:
        return self.scope.of[name][1]

    def title(self, member: str) -> str:
        return (text_in(option(self.call(member), "role")) or member).strip()

    def word(self) -> str:
        """The placeholder that the person's message fills."""
        if self.agent.input:
            return self.agent.input
        found = dict.fromkeys(name for text in self.texts() for name in PLACEHOLDER.findall(text))
        return next(iter(found), "message")

    def texts(self) -> list[str]:
        return [t for name in [*self.members, *self.tasks] for k in self.call(name).keywords for n in ast.walk(k.value) if (t := text_in(n)) is not None]

    # ---------- what can be done ----------

    def member_fields(self) -> list[Field]:
        return [Field("role", "Role"), Field("goal", "Goal", "text", words="prompt"), Field("backstory", "Backstory", "text", words="prompt"), tools_field()]

    def task_fields(self, own: str | None = None) -> list[Field]:
        note = f"{{{self.word()}}} is what the person writes"
        who = option(self.call(own), "agent") if own else None
        places = [(FIRST, "First"), *((t, f"After task {self.tasks.index(t) + 1}") for t in self.tasks if t != own)]
        place = self.tasks.index(own) if own else len(self.tasks)
        fields = [Field("description", "Description", "text", note=note, words="prompt"), Field("expected_output", "Expected output", "text", words="prompt"),
                  Field("guardrail", "Check", "text", note="Such as: It names the total. A model compares the result with this, and the task is done again when it does not fit, up to 3 times", required=False)]
        if own is None or isinstance(who, ast.Name) and who.id in self.members:
            fields.append(Field("member", "Done by", "choice", who.id if who else self.members[0], choices=[(m, self.title(m)) for m in self.members]))
        if own and (given := self.given(own)) is not None and place:
            fields.append(Field("context", "Gets the results of", "tools", given, required=False, choices=[(t, self.about(t)) for t in self.tasks[:place]]))
        if len(places) > 1:
            fields.append(Field("place", "When", "choice", [FIRST, *self.tasks][place], choices=places))
        return fields

    def given(self, own: str) -> list[str] | None:
        """The tasks whose results it gets: all before it when the code does not say. None when the code says it in another way."""
        value = option(self.call(own), "context")
        names = self.tasks[:self.tasks.index(own)] if value is None else names_in(value)
        return names if names is not None and set(names) <= set(self.tasks) else None

    def about(self, task: str) -> str:
        text = " ".join((text_in(option(self.call(task), "description")) or task).split())
        return f"Task {self.tasks.index(task) + 1}: {text if len(text) <= 60 else text[:59].rstrip() + '…'}"

    def shared(self) -> dict:
        """What CrewAI fills in where a text names it."""
        uses: dict[str, list[str]] = {self.word(): []}
        for kind, names in (("member", self.members), ("task", self.tasks)):
            for i, name in enumerate(names):
                for word in {w for k in self.call(name).keywords for n in ast.walk(k.value) if (t := text_in(n)) for w in PLACEHOLDER.findall(t)}:
                    uses.setdefault(word, []).append(f"{kind}-{i}")
        return {"fields": [{"at": f"state:{word}", "name": word, "type": "Text", "note": "Your message" if word == self.word() else "", "reads": reads, "writes": [],
                            "prompt": f"{{{word}}}", "code": ""} for word, reads in uses.items()], "unclear": []}

    def offers(self) -> Offers:
        found = Offers(file=self.source.path, state=self.shared())
        found.board = [Action("add_task", "Add task", self.task_fields()), Action("add_member", "Add member", self.member_fields())]
        if takers := [(m, self.title(m)) for m in self.members if can_take(self.call(m))]:
            found.board.append(Action("tool", "New tool", tool_fields(self.project, takers, "For")))
        for i, name in enumerate(self.members):
            found.nodes[f"member-{i}"] = [Action("change_member", "Change", shown(self.call(name), self.member_fields())), Action("remove_member", "Remove member")]
        for i, name in enumerate(self.tasks):
            fields = self.task_fields(name)
            texts = shown(self.call(name), [f for f in fields if f.type == "text"])
            found.nodes[f"task-{i}"] = [Action("change_task", "Change", [*texts, *(f for f in fields if f.type in ("choice", "tools"))]), Action("remove_task", "Remove task")]
        return found

    # ---------- doing it ----------

    def apply(self, action: str, at: str, values: dict) -> str:
        found = self.offers().of(action, at)
        values = filled(found, values)
        if action != "tool":
            self.check_words(values)
        self.want = list(self.members), list(self.tasks)
        kind, _, number = at.partition("-")
        name = (self.members if kind == "member" else self.tasks)[int(number)] if at else ""
        said = getattr(self, f"do_{action}")(name, values, list(found.fields))
        self.project.write(self.source.path, self.source.done())
        self.source = self.project.source(self.source.path)
        self.read()
        if (self.members, self.tasks) != self.want:
            raise FileProblem("The change did not come out right. Change it in the code", 422)
        self.check_order()
        word = f"{{{self.word()}}}" if self.agent.input else None
        if not any(word in t if word else PLACEHOLDER.search(t) for t in self.texts()):
            raise FileProblem(f"Write {word or '{message}'} in a task, where the person's message goes", 422)
        return said

    def check_words(self, values: dict) -> None:
        if option(self.scope.call, "before_kickoff_callbacks") is not None:
            return  # the crew's own code fills in others
        known = {self.word(), *(name for text in self.texts() for name in PLACEHOLDER.findall(text))}
        for value in values.values():
            for name in PLACEHOLDER.findall(value) if isinstance(value, str) else ():
                if name not in known:
                    raise FileProblem(f"Nothing fills in {{{name}}}. Write {{{self.word()}}} for the person's message, or leave the braces out", 422)

    def check_order(self) -> None:
        for i, name in enumerate(self.tasks):
            context = option(self.call(name), "context")
            for one in ast.walk(context) if context is not None else ():
                if isinstance(one, ast.Name) and one.id in self.tasks[i:]:
                    raise FileProblem(f"Task {i + 1} uses the result of task {self.tasks.index(one.id) + 1}, which must come before it", 422)

    def do_tool(self, at: str, values: dict, fields: list) -> str:
        call = self.call(values["owner"])
        name = new_tool(self.project, self.source, values, TOOL, self.scope.function or self.scope.of[self.members[0]][0])
        self.scope.set_names(call, "tools", [*(names_in(option(call, "tools")) or []), name])
        return ""

    def do_add_member(self, at: str, values: dict, fields: list) -> str:
        name = variable(values["role"], f"member_{len(self.members) + 1}", all_names(self.source))
        like = next((v for m in self.members if (v := option(self.call(m), "llm")) is not None), None)
        lines = [(key, literal(values[key])) for key in ("role", "goal", "backstory")]
        if like is not None:
            lines.append(("llm", self.source.of(like)))
        if values["tools"]:
            self.project.tools(self.source, values["tools"], TOOL)
            lines.append(("tools", f"[{', '.join(values['tools'])}]"))
        last = max((self.scope.of[m][0] for m in self.members), key=lambda s: s.lineno)
        self.source.add_after(last, written(name, self.source.of(self.call(self.members[0]).func), lines, self.scope.indent))
        self.want[0].append(name)
        self.scope.set_names(self.scope.call, "agents", self.want[0])
        return f"Give {' '.join(values['role'].split())} a task next"

    def do_change_member(self, name: str, values: dict, fields: list) -> str:
        fill(self.source, self.call(name), fields, values)
        if "tools" in values:
            set_tools(self.project, self.source, self.call(name), values["tools"], TOOL)
        return ""

    def do_remove_member(self, name: str, values: dict, fields: list) -> str:
        if len(self.members) == 1:
            raise FileProblem("A crew needs at least one member", 422)
        for i, task in enumerate(self.tasks, 1):
            who = option(self.call(task), "agent")
            if isinstance(who, ast.Name) and who.id == name:
                raise FileProblem(f"Task {i} is done by {self.title(name)}. Give it to another member first", 422)
        self.free(name, "agents")
        self.want[0].remove(name)
        self.scope.set_names(self.scope.call, "agents", self.want[0])
        self.source.drop(self.scope.of[name][0])
        return ""

    def free(self, name: str, listed: str) -> None:
        if other := self.scope.only_in(name, [option(self.scope.call, listed)]):
            raise FileProblem(f"Line {other.lineno} of {self.source.path} still uses {name}. Change that in the code first", 422)

    def put(self, name: str, place: str) -> None:
        order = [t for t in self.want[1] if t != name]
        order.insert(0 if place == FIRST else order.index(place) + 1, name)
        if order != self.tasks:
            self.scope.set_names(self.scope.call, "tasks", order)
        self.want[1][:] = order

    def do_add_task(self, at: str, values: dict, fields: list) -> str:
        name = variable(f"task_{len(self.tasks) + 1}", "task", all_names(self.source))
        lines = [("description", literal(values["description"])), ("expected_output", literal(values["expected_output"])), ("agent", values["member"]), *([("guardrail", literal(values["guardrail"]))] if values["guardrail"] else [])]
        last = max((self.scope.of[n][0] for n in [*self.members, *self.tasks]), key=lambda s: s.lineno)
        self.source.add_after(last, written(name, self.source.of(self.call(self.tasks[0]).func), lines, self.scope.indent))
        self.put(name, values["place"])
        return ""

    def do_change_task(self, name: str, values: dict, fields: list) -> str:
        fill(self.source, self.call(name), [f for f in fields if f.type == "text"], values)
        who = option(self.call(name), "agent")
        if "member" in values and who.id != values["member"]:
            if self.scope.of[values["member"]][0].lineno > self.scope.of[name][0].lineno:
                raise FileProblem(f"{self.title(values['member'])} is made further down in the code. Move it up there first", 422)
            self.source.replace(who, values["member"])
        if "context" in values and values["context"] != self.given(name):
            for one in values["context"]:
                if self.scope.of[one][0].lineno > self.scope.of[name][0].lineno:
                    raise FileProblem(f"Task {self.tasks.index(one) + 1} is made further down in the code. Move it up there first", 422)
            self.source.set_option(self.call(name), "context", f"[{', '.join(values['context'])}]")
        if "place" in values:
            self.put(name, values["place"])
        return ""

    def do_remove_task(self, name: str, values: dict, fields: list) -> str:
        if len(self.tasks) == 1:
            raise FileProblem("A crew needs at least one task", 422)
        for i, task in enumerate(self.tasks, 1):
            if task != name and any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(self.call(task))):
                raise FileProblem(f"Task {i} uses the result of this one. Change that in the code first", 422)
        self.free(name, "tasks")
        self.want[1].remove(name)
        self.scope.set_names(self.scope.call, "tasks", self.want[1])
        self.source.drop(self.scope.of[name][0])
        return ""
