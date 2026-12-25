"""An agent that runs somewhere else and speaks the Agent2Agent protocol (A2A). Only its address is here."""

from __future__ import annotations

from urllib.parse import urlsplit

import httpx

from dock import starters
from dock.files import FileProblem
from dock.kinds.kind import Kind, Setting, Starter
from dock.pages import Shows
from dock.servers import check_address
from dock.worker import _dock_card as cards


def check(agent) -> None:
    if not agent.url:
        raise ValueError("url in agent.yaml is missing. It is the address of the agent, such as https://agents.example.com/writer")
    for name in ("entry", "input", "output", "model", "models", "runs_in", "mcp", "agents", "page_tools"):
        if getattr(agent, name):
            raise ValueError(f"An agent that runs somewhere else does not use {name} in agent.yaml. Remove it")
    if agent.shows != Shows():
        raise ValueError("An agent that runs somewhere else does not use shows in agent.yaml. Remove it")
    check_address("the agent", agent.url, agent.token or "")


def new(agent_id: str, data: dict) -> dict[str, str]:
    url, token = (starters.text_field(data, name, label, name == "url", True) for name, label in (("url", "Address"), ("token", "Key variable")))
    try:
        check_address("the agent", url, token)
    except ValueError as problem:
        raise FileProblem(str(problem)) from None
    return {"agent.yaml": starters.about(data, framework="a2a", url=cards.base_of(url), token=token)}


async def look(url, secret) -> dict:
    """What an agent says about itself, for a person who wants to add it. `secret` is its token, which goes to that address only and is not kept."""
    if not isinstance(url, str) or not isinstance(secret, str | None) or not (secret or "").isascii():
        raise FileProblem("Write the address of the agent")
    try:
        check_address("the agent", url.strip(), "ITS_TOKEN" if secret else "")
        async with httpx.AsyncClient(timeout=20, headers={"Authorization": f"Bearer {secret.strip()}"} if secret else {}) as http:
            card = await cards.card_of(http, url)
    except (ValueError, cards.Problem) as problem:
        raise FileProblem(str(problem)) from None
    return {
        "url": cards.base_of(url), "host": urlsplit(url).netloc, "name": card.name[:200], "description": " ".join(card.description.split())[:500],
        "needs_key": bool(card.security_requirements or card.security_schemes), "skills": [{"name": s.name[:200], "about": s.description[:500]} for s in card.skills[:50]],
    }


KIND = Kind(
    name="Somewhere else", icon="a2a", files="path", adapter="_dock_a2a", file="agent.yaml", check=check, shared=True, stops=True, code=False, connects=False, here=False,
    settings=(Setting("url", "Address", "https://agents.example.com/writer"), Setting("token", "Key variable for its token", "Empty when it needs none")),
    options=lambda agent: {"url": agent.url, "token": agent.token or ""},
    starters=(Starter("a2a", "Somewhere else", new, form="address", about="An agent that already runs, here or on another computer, and speaks A2A. You need its address."),),
)
