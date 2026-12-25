"""agent-dock as an add-on of Agentry: every agent is a step for workflows. See docs/connect-to-agentry.md.

The contract is Agentry's (docs/add-ons.md there): what there is, running one step, waiting for one, and stopping one. A step is a message in a conversation of its own, on the same
path as the plain JSON call, so repeated requests, waiting and tokens of apps work as they do there.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from importlib.metadata import version

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from dock import attachments, forms
from dock.agents import Agent, list_agents, load_agent
from dock.config import Settings
from dock.kinds import KINDS
from dock.ways import Ways, Wrong, base

SOON = 20  # seconds an answer may take before the caller waits for it with further requests
LONGEST = 60
RUN, ANSWER = "run-", "answer"
NAME = re.compile(r"[a-z][a-z0-9_-]{0,63}")
REQUEST = re.compile(r"[\w.-]{1,200}")
FIELD = re.compile(r"[A-Za-z_][\w-]{0,63}")
STEP = "step-"  # conversations of steps begin with it
WAYS = [{"name": "answered", "title": "Answered"}, {"name": "asks", "title": "Asks something"}]
TYPES = {"text": "long_text", "number": "number", "whole number": "number", "yes or no": "yes_no", "choice": "choice", "list": "long_text", "object": "long_text", "json": "long_text"}


def field(one: dict) -> dict:
    """A field that an agent `takes`, as Agentry draws it."""
    made = {"name": one["name"], "label": one["name"].replace("_", " ").capitalize(), "type": TYPES[one["kind"]], "required": not one["optional"]}
    if one["kind"] == "choice":
        made["choices"] = [{"value": str(choice), "label": str(choice)} for choice in one["choices"]]
    if one["kind"] in ("list", "object", "json"):
        made["placeholder"] = "[]" if one["kind"] == "list" else "{}"
    return made | ({"help": one["note"]} if one["note"] else {})


def value(one: dict, given):
    """What was written into a field, as the agent takes it."""
    if one["kind"] == "choice":
        return next((choice for choice in one["choices"] if str(choice) == str(given)), given)
    if not isinstance(given, str):
        return str(given) if one["kind"] == "text" else given
    try:
        if one["kind"] in ("number", "whole number"):
            return int(given) if re.fullmatch(r"\s*-?\d+\s*", given) else float(given)
        if one["kind"] == "yes or no":
            return {"true": True, "yes": True, "false": False, "no": False}[given.strip().lower()]
        return given if one["kind"] == "text" else json.loads(given)
    except (ValueError, KeyError):
        raise Wrong(f"{one['name']} must be {'JSON' if one['kind'] in ('list', 'object', 'json') else one['kind']}") from None


def step(agent: Agent) -> dict:
    offered = attachments.offer(agent)
    fields = [field(one) for one in forms.fields(agent.takes)] or [{"name": "message", "label": "Message", "type": "long_text", "required": True}]
    if offered["any"] or offered["text"] or offered["types"]:
        fields.append({"name": "file", "label": "File", "type": "file"})
    return {
        "name": f"{RUN}{agent.id}", "title": agent.name, "icon": "agent", "description": agent.description or f"Runs {agent.name}", "fields": fields,
        "outputs": [*([{"name": f"reply.{name}", "type": "text"} for name in forms.names(agent.returns)] or [{"name": "reply", "type": "text"}]),
                    {"name": "question", "type": "text", "description": "What the agent wants to know, when it asks something"},
                    {"name": "conversation", "type": "text", "description": "For the step that answers the agent"}],
        "ways": WAYS,
    }


REPLY = {
    "name": ANSWER, "title": "Answer an agent", "icon": "agent", "description": "Answers the question of an agent, or goes on with its conversation.",
    "fields": [{"name": "conversation", "label": "Conversation", "type": "text", "required": True}, {"name": "message", "label": "Answer", "type": "long_text", "required": True}],
    "outputs": [{"name": "reply", "type": "text"}, {"name": "question", "type": "text"}, {"name": "conversation", "type": "text"}],
    "ways": WAYS,
}


class Addon:
    def __init__(self, settings: Settings, host: Callable[[Agent], Awaitable], ways: Ways) -> None:
        self.settings, self.host, self.ways = settings, host, ways

    def route(self, handler):
        async def run(request: Request) -> JSONResponse:
            try:
                return JSONResponse(await handler(request))
            except Wrong as problem:
                return JSONResponse({"error": str(problem)}, problem.status)

        return run

    def agent(self, request: Request, identity: str) -> Agent:
        """An app has only the agents that its token names."""
        mine = request.scope.get("app_agents")
        agent = load_agent(self.settings.agents_dir, identity) if mine is None or identity in mine else None
        if agent is None:
            raise Wrong(f"There is no agent {identity[:80]} for this key", 404)
        if agent.problem:
            raise Wrong(agent.problem)
        return agent

    async def about(self, request: Request) -> dict:
        mine = request.scope.get("app_agents")
        agents = [agent for agent in list_agents(self.settings.agents_dir)
                  if (mine is None or agent.id in mine) and agent.framework in KINDS and not agent.problem and NAME.fullmatch(RUN + agent.id)
                  and all(FIELD.fullmatch(name) for name in forms.names(agent.takes))]
        return {
            "contract": 1, "id": "agent-dock", "name": "Agent dock", "version": version("agent-dock"), "open": "/", "description": "Your own agents, in the framework they are written in.",
            # The tools can change agents, so they need the key that opens everything.
            "servers": [] if mine is not None else [{"label": "agent-dock", "title": "Build, repair and talk to your agents", "path": "/mcp"}],
            "nodes": [*(step(agent) for agent in agents), *([REPLY] if agents else [])],
        }

    async def work(self, request: Request) -> dict:
        body, name = await self.ways.body(request), request.path_params["name"]
        given, asked = body.get("fields"), body.get("request_id")
        if not isinstance(given, dict) or not isinstance(asked, str) or not REQUEST.fullmatch(asked):
            raise Wrong("Send fields, and a request_id of letters, digits, _ . and -")
        files = []
        if name == ANSWER:
            identity, _, conversation = str(given.get("conversation") or "").strip().partition("/")
            if not conversation:
                raise Wrong("Conversation must come from the step that ran the agent")
            agent, text = self.agent(request, identity), str(given.get("message") or "")
        elif name.startswith(RUN):
            agent, conversation = self.agent(request, name.removeprefix(RUN)), f"{STEP}{asked}"
            text = str(given.get("message") or "")
            if agent.takes:
                text = json.dumps({one["name"]: value(one, given[one["name"]]) for one in forms.fields(agent.takes) if given.get(one["name"]) is not None}, ensure_ascii=False)
            if file := given.get("file"):
                files = self.ways.files([{"name": file.get("name"), "type": file.get("media_type") or None, "data": file.get("data")}] if isinstance(file, dict) else file, agent)
        else:
            raise Wrong(f"There is no step {name[:80]}", 404)
        if not text.strip() and not files:
            raise Wrong("Write a message")
        entry = await self.host(agent)
        self.ways.own(request, entry, conversation, begin=name != ANSWER)
        message = self.message(agent, entry, conversation, asked)
        if name != ANSWER and agent.takes and entry.ledger.run_of(conversation, message) is None:
            try:
                forms.parsed(agent.takes, text, "input")
            except ValueError as problem:
                raise Wrong(str(problem)) from None
        self.ways.talk(agent, entry, conversation, message, text, None, inside=base(request, "workflow"), files=files)
        return await self.told(request, agent, entry, conversation, message, SOON)

    def message(self, agent: Agent, entry, conversation: str, asked: str) -> str:
        """The same request is the same message, which never runs again; only one that failed is sent once more, under the next id."""
        for turn in range(1, 100):
            message = asked if turn == 1 else f"{asked}-{turn}"
            if (agent.id, conversation, message) in self.ways.talks or (run := entry.ledger.run_of(conversation, message)) is None or run["status"] not in ("failed", "cancelled"):
                return message
        raise Wrong("This failed too often")

    async def job(self, request: Request) -> dict:
        identity, _, rest = request.path_params["job"].partition("/")
        conversation, _, message = rest.rpartition("/")
        agent = self.agent(request, identity)
        entry = await self.host(agent)
        self.ways.own(request, entry, conversation)
        try:
            wait = min(max(float(request.query_params.get("wait", 0)), 0), LONGEST)
        except ValueError:
            raise Wrong("wait must be a number of seconds") from None
        return await self.told(request, agent, entry, conversation, message, wait)

    async def stop(self, request: Request) -> dict:
        """Stops what a request began. Only what still runs can be found, which is all there is to stop."""
        asked = re.compile(re.escape(request.path_params["asked"]) + r"(-\d+)?")
        for (identity, conversation, message), talk in list(self.ways.talks.items()):
            if talk.over or not asked.fullmatch(message):
                continue
            try:
                entry = await self.host(self.agent(request, identity))
                self.ways.own(request, entry, conversation)
            except Wrong:  # of another app
                continue
            if await self.ways.stopped(entry, conversation):
                await talk.end()  # the same request may come again at once, and must not join what is ending
                return {"status": "stopped"}
        raise Wrong("Nothing runs for this request", 404)

    async def told(self, request: Request, agent: Agent, entry, conversation: str, message: str, wait: float) -> dict:
        """What became of a message, or where to ask again."""
        if talk := self.ways.talks.get((agent.id, conversation, message)):
            try:
                async with asyncio.timeout(wait):
                    found = self.ways.outcome(agent, await talk.end(), talk)
            except TimeoutError:
                found = {"state": "running"}
        else:
            found = self.ways.became(agent, entry, conversation, base(request)[attachments.BASE], message)
        if found["state"] == "running":
            return {"status": "working", "job": f"{agent.id}/{conversation}/{message}"}
        if found["state"] not in ("completed", "input_required"):
            return {"status": "failed", "error": found.get("problem") or "The agent was stopped"}
        more = {"conversation": f"{agent.id}/{conversation}", **({"files": found["files"]} if "files" in found else {})}
        if found["state"] == "input_required":
            return {"status": "done", "way": "asks", "output": {"question": found["question"], "choices": found["choices"], **more}}
        return {"status": "done", "way": "answered", "output": {"reply": found["output"], **more}}

    def routes(self) -> list[Route]:
        return [
            Route("/api/addon", self.route(self.about), methods=["GET"]),
            Route("/api/addon/nodes/{name}", self.route(self.work), methods=["POST"]),
            Route("/api/addon/jobs/{job:path}", self.route(self.job), methods=["GET"]),
            Route("/api/addon/requests/{asked}", self.route(self.stop), methods=["DELETE"]),
        ]
