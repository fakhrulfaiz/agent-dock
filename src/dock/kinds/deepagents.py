"""A harness on Deep Agents: a model with files, commands, skills, memory and subagents, whose parts are files. See docs/design/harness.md."""

from __future__ import annotations

from pathlib import Path

from dock import fence, harness, starters
from dock.edit.langgraph import TOOL
from dock.kinds.acp import check_folder, folder_of
from dock.kinds.kind import Kind, Setting, Starter, has_entry
from dock.starters import TIME_ZONES, Model, project, text_field, tools_field

PACKAGES = ["deepagents==0.7.58", "langgraph==1.3.6", "langgraph-checkpoint-sqlite==3.2.0"]


def check(agent) -> None:
    has_entry(agent)
    if agent.in_sandbox and agent.folder:
        raise ValueError("A harness in a sandbox works in its own folder there. Remove folder from agent.yaml")
    check_folder(agent)
    harness.settings(agent.code)


def needs(agent) -> fence.Needs:
    folders = [folder_of(agent), agent.directory.resolve() / "memory"]
    for folder in folders:
        folder.mkdir(exist_ok=True)
    return fence.Needs(write=folders, kept=True)


def made(agent_id: str, data: dict) -> dict[str, str]:
    if "model" not in data:  # made by a coding agent, with a name only
        data = {"provider": "deepseek", "model": "deepseek-flash", "key": "DEEPSEEK_API_KEY", "prompt": "You are a helpful assistant."} | data
    model, tools = Model(data), tools_field(data)
    about = model.about
    files = {
        "agent.yaml": starters.about(
            data, framework="deepagents", entry="harness:agent", model=model.name, env=[model.key] if model.key else None, folder=text_field(data, "folder", "Folder", False, True),
        ),
        "harness.yaml": harness.FIRST,
        "harness.py": starters.example("harness.py").replace("#IMPORT#", f"from {about['module']} import {about['class']}")
        .replace("#MODEL#", starters.literal(model.name)).replace("#CHAT#", f"{about['class']}(model=name, {model.arguments()}, stream_usage=True)"),
        "instructions.md": text_field(data, "prompt", "Prompt") + "\n",
        "memory/MEMORY.md": harness.MEMORY,
        "pyproject.toml": project(agent_id, [about["package"], *PACKAGES, TIME_ZONES]),
    }
    if tools:
        files["tools.py"] = starters.tools_file(tools, TOOL)
    return files


def environment(agent, state: Path) -> dict[str, str]:
    if agent.there:
        return {}
    skills_dir = agent.directory.resolve() / "skills"
    return {"DOCK_SKILLS_DIR": str(skills_dir)} if skills_dir.is_dir() else {}


KIND = Kind(
    name="Deep Agents", icon="langgraph", adapter="_dock_deepagents", file="harness.py", shared=True, again=True, harness=True, check=check, needs=needs, packages=tuple(PACKAGES), environment=environment,
    apart=("work", "memory"), sources=(".py", ".yaml", ".yml", ".toml", ".md"), docs="https://docs.langchain.com/_llms/agent-runtime/build/python.txt",
    tools_note="It gets them by itself.", settings=(Setting("folder", "Folder it works in", "work", folder=True),),
    starters=(Starter("harness", "Harness", made, form="prompt", architecture="Harness", picture=(("start", "model"), ("model", "tools"), ("model", "subagents"), ("tools", "model"), ("subagents", "model"), ("model", "end")),
                      about="Long, open work with files, skills, memory and subagents.", folder=True),),
)
