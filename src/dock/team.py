"""Agents that use other agents: `agents` in agent.yaml. See docs/design/tools.md.

For the agent that asks, each is a tool, on the same path as the tools of MCP servers. So every kind and every language can do it. The agent that is asked
gets an ordinary message in a conversation of its own, with its own keys, limits and tools.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from dock import forms
from dock.servers import Server, ServerProblem, Tool, name_for

log = logging.getLogger("dock")

ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
TEAM = Server("agents")  # stands where the MCP server of a tool would be
MAX_MATES = 20
DEEPEST = 5  # agents that wait for each other
CHAIN, CALLER = "dock_chain", "dock_caller"  # in the state of a call inside the service; a client cannot set it
ATTENDED = "dock_attended"  # the same: whether a person waits at the other end of the chain
TEXT = {"type": "object", "properties": {"message": {"type": "string", "description": "All that it has to know. It sees nothing of this conversation"},
                                         "files": {"type": "array", "items": {"type": "string"}, "description": "Names of files of this conversation that it gets too"}}, "required": ["message"]}


@dataclass(frozen=True)
class Mate:
    """One entry of `agents` in agent.yaml."""

    id: str
    ask: bool = False  # a person is asked each time
    about: str = ""  # for the model: when to ask it; else its own description


def read(value, own: str) -> list[Mate]:
    """`agents` of agent.yaml. Raises ValueError with one sentence."""
    if value is None:
        return []
    if isinstance(value, list):
        value = {key if isinstance(key, str) else "": None for key in value}
    if not isinstance(value, dict) or len(value) > MAX_MATES:
        raise ValueError(f"agents in agent.yaml must be a list of at most {MAX_MATES} agents")
    return [mate(key, about or {}, own) for key, about in value.items()]


def mate(key, about, own: str) -> Mate:
    if not isinstance(key, str) or not ID.fullmatch(key):
        raise ValueError(f"'{str(key)[:60]}' under agents in agent.yaml is no id of an agent. The id is the name of its folder")
    if key == own:
        raise ValueError("An agent cannot ask itself. Remove it from agents in agent.yaml")
    if not isinstance(about, dict):
        raise ValueError(f"{key} under agents in agent.yaml can have ask and about")
    if unknown := set(map(str, about)) - {"ask", "about"}:
        raise ValueError(f"{key} under agents in agent.yaml has the unknown setting '{sorted(unknown)[0][:50]}'")
    if not isinstance(about.get("ask"), bool | None):
        raise ValueError(f"ask of {key} under agents in agent.yaml must be true or false")
    if not isinstance(about.get("about"), str | None):
        raise ValueError(f"about of {key} under agents in agent.yaml must be text")
    return Mate(key, bool(about.get("ask")), about.get("about") or "")


def identity(agent) -> str:
    """Of the saved agent, for a copy of it too."""
    return agent.counted_as or agent.id


def tools_for(agent, load: Callable) -> tuple[dict[str, Tool], list[str]]:
    """The tools with which it asks others, and what is in agent.yaml but no longer there. Raises when agents would wait for each other."""
    me, found, gone = identity(agent), {}, []
    for listed in agent.agents:
        other = load(listed.id)
        if other is None:
            gone.append(f"There is no agent {listed.id}")
            continue
        if reaches(listed.id, me, load):
            raise ServerProblem(f"{agent.name} and {other.name} cannot ask each other, as they could wait for each other for ever. Remove one of them from agents in agent.yaml")
        name = name_for("ask", listed.id)
        about = listed.about or other.description
        found[name] = Tool(name, TEAM, listed.id, f"Asks the agent {other.name}{': ' + about if about else ''}", other.takes or TEXT, listed.ask)
    return found, gone


def reaches(start: str, goal: str, load: Callable) -> bool:
    seen, open_ = set(), [start]
    while open_:
        if (key := open_.pop()) == goal:
            return True
        if key not in seen:
            seen.add(key)
            found = load(key)
            open_ += [listed.id for listed in found.agents] if found else []
    return False


def message_of(other, arguments: dict) -> str:
    """What the other agent gets. Raises ValueError with one sentence."""
    if other.takes:
        if problem := forms.wrong(other.takes, arguments):
            raise ValueError(f"The message to {other.name} does not fit: {problem}")
        return json.dumps(arguments, ensure_ascii=False)
    text = arguments.get("message")
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"The message to {other.name} must be a text that is not empty")
    return text


def files_of(other, event: dict, known: list[dict]) -> list[dict]:
    """The files that go with a message to another agent: the latest of each name. Raises ValueError with one sentence."""
    names = event.get("files") or (event["arguments"].get("files") if not other.takes else None) or []
    if not isinstance(names, list):
        raise ValueError("files must be a list of names")
    latest = {file["name"]: file for file in known}
    if unknown := [name for name in names if not isinstance(name, str) or name not in latest]:
        raise ValueError(f"There is no file {unknown[0]} in this conversation")
    return [latest[name] for name in names]


def with_given(other, output: str, given: list[dict]) -> str:
    """The reply of another agent, and what the person gets of it. One that returns an object keeps to that."""
    return output if not given or other.returns else f"{output}\n\nThe person also gets these files: {', '.join(file['name'] for file in given)}".lstrip()


@dataclass
class Below:
    """What one call has started: a conversation with another agent."""

    agent: str
    conversation: str


class Team:
    """Asks other agents, through the same handler as everybody who sends them a message."""

    def __init__(self, load: Callable, host: Callable, ways) -> None:
        self.load, self.host, self.ways = load, host, ways

    async def ask(self, below: Below, text: str, chain: tuple[str, ...], caller: dict, files: list[dict] = (), attended: bool = False) -> dict:
        """One message to another agent. The end has `state`, and then `output`, `question` with `choices`, or `problem`. `given` has the files it gave."""
        other = self.load(below.agent)
        if other is None:
            return {"state": "failed", "problem": f"There is no agent {below.agent}"}
        if below.agent in chain or len(chain) >= DEEPEST:
            return {"state": "failed", "problem": f"{other.name} was not asked: {'it waits for this answer itself' if below.agent in chain else f'{DEEPEST} agents wait for each other already'}"}
        entry = await self.host(other)
        try:
            files = [{**file, "data": await asyncio.to_thread(file["path"].read_bytes)} for file in files]
        except OSError:
            return {"state": "failed", "problem": "a file for it is no longer there"}
        talk = self.ways.talk(other, entry, below.conversation, str(uuid.uuid4()), text, None, inside={CHAIN: chain, CALLER: caller, ATTENDED: attended}, files=files)
        end = await talk.end()
        found = self.ways.outcome(other, end, talk)
        found["given"] = []
        for one in [event["file"] for event in talk.events if event["type"] == "file"]:
            if (kept := entry.ledger.file(one["run"], one["id"])) and kept[1].is_file():
                found["given"].append({"name": one["name"], "type": one["type"], "data": await asyncio.to_thread(kept[1].read_bytes)})
        return {**found, "name": other.name}

    async def stop(self, below: Below) -> None:
        """Ends what a call has started, and waits until it has ended."""
        other = self.load(below.agent)
        if other is None:
            return
        entry = await self.host(other)
        going = lambda: any(key[:2] == (below.agent, below.conversation) for key in self.ways.talks)  # noqa: E731
        while not await self.ways.stopped(entry, below.conversation) and going():
            await asyncio.sleep(0.02)  # the message is on its way and has no run yet
