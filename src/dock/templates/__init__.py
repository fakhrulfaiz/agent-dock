"""Templates: the folders beside this file. Each is an ordinary agent with a `template.yaml` for the form, and its own `tests.yaml`.

A new agent gets the folder's files, with what the person filled in written over the constants of the code they belong to.
See docs/design/templates.md.
"""

from __future__ import annotations

import ast
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yaml

from dock import starters
from dock.files import FileProblem

FOLDER = Path(__file__).parent


@dataclass(frozen=True)
class Code:
    """What a kind with templates knows about writing their code."""

    # The import line, the function `chat_model(name)` and the package, for the model part of the form.
    model: Callable[[starters.Model], tuple[str, str, str]]
    packages: frozenset[str]  # of models: those a template has give way to the chosen one
    tool: str  # the import of `tool`, for tools.py


@dataclass(frozen=True)
class Template:
    id: str  # the name of its folder
    name: str
    architecture: str  # by its usual name
    kind: str
    about: str
    order: int  # its place among the architectures, from simple to complex
    tools: tuple[str, ...] | None  # ticked at first; None when it takes no tools
    prompt: str  # what the form begins with
    picture: tuple[tuple[str, str], ...]  # the lines of its graph, from `start` to `end`
    fields: tuple[dict, ...]  # `name` (of the constant), `label`, `type` ("text" or "number"), `value`, and `least`, `most` of a number


def constants(source: str) -> dict[str, ast.Assign]:
    return {
        node.targets[0].id: node for node in ast.parse(source).body
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
    }


def load(folder: Path) -> Template:
    about = yaml.safe_load((folder / "template.yaml").read_text(encoding="utf-8"))
    found = {}
    for file in folder.glob("*.py"):
        found |= constants(file.read_text(encoding="utf-8"))
    fields = []
    for name, field in about.get("fields", {}).items():
        value = ast.literal_eval(found[name].value)
        fields.append({"name": name, **field, "type": "number" if isinstance(value, int) else "text", "value": value})
    tools = about.get("tools")
    prompt = ast.literal_eval(found["PROMPT"].value)
    picture = tuple(dict.fromkeys(pair for path in about["picture"] for pair in zip(path.split(), path.split()[1:])))
    return Template(folder.name, about["name"], about["architecture"], about["kind"], about["about"], about["order"], None if tools is None else tuple(tools), prompt, picture, tuple(fields))


def every() -> list[Template]:
    return sorted((load(one.parent) for one in FOLDER.glob("*/template.yaml")), key=lambda one: (one.order, one.id))


def filled(template: Template, data: dict) -> dict[str, str]:
    """The constants to write, as source, from the `fields` of the form. What it leaves out stays as the code has it."""
    given = data.get("fields") or {}
    if not isinstance(given, dict) or set(given) - {f["name"] for f in template.fields}:
        raise FileProblem("This template has no such field")
    found = {}
    for field in template.fields:
        name, label = field["name"], field["label"]
        if name not in given:
            continue
        if field["type"] == "number":
            value, least, most = given[name], field["least"], field["most"]
            if not isinstance(value, int) or isinstance(value, bool) or not least <= value <= most:
                raise FileProblem(f"{label} is a number from {least} to {most}")
            found[name] = str(value)
        else:
            found[name] = starters.literal(starters.text_field(given, name, label))
    return found


def rewritten(source: str, changes: list[tuple[ast.stmt, str]]) -> str:
    """The source with whole statements replaced. A comment after a one-line statement stays."""
    lines = source.split("\n")
    for node, new in sorted(changes, key=lambda one: one[0].lineno, reverse=True):
        rest = lines[node.end_lineno - 1].encode()[node.end_col_offset:].decode()
        lines[node.lineno - 1:node.end_lineno] = (new + rest).split("\n") if new or rest else []
    return "\n".join(lines)


def make(template: Template, code: Code, agent_id: str, data: dict) -> dict[str, str]:
    folder = FOLDER / template.id
    files = {p.name: p.read_text(encoding="utf-8") for p in folder.iterdir() if p.is_file() and p.name not in ("template.yaml", "uv.lock")}
    about = yaml.safe_load(files.pop("agent.yaml"))
    if not data.get("provider") and not data.get("model"):  # `dock new` and MCP fill in nothing
        model, key = starters.FIRST_MODELS[starters.USUAL[0]]
        data = {**data, "model": model, "key": key}
    model = starters.Model(data)
    imports, function, package = code.model(model)
    values = filled(template, data)
    if prompt := starters.text_field(data, "prompt", "Prompt", required=False):  # under the same name in every form
        values["PROMPT"] = starters.literal(prompt)
    values["MODEL"] = starters.literal(model.name)
    tools = []
    if template.tools is not None:
        tools = starters.tools_field(data if "tools" in data else {"tools": list(template.tools)})
        values["TOOLS"] = f"[{', '.join(tools)}]"

    for name, source in files.items():
        if not name.endswith(".py"):
            continue
        changes = [(node, f"{constant} = {values[constant]}") for constant, node in constants(source).items() if constant in values]
        body = ast.parse(source).body
        changes += [(node, function) for node in body if isinstance(node, ast.FunctionDef) and node.name == "chat_model"]
        if any(isinstance(node, ast.FunctionDef) and node.name == "chat_model" for node in body):
            for node in body:  # the class of the model that the template comes with, and `os` when no key is read
                if isinstance(node, ast.ImportFrom) and node.module.startswith("langchain_") and node.module != "langchain_core" and not node.module.startswith("langchain_core."):
                    changes.append((node, imports))
                if not model.key and isinstance(node, ast.Import) and [a.name for a in node.names] == ["os"]:
                    changes.append((node, ""))
        if tools and "TOOLS" in constants(source):
            last = [node for node in body if isinstance(node, (ast.Import, ast.ImportFrom))][-1]
            changes.append((last, f"{ast.get_source_segment(source, last)}\nfrom tools import {', '.join(tools)}"))
        files[name] = rewritten(source, changes).lstrip("\n")

    listed = tomllib.loads(files["pyproject.toml"])["project"]["dependencies"]
    packages = [one for one in listed if one not in code.packages]
    files["pyproject.toml"] = starters.project(agent_id, [package, *packages, *([starters.TIME_ZONES] if "current_time" in tools else [])])
    if tools:
        files["tools.py"] = starters.tools_file(tools, code.tool)
    about["description"] = data.get("description") or about.get("description", "")
    about |= {"model": model.name, "env": [model.key] if model.key else None}
    files["agent.yaml"] = starters.about({**data, "description": about.pop("description")}, **{k: v for k, v in about.items() if k != "name"})
    return files
