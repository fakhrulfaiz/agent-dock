"""Puts the parts in this folder together: instructions.md, memory, skills, subagents and tools.py. harness.yaml says what is on and what asks first."""

import importlib
import os
import re
from pathlib import Path

import yaml
from deepagents import FilesystemPermission, GeneralPurposeSubagentProfile, HarnessProfile, create_deep_agent, register_harness_profile
from deepagents.backends import CompositeBackend, FilesystemBackend, LocalShellBackend, StateBackend
from langchain.agents.middleware import AgentMiddleware
from langchain_core.tools import BaseTool
from langgraph.config import get_config
#IMPORT#

try:
    from dock_tools import mcp_tools  # the tools of its MCP servers, in Agent dock
except ImportError:
    mcp_tools = list

HERE = Path(__file__).parent
ABOUT = yaml.safe_load((HERE / "agent.yaml").read_text(encoding="utf-8"))
SETTINGS = yaml.safe_load((HERE / "harness.yaml").read_text(encoding="utf-8")) or {}
OFF = set(SETTINGS.get("without") or [])  # parts, such as skills/invoice
MODEL = ABOUT.get("model") or #MODEL#
GROUPS = {"read": ["ls", "read_file", "glob", "grep"], "change": ["write_file", "edit_file", "delete"], "commands": ["execute"]}
WORK = (HERE / Path(ABOUT.get("folder") or "work").expanduser()).resolve()
WORK.mkdir(exist_ok=True)


def chat_model(name: str):
    return #CHAT#


def may(name: str, kind: str = "may", usual: str = "ask") -> str:
    """allow, ask or off."""
    said = (SETTINGS.get(kind) or {}).get(name, usual)
    said = "off" if said is False else said  # what YAML makes of a plain off
    if said not in ("allow", "ask", "off"):
        raise ValueError(f"{name} in harness.yaml must be allow, ask or off")
    # A command can reach all that you can, so without a fence or a sandbox it always asks.
    return "ask" if name == "commands" and kind == "may" and said == "allow" and not ABOUT.get("runs_in") else said


LEVELS = {group: may(group, usual="off" if group == "commands" else "allow" if group == "read" else "ask") for group in GROUPS}


def limited(model):
    """The model, without the tools that are off."""
    name = f"{model._get_ls_params()['ls_provider']}:{getattr(model, 'model_name', None) or getattr(model, 'model', '')}"
    unused = frozenset(tool for group, tools in GROUPS.items() if LEVELS[group] == "off" for tool in tools)
    alone = GeneralPurposeSubagentProfile(enabled="subagents/general-purpose" not in OFF)
    register_harness_profile(name, HarnessProfile(excluded_tools=unused, general_purpose_subagent=alone))
    return model


class ChosenModel(AgentMiddleware):
    """The model that was chosen for this message."""

    async def awrap_model_call(self, request, handler):
        name = (get_config().get("configurable") or {}).get("model")
        return await handler(request.override(model=chat_model(name)) if name and name != MODEL else request)


def without_keys() -> dict[str, str]:
    """What its commands get: no key of the agent, and nothing that is named like one."""
    named = {str(one).split("=")[0] for one in ABOUT.get("env") or []}
    return {name: value for name, value in os.environ.items() if name not in named and not re.search("KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL", name.upper())}


def backend():
    """What its paths mean: / is the folder it works in. Long results it puts aside go with the conversation, not into that folder."""
    routes = {"/.kept/": StateBackend(), "/skills/": FilesystemBackend(HERE / "skills", virtual_mode=True), "/memory/": FilesystemBackend(HERE / "memory", virtual_mode=True)}
    work = FilesystemBackend(WORK, virtual_mode=True) if LEVELS["commands"] == "off" else LocalShellBackend(WORK, virtual_mode=True, env=without_keys())
    return CompositeBackend(work, routes, artifacts_root="/.kept/")


def rules() -> list[FilesystemPermission]:
    """The first that fits counts."""
    found = [FilesystemPermission(["read", "write"], ["/.kept/**"]), FilesystemPermission(["write"], ["/skills/", "/skills/**", "/memory/"], "deny")]
    found += [FilesystemPermission(["read"], [f"/{one}/**"], "deny") for one in sorted(OFF) if one.startswith("skills/")]
    if "memory" in OFF:
        found.append(FilesystemPermission(["read", "write"], ["/memory/", "/memory/**"], "deny"))
    if LEVELS["commands"] == "off":  # with commands, Deep Agents takes rules for the folders above only; a tool that is off is refused in any case
        if LEVELS["read"] == "off":
            found += [FilesystemPermission(["read"], ["/skills/**", "/memory/**"]), FilesystemPermission(["read"], ["/**"], "deny")]
        if LEVELS["change"] == "off":
            found.append(FilesystemPermission(["write"], ["/**"], "deny"))
    return found


def own_tools() -> dict[str, BaseTool]:
    """The tools in tools.py that are on."""
    if not (HERE / "tools.py").is_file():
        return {}
    there = {one.name: one for one in vars(importlib.import_module("tools")).values() if isinstance(one, BaseTool)}
    return {name: one for name, one in there.items() if may(name, "tools", "allow") != "off"}


TOOLS = own_tools()


def subagents() -> list[dict]:
    """A file for each: name, description, and when wanted `tools` and `model`, between lines of ---, then its instructions."""
    found = []
    for file in sorted((HERE / "subagents").glob("*.md")):
        if f"subagents/{file.stem}" in OFF:
            continue
        _, head, text = file.read_text(encoding="utf-8").split("---", 2)
        about = yaml.safe_load(head)
        one = {"name": file.stem, "description": about["description"], "system_prompt": text.strip(), "middleware": [ChosenModel()]}
        if about.get("tools") is not None:
            one["tools"] = [TOOLS[name] for name in about["tools"] if name in TOOLS]
        if about.get("model"):
            one |= {"model": limited(chat_model(about["model"])), "middleware": []}
        found.append(one)
    return found


ASKS = [tool for group, tools in GROUPS.items() if LEVELS[group] == "ask" for tool in tools] + [name for name in TOOLS if may(name, "tools", "allow") == "ask"]
agent = create_deep_agent(
    limited(chat_model(MODEL)),
    [*TOOLS.values(), *mcp_tools()],
    system_prompt=(HERE / "instructions.md").read_text(encoding="utf-8").strip(),
    middleware=[ChosenModel()],
    subagents=subagents(),
    skills=["/skills/"] if any(f"skills/{one.parent.name}" not in OFF for one in (HERE / "skills").glob("*/SKILL.md")) else None,
    memory=["/memory/MEMORY.md"] if "memory" not in OFF and (HERE / "memory/MEMORY.md").is_file() else None,
    permissions=rules(),
    backend=backend(),
    interrupt_on=dict.fromkeys(ASKS, True),
)
