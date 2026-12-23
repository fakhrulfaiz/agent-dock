"""Google ADK: one process for all conversations of an agent, which it saves itself."""

from __future__ import annotations

from pathlib import Path

from dock import starters
from dock.edit.adk import Editor
from dock.edit.calls import written
from dock.kinds.kind import Kind, Starter, has_entry
from dock.starters import TIME_ZONES, Model, literal, project, text_field, tools_field

PACKAGES = ["google-adk==2.17.1"]
OTHERS = "litellm[mcp]==1.106.2"  # for every model but Gemini; the newest that this ADK takes. It does not start without mcp
PROVIDERS = ("gemini", "deepseek", "openai", "compatible")
# Nothing is traced, no .env is read, and LiteLLM uses the price list it came with instead of loading one.
QUIET = {"OTEL_SDK_DISABLED": "true", "PYTHON_DOTENV_DISABLED": "true", "DO_NOT_TRACK": "1", "LITELLM_LOCAL_MODEL_COST_MAP": "True"}


def environment(agent, state: Path) -> dict[str, str]:
    return QUIET


def check(agent) -> None:
    has_entry(agent)
    for name in ("input", "output"):
        if getattr(agent, name) is not None:
            raise ValueError(f"A Google ADK agent does not use {name} in agent.yaml. Remove it")


def agent(agent_id: str, data: dict) -> dict[str, str]:
    model, tools = Model(data, PROVIDERS), tools_field(data)
    gemini = model.provider == "gemini"
    named = f"model or {literal(model.name)}"
    if gemini:
        llm = f'Gemini(model={named}, client_kwargs={{"api_key": os.environ["{model.key}"]}})'
        imports = "from google.adk.models import Gemini\n"
    else:
        address = f", api_base={literal(model.address)}" if model.provider == "compatible" else ""
        key = f'os.environ["{model.key}"]' if model.key else '"none"'
        llm = f'LiteLlm(model=f"{model.about["adk"]}/{{{named.replace(chr(34), chr(39))}}}", api_key={key}{address})'
        imports = "from google.adk.models.lite_llm import LiteLlm\n"
    lines = [("name", '"helper"'), ("model", "llm"), ("instruction", literal(text_field(data, "prompt", "Prompt")))]
    if tools:
        lines.append(("tools", f"[{', '.join(tools)}]"))
    files = {
        "agent.yaml": starters.about(data, framework="adk", entry="agent:build", model=model.name, env=[model.key] if model.key else None),
        "agent.py": (
            ("import os\n\n" if model.key else "") + "from google.adk.agents import LlmAgent\n" + imports
            + (f"\nfrom tools import {', '.join(tools)}\n" if tools else "")
            + f"\n\ndef build(model: str | None) -> LlmAgent:\n    llm = {llm}\n" + written("helper", "LlmAgent", lines, "    ") + "    return helper\n"
        ),
        "pyproject.toml": project(agent_id, [*PACKAGES, *([] if gemini else [OTHERS]), *([TIME_ZONES] if "current_time" in tools else [])]),
    }
    if tools:
        files["tools.py"] = starters.tools_file(tools, "")
    return files


def blank(agent_id: str, data: dict) -> dict[str, str]:
    return {
        "agent.yaml": starters.about(data, framework="adk", entry="agent:build", model="gemini-2.5-flash", env=["GOOGLE_API_KEY"]),
        "agent.py": starters.example("adk.py"),
        "pyproject.toml": project(agent_id, PACKAGES),
    }


KIND = Kind(
    packages=tuple(PACKAGES), made_by={"google.adk": ("LlmAgent", "Agent", "SequentialAgent", "ParallelAgent", "LoopAgent")},
    docs="https://adk.dev/llms.txt",
    name="Google ADK", picture=True, again=True, editor=Editor, icon="adk", state=True, adapter="_dock_adk", file="agent.py", shared=True, check=check, environment=environment,
    starters=(
        Starter("adk-agent", "Google ADK agent", agent, form="prompt", providers=PROVIDERS,
                about="An agent with your instructions and tools. On its picture you can give it more agents to hand over to."),
        Starter("adk", "Blank Google ADK", blank, blank=True, about="A very small ADK agent in Python that opens in Code."),
    ),
)
