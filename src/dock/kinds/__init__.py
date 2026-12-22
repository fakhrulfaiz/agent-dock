"""The kinds of agents. No other code of the service or the page knows their names. See docs/design/contract.md."""

from dock.files import FileProblem
from dock.kinds import acp, crewai, langgraph, python
from dock.kinds.kind import Kind, Starter

# By `framework` in agent.yaml.
KINDS: dict[str, Kind] = {"langgraph": langgraph.KIND, "crewai": crewai.KIND, "python": python.KIND, "acp": acp.KIND}
DEFAULT = "langgraph"
# Forms first, then those that open in the editor.
STARTERS: list[Starter] = sorted((s for kind in KINDS.values() for s in kind.starters), key=lambda s: s.blank)


def files_for(starter: str, agent_id: str, data: dict) -> dict[str, str]:
    """The files of a new agent."""
    for one in STARTERS:
        if one.id == starter:
            return one.make(agent_id, data)
    raise FileProblem("There is no such kind of agent")


def for_page() -> dict:
    return {
        "kinds": {
            key: {"name": k.name, "file": k.file, "input_label": k.input_label, "output": k.output, "code": k.code, "picture": k.picture, "edits": k.editor is not None,
                  "settings": [{"name": s.name, "label": s.label, "hint": s.hint, "choices": s.choices} for s in k.settings]} for key, k in KINDS.items()
        },
        "starters": [{"id": s.id, "name": s.name, "blank": s.blank, "choices": s.choices, "about": s.about} for s in STARTERS],
    }
