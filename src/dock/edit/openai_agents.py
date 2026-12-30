"""The agents of the OpenAI Agents SDK that hand over to each other: add, change and remove them, with their instructions and tools."""

from __future__ import annotations

from dock.edit import Field, adk, tools_field
from dock.files import FileProblem

TOOL = "from agents.decorators import tool"


class Editor(adk.Editor):
    MODELS, FLOWS = ("Agent",), ()
    LIST, INSTRUCTIONS, ABOUT, TOOL = "handoffs", "instructions", "handoff_description", TOOL
    WRAPS = None
    SHARED = True  # two agents may hand over to the same one

    def fields(self) -> list[Field]:
        return [Field(self.INSTRUCTIONS, "Instructions", "text"),
                Field(self.ABOUT, "Description", note="Other agents read it to know when to hand over", required=False), tools_field()]

    def shared(self) -> None:
        return None

    def above(self, name: str) -> list[str]:
        """The agents that hand over to this one."""
        return [n for n, call in self.calls.items() if self.names[name] in (self.scope.listed(call, self.LIST) or ())]

    def line_fields(self, name: str) -> list[Field]:
        open_ = [n for n, call in self.calls.items() if self.scope.listed(call, self.LIST) is not None and n not in self.below(name)]
        can = [n for n in self.calls if self.names[n] and name not in self.below(n)]
        now = [self.named(one) for one in self.scope.listed(self.calls[name], self.LIST) or ()]
        fields = [Field("from", "Handed over to by", "tools", self.above(name), choices=[(n, n) for n in open_])]
        if can and self.scope.listed(self.calls[name], self.LIST) is not None:
            fields.append(Field("to", "Hands over to", "tools", now, required=False, choices=[(n, n) for n in can]))
        return fields

    def do_lines(self, name: str, values: dict, fields: list) -> None:
        for above in self.calls:
            self.hand(above, name, above in values["from"])
        for below in dict(fields[1].choices) if len(fields) > 1 else ():
            self.hand(name, below, below in values["to"])
        if lost := self.want - set(self.names):
            raise FileProblem(f"Nobody would hand over to {', '.join(sorted(lost))} any more", 422)

    def hand(self, above: str, below: str, yes: bool) -> None:
        """Lets one agent hand over to another, or no longer. One change at a time, as each can move what the next one uses."""
        if above not in self.calls or below not in self.calls:
            return
        own, now = self.names[below], self.scope.listed(self.calls[above], self.LIST) or []
        if (own in now) == yes:
            return
        if yes:
            self.bring_up([own], self.statement(above))
        self.scope.set_names(self.calls[above], self.LIST, [*now, own] if yes else [one for one in now if one != own])
        self.renew()
