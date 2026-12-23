"""OpenAI Agents SDK: one process for all conversations of an agent. The adapter keeps them."""

from __future__ import annotations

from pathlib import Path

from dock import starters
from dock.edit.calls import written
from dock.edit.openai_agents import TOOL, Editor
from dock.kinds.kind import Kind, Starter, has_entry
from dock.starters import TIME_ZONES, Model, literal, project, text_field, tools_field

PACKAGES = ["openai-agents==0.29.0"]
# Without this the library sends what every run did to OpenAI.
QUIET = {"OPENAI_AGENTS_DISABLE_TRACING": "1", "OTEL_SDK_DISABLED": "true", "DO_NOT_TRACK": "1"}


def environment(agent, state: Path) -> dict[str, str]:
    return QUIET


def check(agent) -> None:
    has_entry(agent)
    for name in ("input", "output"):
        if getattr(agent, name) is not None:
            raise ValueError(f"An agent of the OpenAI Agents SDK does not use {name} in agent.yaml. Remove it")


def agent(agent_id: str, data: dict) -> dict[str, str]:
    model, tools = Model(data), tools_field(data)
    client = model.arguments()
    if model.provider == "deepseek":
        client += ', base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")'
    lines = [("name", '"helper"'), ("model", "llm"), ("instructions", literal(text_field(data, "prompt", "Prompt")))]
    if tools:
        lines.append(("tools", f"[{', '.join(tools)}]"))
    files = {
        "agent.yaml": starters.about(data, framework="openai-agents", entry="agent:build", model=model.name, env=[model.key] if model.key else None),
        "agent.py": (
            ("import os\n\n" if model.key or model.provider == "deepseek" else "")
            + "from agents import Agent, OpenAIChatCompletionsModel\nfrom openai import AsyncOpenAI\n"
            + (f"\nfrom tools import {', '.join(tools)}\n" if tools else "")
            + "\n\ndef build(model: str | None) -> Agent:\n"
            + f"    client = AsyncOpenAI({client})\n    llm = OpenAIChatCompletionsModel(model or {literal(model.name)}, client)\n"
            + written("helper", "Agent", lines, "    ") + "    return helper\n"
        ),
        "pyproject.toml": project(agent_id, [*PACKAGES, *([TIME_ZONES] if "current_time" in tools else [])]),
    }
    if tools:
        files["tools.py"] = starters.tools_file(tools, TOOL)
    return files


def blank(agent_id: str, data: dict) -> dict[str, str]:
    return {
        "agent.yaml": starters.about(data, framework="openai-agents", entry="agent:build", model="deepseek-flash", env=["DEEPSEEK_API_KEY"]),
        "agent.py": starters.example("openai_agents.py"),
        "pyproject.toml": project(agent_id, PACKAGES),
    }


KIND = Kind(
    packages=tuple(PACKAGES), made_by={"agents": ("Agent",)},
    docs="https://openai.github.io/openai-agents-python/llms.txt",
    name="OpenAI Agents SDK", picture=True, again=True, editor=Editor, icon="openai-agents", adapter="_dock_openai_agents", file="agent.py", shared=True, check=check, environment=environment,
    starters=(
        Starter("openai-agents-agent", "OpenAI Agents SDK agent", agent, form="prompt",
                about="An agent with your instructions and tools. On its picture you can give it more agents to hand over to."),
        Starter("openai-agents", "Blank OpenAI Agents SDK", blank, blank=True, about="A very small agent of the OpenAI Agents SDK in Python that opens in Code."),
    ),
)
