"""A Python function: a process for each running message, and the service keeps the conversation."""

from __future__ import annotations

from dock import starters
from dock.kinds.kind import Kind, Starter, has_entry


def check(agent) -> None:
    has_entry(agent)
    for name in ("input", "output"):
        if getattr(agent, name) is not None:
            raise ValueError(f"A Python function does not use {name} in agent.yaml. Remove it")


def blank(agent_id: str, data: dict) -> dict[str, str]:
    return {
        "agent.yaml": starters.about(data, framework="python", entry="agent:run"),
        "agent.py": starters.example("agent.py"),
        "pyproject.toml": starters.project(agent_id, []),
    }


KIND = Kind(
    asks_note="Your function asks with context.ask_agent(\"writer\", \"…\").",
    tools_note="Your function uses them with context.use(\"github_search\", query=\"…\"). context.tools lists them.",
    name="Python", icon="python", state=True, files="path", adapter="_dock_python", file="agent.py", check=check,
    starters=(Starter("python", "Python function", blank, blank=True, about="One function that gets the message and returns the reply. It opens in Code."),),
)
