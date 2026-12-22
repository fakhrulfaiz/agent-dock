"""The files of a new agent, written from what a person filled in.

They are ordinary files to go on editing. Text from the form only ever becomes a string: see `literal`.
"""

from __future__ import annotations

import ast
import keyword
import re
from pathlib import Path

import yaml

from dock.agents import allowed_variable
from dock.files import FileProblem, encode

HERE = Path(__file__).parent / "starters"
TOOLS = ("current_time", "calculator", "fetch_page")
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_\-]*)}")  # what CrewAI fills in
MODEL_NAME = re.compile(r"[\w.:/@+-]{1,200}")
MAX_TEXT = 100_000
MAX_ITEMS = 20

LANGGRAPH = ["langgraph==1.3.5", "langgraph-checkpoint-sqlite==3.2.0"]
CREWAI = ["crewai==1.15.54"]
TIME_ZONES = "tzdata==2026.6; sys_platform == 'win32'"  # Linux has its own, Windows none
PROVIDERS = {
    "deepseek": {"package": "langchain-deepseek==1.2.1", "class": "ChatDeepSeek", "module": "langchain_deepseek", "crew": "deepseek"},
    "openai": {"package": "langchain-openai==1.8.11", "class": "ChatOpenAI", "module": "langchain_openai", "crew": "openai"},
}
PROVIDERS["compatible"] = PROVIDERS["openai"]  # the same protocol at another address


def literal(text: str) -> str:
    """Python source that is exactly this text, over several lines when the text has them."""
    body = text.replace("\\", "\\\\").replace('"', '\\"')
    if "\n" in text:
        # Quotes are only a problem three in a row or at the end.
        body = re.sub(r'"""+', lambda m: '\\"' * len(m[0]), text.replace("\\", "\\\\"))
        if body.endswith('"'):
            body = body[:-1] + '\\"'
        source = f'"""\\\n{body}"""'
    else:
        source = f'"{body}"'
    try:
        if text.replace("\n", "").replace("\t", "").isprintable() and ast.literal_eval(source) == text:
            return source
    except (SyntaxError, ValueError):
        pass
    return ascii(text)


def text_field(data: dict, name: str, label: str, required: bool = True, one_line: bool = False) -> str:
    value = data.get(name, "")
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise FileProblem(f"{label} must be text")
    value = value.replace("\r\n", "\n").strip()
    encode(value)
    if required and not value:
        raise FileProblem(f"{label} is empty")
    return " ".join(value.split()) if one_line else value


def list_field(data: dict, name: str, label: str) -> list[dict]:
    value = data.get(name)
    if not isinstance(value, list) or not value or not all(isinstance(v, dict) for v in value):
        raise FileProblem(f"Add at least one {label}")
    if len(value) > MAX_ITEMS:
        raise FileProblem(f"More than {MAX_ITEMS} is too many")
    return value


def tools_field(data: dict) -> list[str]:
    value = data.get("tools") or []
    if not isinstance(value, list) or any(v not in TOOLS for v in value):
        raise FileProblem("There is no such tool")
    return [name for name in TOOLS if name in value]


class Model:
    """The model part of the form."""

    def __init__(self, data: dict) -> None:
        self.provider = data.get("provider") or "deepseek"
        if self.provider not in PROVIDERS:
            raise FileProblem("There is no such provider")
        self.name = text_field(data, "model", "Model", one_line=True)
        if not MODEL_NAME.fullmatch(self.name):
            raise FileProblem("The model name has characters that are not allowed")
        self.key = text_field(data, "key", "Key variable", required=self.provider != "compatible", one_line=True)
        if self.key and not allowed_variable(self.key):
            raise FileProblem("The key variable is a name such as DEEPSEEK_API_KEY, not the key itself")
        self.address = text_field(data, "address", "Address", self.provider == "compatible", True)
        if self.address and not re.fullmatch(r"https?://[^\s]+", self.address):
            raise FileProblem("The address must start with http:// or https://")

    def arguments(self) -> str:
        key = f'os.environ["{self.key}"]' if self.key else '"none"'
        address = f", base_url={literal(self.address)}" if self.provider == "compatible" else ""
        return f"api_key={key}{address}"

    @property
    def about(self) -> dict:
        return PROVIDERS[self.provider]


def settings(**values) -> str:
    """agent.yaml, with the empty settings left out."""
    return "".join(setting(name, value) for name, value in values.items() if value)


def setting(name: str, value: str | list) -> str:
    """One line of agent.yaml."""
    dumped = yaml.safe_dump([value], allow_unicode=True, width=10_000_000, default_flow_style=True)
    return f"{name}: {dumped.strip()[1:-1]}\n"


def project(agent_id: str, packages: list[str]) -> str:
    listed = "".join(f'  "{p}",\n' for p in packages)
    return (
        f'[project]\nname = "{agent_id}"\nversion = "0.1.0"\nrequires-python = ">=3.12,<3.13"\n'
        f"dependencies = [\n{listed}]\n\n[tool.uv]\npackage = false\n"
    )


