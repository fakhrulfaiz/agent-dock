"""The kinds of agents. No other code of the service or the page knows their names. See docs/design/contract.md."""

from functools import partial

from dock import fence, templates
from dock.connections import PROVIDERS as CONNECTIONS
from dock.files import FileProblem
from dock.kinds import a2a, acp, adk, crewai, deepagents, langgraph, openai_agents, program, pydantic_ai, python
from dock.kinds.acp import boxes, helper, helper_kind, helpers  # noqa: F401 - coding agents that change other agents
from dock.kinds.kind import Kind, Starter
from dock.sandbox import PLACES
from dock.starters import FIRST_MODELS, PROVIDER_NAMES

# By `framework` in agent.yaml.
KINDS: dict[str, Kind] = {
    "langgraph": langgraph.KIND, "crewai": crewai.KIND, "adk": adk.KIND, "pydantic-ai": pydantic_ai.KIND, "openai-agents": openai_agents.KIND, "deepagents": deepagents.KIND, "python": python.KIND, "program": program.KIND, "acp": acp.KIND, "a2a": a2a.KIND,
}
DEFAULT = "langgraph"


def template_starter(one: templates.Template, kind: Kind) -> Starter:
    return Starter(one.id, one.name, partial(templates.make, one, kind.templates), form="template", about=one.about, architecture=one.architecture, picture=one.picture, prompt=one.prompt, fields=one.fields, tools=one.tools)


# Forms first, then those that open in the editor.
STARTERS: list[tuple[Starter, Kind]] = sorted([
    *((s, kind) for kind in KINDS.values() for s in kind.starters),
    *((template_starter(one, KINDS[one.kind]), KINDS[one.kind]) for one in templates.every()),
], key=lambda one: one[0].blank)


def files_for(starter: str, agent_id: str, data: dict) -> dict[str, str]:
    """The files of a new agent."""
    for one, _ in STARTERS:
        if one.id == starter:
            return one.make(agent_id, data)
    raise FileProblem("There is no such kind of agent")


def for_page() -> dict:
    return {
        "places": [{"id": fence.PLACE, "name": fence.NAME, "off": fence.unavailable()}, *({"id": key, "name": name} for key, (name, _) in PLACES.items())],
        "connections": [{"id": key, "name": p.name, "variable": p.variable} for key, p in CONNECTIONS.items()],
        "kinds": {
            key: {"name": k.name, "file": k.file, "input_label": k.input_label, "output": k.output, "code": k.code, "icon": k.icon, "picture": k.picture, "harness": k.harness, "edits": k.editor is not None, "connects": k.connects, "here": k.here, "again": k.again, "state": k.state, "sees": list(k.sees) if k.files == "message" else [], "tools_note": k.tools_note, "asks_note": k.asks_note,
                  "settings": [{"name": s.name, "label": s.label, "hint": s.hint, "choices": s.choices, "folder": s.folder} for s in k.settings]} for key, k in KINDS.items()
        },
        "starters": [
            {"id": s.id, "name": s.name, "architecture": s.architecture, "picture": s.picture, "prompt": s.prompt, "fields": list(s.fields), "tools": s.tools, "blank": s.blank, "form": s.form, "folder": s.folder, "checks": s.checks, "choices": s.choices, "about": s.about, "icon": s.icon or k.icon, "group": s.group or k.name,
             "providers": [{"id": p, "name": PROVIDER_NAMES[p], "model": FIRST_MODELS[p][0], "key": FIRST_MODELS[p][1]} for p in s.providers]} for s, k in STARTERS
        ],
    }
