"""Practice runs: an agent gets the answers of models and tools that were kept of a run, so nothing is asked, nothing costs, and no tool runs. See docs/tests.md.

The answers of a test are in a file beside it, which a person can change. What was asked is not in there, only marks of it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from dock import files, variables
from dock.agents import Agent
from dock.files import FileProblem

MOST_BYTES = 5_000_000
CUT = ("more characters", "(the rest was not kept)")
SAID = 200  # characters of the message that a model answered, for a person


def mark(text: str) -> str:
    """The same as in worker/_dock_practice.py."""
    return hashlib.sha256(" ".join(text.split())[:2000].encode()).hexdigest()[:12]


def answers_of(agent: Agent, steps: list[dict], calls: list[dict]) -> list[dict]:
    """The answers that a run got, in the order in which they were asked for. Raises FileProblem when it cannot be played again."""
    asked = [(one["started"], one) for one in calls if one["state"] in ("done", "failed") and one.get("gave") is not None]
    # Some frameworks have their tools as steps.
    asked += [(step["started"], {**step, "kind": "tool"}) for step in steps if str(step.get("path")).endswith(" tools") and step["state"] in ("done", "failed")]
    made = [(started, model(one) if one["kind"] == "model" else tool(one)) for started, one in asked]
    # Windows can give several the same time: first the model that asked for a tool, then the tool, then the model that heard of it.
    turn = lambda one: 1 if one["kind"] == "tool" else 0 if one["gave"].get("calls") else 2
    found = [one for _, one in sorted(made, key=lambda pair: (pair[0], turn(pair[1])))]
    # Those of tools alone are from a run whose model was not listened to. Only a function may have none.
    if not found or agent.framework != "python" and all(one["kind"] == "tool" for one in found):
        raise FileProblem("Nothing was kept of what models and tools answered in this run, so there is nothing to practice with")
    return found


def possible(agent: Agent, steps: list[dict], calls: list[dict]) -> bool:
    try:
        return bool(agent.kind.code and lacks(agent) is None and answers_of(agent, steps, calls))
    except FileProblem:
        return False


def model(one: dict) -> dict:
    gave = one["gave"] if isinstance(one["gave"], list) else [{"text": one["gave"]}]
    text = "\n".join(part["text"] for part in gave if part.get("text"))
    if text.endswith(CUT):
        raise FileProblem("An answer of the model was too long to be kept whole, so this run cannot be played again")
    got = [part for part in one.get("got") or () if isinstance(part, dict) and "skipped" not in part]
    said = got[-1]["text"] if got else ""
    return {"kind": "model", "name": one["name"], "after": said if len(said) <= SAID else f"{said[:SAID]}…",
            "gave": {"text": text, **({"calls": calls} if (calls := [call for part in gave for call in part.get("calls") or ()]) else {})},
            **({"failed": True} if one["state"] == "failed" else {}), **({"usage": one["usage"]} if one.get("usage") else {}),
            "like": [mark(part["text"] or json.dumps(part.get("calls") or "", sort_keys=True, ensure_ascii=False)) for part in got]}


def tool(one: dict) -> dict:
    return {"kind": "tool", "name": one["name"], **({"got": one["got"]} if one.get("got") else {}), "gave": str(one.get("gave") or "").removeprefix("Error: ") if one["state"] == "failed" else str(one.get("gave") or ""),
            **({"failed": True} if one["state"] == "failed" else {}), **({"json": True} if one.get("json") else {})}


def checked(answers) -> list[dict]:
    """As a person may have changed them."""
    if not isinstance(answers, list) or not answers:
        raise FileProblem("answers is a list of what models and tools answer")
    for one in answers:
        if not isinstance(one, dict) or one.get("kind") not in ("model", "tool") or not isinstance(one.get("name"), str) or not isinstance(one.get("failed", False), bool):
            raise FileProblem("An answer has kind, which is model or tool, name and gave, and may have failed")
        gave = one.get("gave")
        if one["kind"] == "tool" and not isinstance(gave, str):
            raise FileProblem(f"gave of the tool {one['name']} is text")
        calls = gave.get("calls") or [] if one["kind"] == "model" and isinstance(gave, dict) and isinstance(gave.get("text", ""), str) else None if one["kind"] == "model" else []
        if not isinstance(calls, list) or not all(isinstance(call, dict) and isinstance(call.get("name"), str) for call in calls):
            raise FileProblem("gave of a model has text, and may have calls: the name and arguments of each tool it wants")
        if not isinstance(like := one.get("like", []), list) or not all(isinstance(part, str) for part in like):
            raise FileProblem("like of an answer is a list that agent-dock writes itself")
    return answers


def written(answers: list[dict]) -> bytes:
    data = (json.dumps({"answers": answers}, ensure_ascii=False, indent=1) + "\n").encode()
    if len(data) > MOST_BYTES:
        raise FileProblem("The answers of this run are too large to be kept with a test")
    return data


def read(directory: Path, path: str) -> list[dict]:
    *folders, name = files.parts_of(path)
    try:
        with files.folder(files.place_of(directory, path.split("/")[0]), folders) as place, place.open(name) as opened:
            data = opened.read(MOST_BYTES + 1)
        return checked(json.loads(data)["answers"])
    except FileProblem as problem:
        raise FileProblem(f"There is no file {path}" if problem.status == 404 else f"{path}: {problem}", problem.status) from None
    except (ValueError, KeyError, TypeError):
        raise FileProblem(f"{path} is not a file with answers for a practice run") from None


def write(directory: Path, path: str, answers: list[dict]) -> None:
    *folders, name = files.parts_of(path)
    with files.folder(directory, folders) as place, place.open(name) as opened:
        before = files.version_of(opened.read())
    files.write(directory, path, written(answers).decode(), before)


def lacks(agent: Agent) -> str | None:
    """Why it cannot practice. Keys are not needed, but what it starts itself on this computer is, such as a database."""
    if agent.kind.command is not None:
        return f"{agent.name} cannot practice: this kind of agent asks its model itself, where nobody can answer in its place"
    if agent.in_sandbox:
        return f"{agent.name} cannot practice while it works in a sandbox"
    given = {name for need in agent.requires.values() for name in need.gives}
    missing = [name for name in agent.missing() if name in given]
    return f"{agent.name} needs {', '.join(missing)}" if missing else None


def environment(agent: Agent, env: dict[str, str]) -> dict[str, str]:
    """The variables with made-up keys, so that nothing can be reached with the real ones."""
    given = {name for need in agent.requires.values() for name in need.gives}  # by a program that agent-dock runs on this computer
    changed = {}
    for name in agent.env:
        value = env.get(name)
        if value is None:
            if name not in agent.without():
                changed[name] = variables.stand_in(name)
        elif name not in given and variables.is_secret(name) and not variables.plain_address(name, value) and not at_home(value):
            changed[name] = f"{value.split('://')[0]}://practice.invalid/practice" if "://" in value else "sk-practice"
    if agent.connection:
        changed[agent.connection.variable] = "sk-practice"
    if agent.swap:
        changed |= dict.fromkeys(agent.swap.held, "sk-practice")
    return env | changed


def at_home(value: str) -> bool:
    """An address on this computer, such as that of a database."""
    host = urlsplit(value).hostname if "://" in value else None
    return bool(host) and (host == "localhost" or host.startswith("127."))
