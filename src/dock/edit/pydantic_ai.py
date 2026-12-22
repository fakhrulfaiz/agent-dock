"""The instructions and tools of a Pydantic AI agent."""

from __future__ import annotations

from dock.edit import Action, Field, Offers, Project, filled, tools_field
from dock.edit.calls import Scope, fill, set_tools, shown
from dock.edit.pieces import can_take, new_tool, tool_fields
from dock.edit.source import names_in, option, text_in
from dock.files import FileProblem


class Editor:
    def __init__(self, agent, project: Project) -> None:
        self.project = project
        module, _, entry = agent.entry.partition(":")
        path = project.module(module)
        if path is None:
            raise FileProblem(f"This agent can only be changed in the code: {module} is not a file of this agent", 422)
        self.source = project.source(path)
        self.scope = Scope(self.source, entry, "Agent")
        self.call = self.scope.call
        self.name = text_in(option(self.call, "name")) or entry

    def offers(self) -> Offers:
        fields = shown(self.call, [Field("instructions", "Instructions", "text"), tools_field()])
        change = [Action("change", "Change", fields)] if fields else []
        board = [Action("tool", "New tool", tool_fields(self.project, [(self.name, self.name)], "For"))] if can_take(self.call) else []
        return Offers(file=self.source.path, board=board, nodes={self.name: change, f"{self.name} tools": change})

    def apply(self, action: str, at: str, values: dict) -> str:
        found = self.offers().of(action, at)
        values = filled(found, values)
        if action == "tool":
            name = new_tool(self.project, self.source, values, "", self.scope.function or self.scope.statement)
            self.scope.set_names(self.call, "tools", [*(names_in(option(self.call, "tools")) or []), name])
        else:
            fill(self.source, self.call, list(found.fields), values)
        if "tools" in values:
            set_tools(self.project, self.source, self.call, values["tools"], "")
        self.project.write(self.source.path, self.source.done())
        self.project.source(self.source.path)
        return ""
