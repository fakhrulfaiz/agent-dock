"""What a web page gets from an agent over AG-UI beside the reply, and what it does for it: `shows`, `page_state` and `page_tools` in agent.yaml. See docs/design/ways.md.

Nothing of the state and of tools leaves unless agent.yaml names it here. A tool of the page stands on the same path as the tools of MCP servers, so every
kind and language can use it: the run waits in its process, as for a question, until the page sends what came of it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from dock import forms
from dock.servers import Server, Tool

PAGE = Server("page")  # stands where the MCP server of a tool would be
OFFERS = "dock_page"  # in the state of a call inside the service: which tools the page has, and whether its last one failed; a client cannot set it
NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
MOST = 50
MAX_ABOUT = 20_000  # characters of what a page says about itself
NOTHING = {"type": "object", "properties": {}}


@dataclass(frozen=True)
class Shows:
    """`shows` in agent.yaml: names of fields of the state, and of tools whose arguments and answers a page may see. And whether it sees what a model thinks."""

    state: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    reasoning: bool = False

    def for_process(self) -> dict:
        return {"shows": {"state": list(self.state), "tools": list(self.tools)}} if self.state or self.tools else {}


def read(value) -> Shows:
    """`shows` of agent.yaml. Raises ValueError with one sentence."""
    if value is None:
        return Shows()
    if not isinstance(value, dict) or set(map(str, value)) - {"state", "tools", "reasoning"}:
        raise ValueError("shows in agent.yaml can have state, tools and reasoning")
    if not isinstance(value.get("reasoning"), bool | None):
        raise ValueError("reasoning under shows in agent.yaml must be true or false")
    for name, listed in value.items():
        if name != "reasoning" and listed is not None and (not isinstance(listed, list) or len(listed) > MOST or not all(isinstance(one, str) and one for one in listed)):
            raise ValueError(f"{name} under shows in agent.yaml must be a list of names")
    return Shows(*(tuple(dict.fromkeys(value.get(name) or ())) for name in ("state", "tools")), bool(value.get("reasoning")))


def misfit(schema: dict, name: str, value) -> str | None:
    """Why a field of the state cannot have this value, by what `page_state` in agent.yaml says."""
    return forms.wrong({**schema, "required": []}, {name: value})


def from_page(agent, state) -> dict:
    """The fields of the state that a page may set, out of all it sends. A page sends back whatever it was shown, so a field that is still empty is no mistake.
    Raises ValueError with one sentence."""
    found = {}
    for name in forms.names(agent.page_state) if isinstance(state, dict) else ():
        if name not in state:
            continue
        if problem := misfit(agent.page_state, name, state[name]):
            if state[name] is None:
                continue
            raise ValueError(f"The page sent a value that does not fit: {problem}")
        found[name] = state[name]
    return found


def to_page(agent, values: dict) -> dict:
    """Without a value that the page could not send back, as each of its messages would fail then."""
    schema = agent.page_state or {"properties": {}}
    return {name: value for name, value in values.items() if value is None or name not in schema["properties"] or not misfit(schema, name, value)}


def read_tools(value) -> dict[str, Tool]:
    """`page_tools` of agent.yaml. Raises ValueError with one sentence."""
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > MOST:
        raise ValueError("page_tools in agent.yaml must be a list of tools by name")
    return {name: one(name, about) for name, about in value.items()}


def one(name, about) -> Tool:
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("The name of a tool of the page has only letters, numbers, - and _")
    about = about if isinstance(about, dict) else {}
    if unknown := set(map(str, about)) - {"about", "takes"}:
        raise ValueError(f"The page tool {name} has the unknown setting '{sorted(unknown)[0][:50]}'")
    if not isinstance(about.get("about"), str) or not about["about"].strip():
        raise ValueError(f"The page tool {name} needs about, which tells the model when to use it")
    return Tool(name, PAGE, name, about["about"], forms.read(about.get("takes"), f"takes of the page tool {name}") or NOTHING, False)


def about(context) -> str:
    """What a page says about itself, for the end of a message."""
    lines = []
    for part in context if isinstance(context, list) else ():
        if isinstance(part, dict) and (value := part.get("value")) not in (None, "", [], {}):
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            what = part.get("description")
            lines.append(f"- {what}: {text}" if isinstance(what, str) and what else f"- {text}")
    text = "\n".join(lines)
    if len(text) > MAX_ABOUT:
        text = f"{text[:MAX_ABOUT]}\n(The rest was left out, as it is too long)"
    return f"\n\nThe page shows:\n{text}" if text else ""
