"""Pydantic AI: one process for all conversations of an agent. The adapter keeps their messages."""

from __future__ import annotations

from pathlib import Path

from dock import starters
from dock.edit.calls import written
from dock.edit.pydantic_ai import Editor
from dock.kinds.kind import Kind, Starter, has_entry
from dock.starters import TIME_ZONES, Model, literal, project, text_field, tools_field

PACKAGES = ["pydantic-ai-slim[openai]==2.83.0"]
# Nothing is traced, and it neither looks for a newer version nor prints a banner.
QUIET = {"OTEL_SDK_DISABLED": "true", "LOGFIRE_SEND_TO_LOGFIRE": "false", "DO_NOT_TRACK": "1",
         "PYDANTIC_AI_NO_VERSION_CHECK": "1", "PYDANTIC_AI_NO_BANNER": "1"}


def environment(agent, state: Path) -> dict[str, str]:
    return QUIET


def check(agent) -> None:
    has_entry(agent)
    for name in ("input", "output"):
        if getattr(agent, name) is not None:
            raise ValueError(f"A Pydantic AI agent does not use {name} in agent.yaml. Remove it")


def agent(agent_id: str, data: dict) -> dict[str, str]:
    model, tools = Model(data), tools_field(data)
    about = model.about
    lines = [("model", "llm"), ("name", '"helper"'), ("instructions", literal(text_field(data, "prompt", "Prompt")))]
    if tools:
        lines.append(("tools", f"[{', '.join(tools)}]"))
    files = {
        "agent.yaml": starters.about(data, framework="pydantic-ai", entry="agent:build", model=model.name, env=[model.key] if model.key else None),
        "agent.py": (
            ("import os\n\n" if model.key else "")
            + "from pydantic_ai import Agent\nfrom pydantic_ai.models.openai import OpenAIChatModel\n"
            + f"from pydantic_ai.providers.{about['pydantic_module']} import {about['pydantic']}\n"
            + (f"\nfrom tools import {', '.join(tools)}\n" if tools else "")
            + "\n\ndef build(model: str | None) -> Agent:\n"
            + f"    llm = OpenAIChatModel(model or {literal(model.name)}, provider={about['pydantic']}({model.arguments()}))\n"
            + written("helper", "Agent", lines, "    ") + "    return helper\n"
        ),
        "pyproject.toml": project(agent_id, [*PACKAGES, *([TIME_ZONES] if "current_time" in tools else [])]),
    }
    if tools:
        files["tools.py"] = starters.tools_file(tools, "")
    return files


def blank(agent_id: str, data: dict) -> dict[str, str]:
    return {
        "agent.yaml": starters.about(data, framework="pydantic-ai", entry="agent:build", model="deepseek-flash", env=["DEEPSEEK_API_KEY"]),
        "agent.py": starters.example("pydantic_ai.py"),
        "pyproject.toml": project(agent_id, PACKAGES),
    }


KIND = Kind(
    packages=tuple(PACKAGES), made_by={"pydantic_ai": ("Agent",)},
    docs="https://pydantic.dev/docs/ai/llms.txt",
    name="Pydantic AI", picture=True, again=True, editor=Editor, icon="pydantic-ai", adapter="_dock_pydantic_ai", file="agent.py", shared=True, check=check, environment=environment,
    starters=(
        Starter("pydantic-ai-agent", "Pydantic AI agent", agent, form="prompt", about="One agent with your instructions and tools, in very little code."),
        Starter("pydantic-ai", "Blank Pydantic AI", blank, blank=True, about="A very small Pydantic AI agent in Python that opens in Code."),
    ),
)
