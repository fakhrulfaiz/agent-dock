"""CrewAI: a process for each running crew, as only ending it can stop a crew."""

from __future__ import annotations

import keyword
import re
from pathlib import Path

from dock import starters
from dock.files import FileProblem
from dock.kinds.kind import Kind, Starter
from dock.starters import TIME_ZONES, TOOLS, Model, list_field, literal, project, text_field, tools_field

PACKAGES = ["crewai==1.15.54"]
TOOL = "from crewai.tools import tool"
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_\-]*)}")  # what CrewAI fills in
# No telemetry, tracing, prompts or version check, and no reading of .env files.
QUIET = {
    "CREWAI_DISABLE_TELEMETRY": "true", "OTEL_SDK_DISABLED": "true",
    "CREWAI_TRACING_ENABLED": "false", "CREWAI_TESTING": "true", "CREWAI_DISABLE_VERSION_CHECK": "true",
    "PYTHON_DOTENV_DISABLED": "true",
}


def environment(agent, state: Path) -> dict[str, str]:
    return QUIET | {"CREWAI_STORAGE_DIR": str(state / f"{agent.id}.crewai")}


def variable(text: str, fallback: str, taken: set[str]) -> str:
    name = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:30].strip("_")
    if not name.isidentifier() or keyword.iskeyword(name) or keyword.issoftkeyword(name):
        name = fallback
    unique, number = name, 2
    while unique in taken:
        unique, number = f"{name}_{number}", number + 1
    taken.add(unique)
    return unique


def crew(agent_id: str, data: dict) -> dict[str, str]:
    model = Model(data)
    members, tasks = list_field(data, "members", "member"), list_field(data, "tasks", "task")
    taken = {"os", "llm", "model", "build", "tools", *TOOLS}
    used: set[str] = set()
    texts: list[str] = []
    names, lines = [], []

    def quoted(item: dict, field: str, label: str, required: bool = True) -> str:
        texts.append(text_field(item, field, label, required))
        return literal(texts[-1])

    for i, member in enumerate(members, 1):
        chosen = tools_field(member)
        used.update(chosen)
        names.append(variable(str(member.get("role", "")), f"member_{i}", taken))
        lines.append(
            f"    {names[-1]} = Agent(\n        role={quoted(member, 'role', f'Role of member {i}')},\n"
            f"        goal={quoted(member, 'goal', f'Goal of member {i}')},\n"
            f"        backstory={quoted(member, 'backstory', f'Backstory of member {i}')},\n        llm=llm,\n"
            + (f"        tools=[{', '.join(chosen)}],\n" if chosen else "") + "    )\n"
        )
    for i, task in enumerate(tasks, 1):
        who = task.get("member")
        if not isinstance(who, int) or isinstance(who, bool) or not 0 <= who < len(names):
            raise FileProblem(f"Choose who does task {i}")
        lines.append(
            f"    task_{i} = Task(\n        description={quoted(task, 'description', f'Description of task {i}')},\n"
            f"        expected_output={quoted(task, 'expected_output', f'Expected output of task {i}')},\n"
            f"        agent={names[who]},\n    )\n"
        )
    found = list(dict.fromkeys(name for text in texts for name in PLACEHOLDER.findall(text)))
    if "message" not in found:
        raise FileProblem("Write {message} in a task, where the person's message goes")
    others = {name: "{" + name + "}" for name in found if name != "message"}
    keep = ""
    if others:
        # CrewAI fills in every {word}. These are meant as they are, so each is replaced by itself.
        pairs = ", ".join(f"{literal(k)}: {literal(v)}" for k, v in others.items())
        keep = f"        # These words in braces are plain text.\n        before_kickoff_callbacks=[lambda inputs: inputs | {{{pairs}}}],\n"
    files = {
        "agent.yaml": starters.about(
            data, framework="crewai", entry="crew:build", input="message", model=model.name,
            env=[model.key] if model.key else None,
        ),
        "crew.py": (
            ("import os\n\n" if model.key else "")
            + "from crewai import LLM, Agent, Crew, Process, Task\n"
            + (f"\nfrom tools import {', '.join(t for t in TOOLS if t in used)}\n" if used else "")
            + f"\nMODEL = {literal(model.name)}\n\n\ndef build(model: str | None) -> Crew:\n"
            + f'    llm = LLM(model=model or MODEL, provider="{model.about["crew"]}", {model.arguments()})\n'
            + "".join(lines)
            + f"    return Crew(\n        agents=[{', '.join(names)}],\n"
            + f"        tasks=[{', '.join(f'task_{i}' for i in range(1, len(tasks) + 1))}],\n{keep}"
            + "        process=Process.sequential,\n    )\n"
        ),
        "pyproject.toml": project(agent_id, [*PACKAGES, *([TIME_ZONES] if "current_time" in used else [])]),
    }
    if used:
        files["tools.py"] = starters.tools_file([t for t in TOOLS if t in used], TOOL)
    return files


def blank(agent_id: str, data: dict) -> dict[str, str]:
    return {
        "agent.yaml": starters.about(data, framework="crewai", entry="crew:build", model="deepseek-chat", env=["DEEPSEEK_API_KEY"]),
        "crew.py": starters.example("crew.py"),
        "pyproject.toml": project(agent_id, PACKAGES),
    }


KIND = Kind(
    name="CrewAI", picture=True, adapter="_dock_crewai", file="crew.py", environment=environment,
    input_label="Placeholder the message fills",
    starters=(
        Starter("crew", "Crew", crew, about="Several members who work through a list of tasks. You describe them here, without code."),
        Starter("crewai", "Blank CrewAI", blank, blank=True, about="A very small crew in Python that opens in Code."),
    ),
)