def tools_file(names: list[str], framework: str) -> str:
    """tools.py with the chosen starters; the parts are in starters/tools.py."""
    source = (HERE / "tools.py").read_text(encoding="utf-8")
    parts = dict(re.findall(r"^# --- (\w+)\n(.*?)(?=^# --- |\Z)", source, re.DOTALL | re.MULTILINE))
    imports = {line for name in names for line in parts[f"{name}_imports"].strip().splitlines()}
    plain = sorted(line for line in imports if line.startswith("import "))
    named = sorted(line for line in imports if line.startswith("from "))
    decorator = "from langchain_core.tools import tool" if framework == "langgraph" else "from crewai.tools import tool"
    head = "\n".join([*plain, *named]) + "\n\n" + decorator + "\n"
    return head + "".join("\n\n" + parts[name].strip() + "\n" for name in names)


def chat_agent(agent_id: str, data: dict) -> dict[str, str]:
    model, tools = Model(data), tools_field(data)
    prompt = text_field(data, "prompt", "Prompt")
    about = model.about
    imports = [f"from {about['module']} import {about['class']}", "from langchain_core.messages import SystemMessage",
               "from langchain_core.runnables import RunnableConfig",
               "from langgraph.graph import END, START, StateGraph, add_messages"]
    if tools:
        imports.append("from langgraph.prebuilt import ToolNode, tools_condition")
    bind = ".bind_tools(TOOLS)" if tools else ""
    use_tools = f"\nfrom tools import {', '.join(tools)}\n" if tools else ""
    listed = f"\nTOOLS = [{', '.join(tools)}]" if tools else ""
    system = "import os\n" if model.key else ""
    wiring = (
        'builder.add_node("tools", ToolNode(TOOLS))\nbuilder.add_edge(START, "model")\n'
        'builder.add_conditional_edges("model", tools_condition)\nbuilder.add_edge("tools", "model")\n'
        if tools else 'builder.add_edge(START, "model")\nbuilder.add_edge("model", END)\n'
    )
    if tools:
        imports[3] = "from langgraph.graph import START, StateGraph, add_messages"
    graph = f'''{system}from typing import Annotated, TypedDict

{chr(10).join(sorted(imports))}
{use_tools}
PROMPT = {literal(prompt)}

MODEL = {literal(model.name)}{listed}


class State(TypedDict):
    messages: Annotated[list, add_messages]


async def model(state: State, config: RunnableConfig):
    name = config["configurable"].get("model", MODEL)
    llm = {about['class']}(model=name, {model.arguments()}, stream_usage=True){bind}
    return {{"messages": [await llm.ainvoke([SystemMessage(PROMPT), *state["messages"]])]}}


builder = StateGraph(State)
builder.add_node("model", model)
{wiring}'''
    files = {
        "agent.yaml": settings(
            name=text_field(data, "name", "Name", one_line=True),
            description=text_field(data, "description", "Description", False, True),
            framework="langgraph", entry="graph:builder", model=model.name, env=[model.key] if model.key else None,
        ),
        "graph.py": graph,
        "pyproject.toml": project(agent_id, [about["package"], *LANGGRAPH, *([TIME_ZONES] if "current_time" in tools else [])]),
    }
    if tools:
        files["tools.py"] = tools_file(tools, "langgraph")
    return files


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
        "agent.yaml": settings(
            name=text_field(data, "name", "Name", one_line=True),
            description=text_field(data, "description", "Description", False, True),
            framework="crewai", entry="crew:build", input="message", model=model.name,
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
        "pyproject.toml": project(agent_id, [*CREWAI, *([TIME_ZONES] if "current_time" in used else [])]),
    }
    if used:
        files["tools.py"] = tools_file([t for t in TOOLS if t in used], "crewai")
    return files


def blank(agent_id: str, data: dict, framework: str) -> dict[str, str]:
    file, entry, packages = ("graph.py", "graph:builder", LANGGRAPH) if framework == "langgraph" else ("crew.py", "crew:build", CREWAI)
    return {
        "agent.yaml": settings(
            name=text_field(data, "name", "Name", one_line=True),
            description=text_field(data, "description", "Description", False, True), framework=framework, entry=entry,
            **({"model": "deepseek-chat", "env": ["DEEPSEEK_API_KEY"]} if framework == "crewai" else {}),
        ),
        file: (HERE / file).read_text(encoding="utf-8"),
        "pyproject.toml": project(agent_id, packages),
    }


def files_for(kind: str, agent_id: str, data: dict) -> dict[str, str]:
    if kind == "chat":
        return chat_agent(agent_id, data)
    if kind == "crew":
        return crew(agent_id, data)
    if kind in ("langgraph", "crewai"):
        return blank(agent_id, data, kind)
    raise FileProblem("There is no such kind of agent")
