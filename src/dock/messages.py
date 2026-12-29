"""Checks what a program that is not ours sends, so that a mistake in it ends in one sentence about that mistake.

The messages are those of docs/design/contract.md, and for people in docs/any-language.md.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

STATES = ("running", "done", "failed", "waiting", "refused")
MAX_LINE = 500
# How the usual languages begin the line that says what went wrong.
WRONG = re.compile(r"^(?:Uncaught |Exception in thread \S+ |Traceback.*|\S*?: )?((?:[\w.$]*(?:Error|Exception)\b|error|panic|fatal error|fatal)(?:\[\w+\])?: .+)", re.MULTILINE)
PLACE = re.compile(r"(?:file://)?((?:[A-Za-z]:)?[\w./\\ @-]*?[\w-]+\.[A-Za-z]{1,5})(?::|\", line |\()(\d+)")


class BadMessage(ValueError):
    pass


def field(event: dict, name: str, kind: type | tuple, optional: bool = False):
    value = event.get(name)
    if value is None and optional:
        return None
    numbers = kind in (int, float)
    if not isinstance(value, (int, float) if kind is float else kind) or (numbers and (isinstance(value, bool) or not math.isfinite(value) or value < 0)):
        what = {str: "text", int: "a whole number", float: "a number", dict: "an object", list: "a list", bool: "true or false"}[kind]
        raise BadMessage(f"{event.get('type', 'a part of it')} needs {name} as {what}")
    return value


def parts(value: list, kind: str) -> list[dict]:
    if not all(isinstance(one, dict) for one in value):
        raise BadMessage(f"{kind} needs a list of objects")
    return value


def checked(event: dict) -> dict:
    """The event with everything the service counts on, or BadMessage."""
    kind = field(event, "type", str)
    if kind == "loaded":
        event = {"input": "message", "output": "the reply", "inputs": ["message"], "outputs": ["text"], "warnings": [], "abilities": [], **event}
        if not event.get("ok"):
            return {**event, "ok": False, "problem": line(field(event, "problem", str)), "where": place(event.get("where"))}
        for name in ("inputs", "outputs", "warnings", "abilities"):
            if not all(isinstance(one, str) for one in field(event, name, list)):
                raise BadMessage(f"loaded needs {name} as a list of texts")
        for name in ("input", "output"):
            field(event, name, str)
        return event
    if kind == "described":
        return {"type": kind, "view": {"graph": graph((field(event, "view", dict)).get("graph"))}} if "problem" not in event else {**event, "problem": line(field(event, "problem", str))}
    field(event, "run", str)
    if kind in ("step", "node"):
        field(event, "id", str)
        event = {"state": "running", "path": event["id"], **event}
        if event["state"] not in STATES:
            raise BadMessage(f"{kind} needs state as one of {', '.join(STATES)}")
        if kind == "step" or event["state"] == "running":
            field(event, "node", str)
            field(event, "path", str)
        for name in ("about", "parent", "got", "gave"):
            field(event, name, str, True)
        if not all(isinstance(one, str) for one in field(event, "tries", list, True) or []):
            raise BadMessage(f"{kind} needs tries as a list of texts")
        if (work := field(event, "work", dict, True)) is not None:
            event["work"] = work_of(work)
        return {**event, "state": "running"} if kind == "step" else event
    if kind in ("token", "thought"):
        field(event, "text", str)
    elif kind == "plan":
        for one in parts(field(event, "entries", list), kind):
            if not isinstance(one.get("text"), str) or one.get("state") not in ("pending", "running", "done"):
                raise BadMessage("plan needs entries with text, and state as pending, running or done")
    elif kind == "spent":
        cost, size = field(event, "cost", dict, True), field(event, "context", dict, True)
        if cost is not None:
            field(cost, "amount", float)
            field(cost, "currency", str)
        if size is not None:
            field(size, "used", int)
            field(size, "size", int)
    elif kind in ("call", "uncall"):
        field(event, "id", str)
        if kind == "call":
            field(event, "name", str)
            event = {"arguments": {}, **event}
    elif kind == "trace":  # what it says of itself, only for the page: see dock.tracing
        field(event, "id", str)
        for name in ("name", "kind", "parent", "state"):
            field(event, name, str, True)
        for name in ("got", "gave"):
            if not isinstance(event.get(name), str | list | None):
                raise BadMessage(f"trace needs {name} as a text or a list of messages")
    elif kind == "changed":  # in the state, for the page too
        field(event, "of", str, True)
        if not all(isinstance(one, str) for one in field(event, "after", list, True) or []):
            raise BadMessage("changed needs after as a list of steps")
        field(event, "set", dict, True)
        if not all(isinstance(one, list) for one in (field(event, "add", dict, True) or {}).values()):
            raise BadMessage("changed needs add with a list for each name")
    elif kind == "file":
        field(event, "path", str)
        for name in ("id", "name"):
            field(event, name, str, True)
    elif kind == "state":
        field(event, "values", dict)
    elif kind == "used":
        field(event, "id", str)
        for name, what in (("name", str), ("arguments", dict), ("result", str)):
            field(event, name, what, True)
        if "name" not in event and "result" not in event:
            raise BadMessage("used needs name when it starts, and result when it ends")
    elif kind == "interrupt":
        field(event, "question", str)
        event = {**event, "usage": usage(event)}
        if (ask := field(event, "ask", dict, True)) is not None:
            choices = [{"kind": "other", **one} for one in parts(field(ask, "choices", list), "ask")]
            if not all(isinstance(one.get("name"), str) and isinstance(one["kind"], str) for one in choices):
                raise BadMessage("ask needs choices with a name")
            event["ask"] = {"text": event["question"], "step": None, **ask, "choices": choices}
            field(event["ask"], "text", str)
            field(event["ask"], "step", str, True)
    elif kind == "done":
        event = {**event, "reply": field(event, "reply", str), "streamed": field(event, "streamed", str, True) or "", "usage": usage(event)}
    elif kind == "error":
        event = {**event, "message": line(field(event, "message", str)), "where": place(event.get("where"))}
    elif kind == "cancelled":
        event = {**event, "clean": event.get("clean") is True}
    else:
        raise BadMessage(f"there is no type {kind[:50]!r}")
    return event


def usage(event: dict) -> dict | None:
    found = field(event, "usage", dict, True)
    return found and {name: field(found, name, int, True) or 0 for name in ("input_tokens", "output_tokens", "cached_tokens")}


def work_of(work: dict) -> dict:
    changes = [{"new": False, "text": None, "added": 0, "removed": 0, "cut": 0, **one} for one in parts(field(work, "changes", list, True) or [], "work")]
    for one in changes:
        field(one, "path", str)
        field(one, "text", str, True)
        for name in ("added", "removed", "cut"):
            field(one, name, int)
    found = {name: field(work, name, kind, True) for name, kind in (("kind", str), ("command", str), ("output", str), ("output_cut", int), ("more", int))}
    return {name: value for name, value in {**found, "changes": changes}.items() if value}


def graph(value) -> dict:
    if not isinstance(value, dict):
        raise BadMessage("view needs a graph with nodes and edges")
    nodes, edges = parts(field(value, "nodes", list), "graph"), parts(field(value, "edges", list), "graph")
    found = []
    for node in nodes:
        field(node, "id", str)
        one = {"id": node["id"], "kind": node.get("kind", "function")}
        if one["kind"] not in ("start", "end", "function", "tools", "graph", "chain", "agent"):
            raise BadMessage("a node needs kind as start, end, function, tools, graph, chain or agent")
        one |= {name: text for name in ("title", "sub", "about", "file", "source") if (text := field(node, name, str, True))}
        if (number := field(node, "line", int, True)):
            one["line"] = number
        if node.get("graph") is not None:
            one["graph"] = graph(node["graph"])
        found.append(one)
    known = {node["id"] for node in found}
    for edge in edges:
        if edge.get("from") not in known or edge.get("to") not in known:
            raise BadMessage("an edge needs from and to, each the id of a node")
    return {"nodes": found, "edges": [
        {"from": e["from"], "to": e["to"], **({"conditional": True} if e.get("conditional") else {}), **({"label": label} if (label := field(e, "label", str, True)) else {})} for e in edges
    ]}


def line(text: str) -> str:
    return next((one.strip() for one in text.splitlines() if one.strip()), "Something went wrong")[:MAX_LINE]


def place(value) -> dict | None:
    if isinstance(value, dict) and isinstance(value.get("file"), str) and isinstance(value.get("line"), int):
        return {"file": value["file"], "line": max(1, value["line"])}
    return None


def explained(output: str, directory: Path) -> tuple[str | None, dict | None]:
    """What a program or a compiler complained about, and the line of the agent it names."""
    where, rest = None, ""
    root = directory.resolve()
    for found in PLACE.finditer(output):
        try:
            path = (root / found[1].strip()).resolve()
            if path.is_file() and path.is_relative_to(root) and not any(part.startswith(".") or part == "node_modules" for part in path.relative_to(root).parts):
                where = {"file": path.relative_to(root).as_posix(), "line": max(1, int(found[2]))}
                rest = re.sub(r"^[,\d]*\)?[:\d,\s-]*", "", output[found.end():].split("\n", 1)[0])
                break
        except (OSError, ValueError):
            continue
    wrong = WRONG.search(output)
    text = wrong[1] if wrong else rest
    return (line(text) if text.strip() else None), where
