"""Things that are written as one call with named values, such as Agent(role="…", tools=[…]): members, tasks, agents."""

from __future__ import annotations

import ast
import keyword
import re
from dataclasses import replace

from dock import starters
from dock.edit import Field, Project
from dock.edit.source import Source, called, names_in, option, text_in
from dock.files import FileProblem
from dock.starters import literal


def shown(call: ast.Call, fields: list[Field]) -> list[Field]:
    """The fields with what the code says now. What it works out by itself is left out."""
    found = []
    for one in fields:
        value = option(call, one.name)
        if one.type == "tools":
            listed = [] if value is None else names_in(value)
            if listed is None:  # made by other code; the names of ready ones would be a guess
                continue
            found.append(replace(one, value=[t for t in starters.TOOLS if t in listed]))
        elif value is None:
            found.append(one)
        elif (text := text_in(value)) is not None:
            found.append(replace(one, value=text.strip()))
    return found


def fill(source: Source, call: ast.Call, fields: list[Field], values: dict) -> None:
    """Writes changed texts into the call. Those that are the same stay as they were written."""
    for one in fields:
        if one.name not in values or one.type == "tools" or values[one.name] == one.value:
            continue
        if values[one.name]:
            source.set_option(call, one.name, literal(values[one.name]))
        else:
            source.drop_option(call, one.name)


def set_tools(project: Project, source: Source, call: ast.Call, chosen: list[str], decorator: str) -> None:
    """Gives a call these ready tools, beside the author's own."""
    value = option(call, "tools")
    listed = [] if value is None else names_in(value)
    if listed is None:
        return
    new = [t for t in listed if t not in starters.TOOLS or t in chosen] + [t for t in chosen if t not in listed]
    if new == listed:
        return
    project.tools(source, [t for t in chosen if t not in listed], decorator)
    if value is None:
        source.set_option(call, "tools", f"[{', '.join(new)}]")
    elif new:
        source.set_list(value, new)
    else:
        source.drop_option(call, "tools")


def variable(text: str, fallback: str, taken: set[str]) -> str:
    name = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:30].strip("_")
    if not name.isidentifier() or keyword.iskeyword(name) or keyword.issoftkeyword(name):
        name = fallback
    unique, number = name, 2
    while unique in taken:
        unique, number = f"{name}_{number}", number + 1
    taken.add(unique)
    return unique


def written(name: str, what: str, values: list[tuple[str, str]], indent: str) -> str:
    """`name = What(…)`, one value on each line."""
    inside = "".join(f"{indent}    {key}={value},\n" for key, value in values)
    return f"{indent}{name} = {what}(\n{inside}{indent})\n"


def all_names(source: Source) -> set[str]:
    return {n.id for n in ast.walk(source.tree) if isinstance(n, ast.Name)} | source.bound() | {
        a.arg for a in ast.walk(source.tree) if isinstance(a, ast.arg)}


class Scope:
    """The lines a thing is built in: a function, or the file itself."""

    def __init__(self, source: Source, name: str, made: str) -> None:
        """Finds the one call of `made` behind `name`: `name = Made(…)`, or a function that returns it."""
        self.source = source
        function = next((n for n in source.tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name), None)
        self.body = function.body if function else source.tree.body
        self.function = function
        self.of: dict[str, tuple[ast.stmt, ast.Call]] = {}
        twice = set()
        for statement in self.body:
            if isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name):
                key = statement.targets[0].id
                if key in self.of:
                    twice.add(key)
                if isinstance(statement.value, ast.Call):
                    self.of[key] = (statement, statement.value)
        for key in twice:
            self.of.pop(key, None)
        self.statement = self.call = None
        if function:
            returned = [s for s in self.body if isinstance(s, ast.Return)]
            value = returned[0].value if len(returned) == 1 else None
            if isinstance(value, ast.Name) and value.id in self.of:
                self.statement, self.call = self.of[value.id]
            elif isinstance(value, ast.Call):
                self.statement, self.call = returned[0], value
        elif name in self.of:
            self.statement, self.call = self.of[name]
        if self.call is None or called(self.call) not in made.split():
            raise FileProblem(f"This is built in a way that can only be changed in the code: {source.path} does not make {name} in one "
                              f"plain {made.split()[0]}(…)", 422)
        self.indent = " " * self.statement.col_offset

    def listed(self, call: ast.Call, name: str) -> list[str] | None:
        """The names in a list of the call, when every one is made by a plain call here."""
        value = option(call, name)
        names = [] if value is None else names_in(value)
        return names if names is not None and all(n in self.of for n in names) else None

    def set_names(self, call: ast.Call, name: str, names: list[str]) -> None:
        value = option(call, name)
        if value is None:
            self.source.set_option(call, name, f"[{', '.join(names)}]")
        elif names:
            self.source.set_list(value, names)
        else:
            self.source.drop_option(call, name)

    def only_in(self, name: str, lists: list[ast.AST | None]) -> ast.Name | None:
        """Another place that uses the name, beside where it is made and these lists."""
        known = {id(n) for one in lists if one is not None for n in ast.walk(one)}
        inside = self.function or self.source.tree
        return next((n for n in ast.walk(inside) if isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load) and id(n) not in known), None)
