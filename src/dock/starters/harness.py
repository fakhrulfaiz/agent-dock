"""Puts the parts in this folder together: instructions.md, memory, skills, subagents and tools.py. harness.yaml says what is on and what asks first."""

import atexit
import importlib
import os
import re
import signal
import subprocess
import threading
from collections import deque
from pathlib import Path

import yaml
from deepagents import FilesystemPermission, GeneralPurposeSubagentProfile, HarnessProfile, create_deep_agent, register_harness_profile
from deepagents.backends import CompositeBackend, FilesystemBackend, LocalShellBackend, StateBackend
from langchain.agents.middleware import AgentMiddleware
from langchain_core.tools import BaseTool, tool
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
GROUPS = {"read": ["ls", "read_file", "glob", "grep"], "change": ["write_file", "edit_file", "delete"], "commands": ["execute", "start_background", "stop_background"]}
WORK = (HERE / Path(os.environ.get("DOCK_FOLDER") or ABOUT.get("folder") or "work").expanduser()).resolve()  # DOCK_FOLDER: where its program was started
SECRET = re.compile(r"\.env(?!\.(example|sample|template)$)(\..+)?$|.*\.(pem|key|p12|pfx|jks|keystore|kdbx)$|id_(rsa|dsa|ecdsa|ed25519)$|credentials(\..*)?$|\.(netrc|npmrc|pypirc|git-credentials)$", re.IGNORECASE)
WORK.mkdir(exist_ok=True)


def chat_model(name: str):
    return #CHAT#


def may(name: str, kind: str = "may", usual: str = "ask") -> str:
    """allow, ask or off."""
    said = (SETTINGS.get(kind) or {}).get(name, usual)
    said = "off" if said is False else said  # what YAML makes of a plain off
    if said not in ("allow", "ask", "off"):
        raise ValueError(f"{name} in harness.yaml must be allow, ask or off")
    if os.environ.get("DOCK_PLAN_MODE") == "1" and kind == "may" and name in ("change", "commands") and said == "allow":
        return "ask"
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


class Careful:
    """Files whose names say that they hold secrets are not there for its file tools. A command could still read them."""

    def _resolve_path(self, key: str) -> Path:
        found = super()._resolve_path(key)
        self._to_virtual_path(found)
        return found

    def _to_virtual_path(self, path: Path) -> str:  # what fails here is left out of lists and searches
        for one in (path, path.resolve()):
            if any(SECRET.match(part) for part in one.relative_to(self.cwd).parts):
                raise ValueError("Files with this name can hold secrets, so they cannot be read or changed")
        return super()._to_virtual_path(path)


class Files(Careful, FilesystemBackend):
    pass


class Shell(Careful, LocalShellBackend):
    pass


def _extra_skill_dirs() -> list[Path]:
    raw = os.environ.get("DOCK_EXTRA_SKILLS", "")
    return [Path(p) for p in raw.split(os.pathsep) if p and Path(p).is_dir()]


def backend():
    """What its paths mean: / is the folder it works in. Long results it puts aside go with the conversation, not into that folder."""
    routes = {"/.kept/": StateBackend(), "/skills/": FilesystemBackend(HERE / "skills", virtual_mode=True), "/memory/": FilesystemBackend(HERE / "memory", virtual_mode=True)}
    for idx, extra_dir in enumerate(_extra_skill_dirs()):
        routes[f"/skills-extra-{idx}/"] = FilesystemBackend(extra_dir, virtual_mode=True)
    work = Files(WORK, virtual_mode=True) if LEVELS["commands"] == "off" else Shell(WORK, virtual_mode=True, env=without_keys())
    return CompositeBackend(work, routes, artifacts_root="/.kept/")


def rules() -> list[FilesystemPermission]:
    """The first that fits counts."""
    extra_routes = [f"/skills-extra-{idx}/" for idx in range(len(_extra_skill_dirs()))]
    extra_globs = [f"{r}**" for r in extra_routes]
    found = [FilesystemPermission(["read", "write"], ["/.kept/**"]), FilesystemPermission(["write"], ["/skills/", "/skills/**", *extra_routes, *extra_globs, "/memory/"], "deny")]
    found += [FilesystemPermission(["read"], [f"/{one}/**"], "deny") for one in sorted(OFF) if one.startswith("skills/")]
    if "memory" in OFF:
        found.append(FilesystemPermission(["read", "write"], ["/memory/", "/memory/**"], "deny"))
    if LEVELS["commands"] == "off":  # with commands, Deep Agents takes rules for the folders above only; a tool that is off is refused in any case
        if LEVELS["read"] == "off":
            found += [FilesystemPermission(["read"], ["/skills/**", *extra_globs, "/memory/**"]), FilesystemPermission(["read"], ["/**"], "deny")]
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
_BG: dict[str, tuple[subprocess.Popen, deque[str], str]] = {}


def _kill_bg(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            proc.terminate()
        else:
            os.killpg(proc.pid, signal.SIGTERM)
    except OSError:
        pass


atexit.register(lambda: [_kill_bg(proc) for proc, _, _ in list(_BG.values())])


def _bg_tools() -> list[BaseTool]:
    if LEVELS["commands"] == "off":
        return []

    @tool
    def start_background(command: str) -> str:
        """Start a long-running command in the background (such as a dev server) and return its job id."""
        shell = ["cmd.exe", "/c", command] if os.name == "nt" else ["/bin/sh", "-c", command]
        extra = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        proc = subprocess.Popen(shell, cwd=WORK, env=without_keys(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", **extra)
        lines: deque[str] = deque(maxlen=500)
        threading.Thread(target=lambda: [lines.append(line.rstrip("\r\n")) for line in iter(proc.stdout.readline, "")], daemon=True).start()
        job_id = str(len(_BG) + 1)
        _BG[job_id] = (proc, lines, command)
        return f"Started background job #{job_id}: {command}"

    @tool
    def list_background() -> str:
        """List background jobs started in this session."""
        if not _BG:
            return "No background jobs"
        return "\n".join(f"#{jid} [{'running' if p.poll() is None else f'exited {p.returncode}'}] {cmd}" for jid, (p, _, cmd) in _BG.items())

    @tool
    def read_background(job_id: str, lines: int = 80) -> str:
        """Read recent output from a background job by its id."""
        if (item := _BG.get(str(job_id))) is None:
            return f"No background job #{job_id}"
        proc, buf, cmd = item
        status = "running" if proc.poll() is None else f"exited {proc.returncode}"
        return f"#{job_id} [{status}] $ {cmd}\n" + ("\n".join(list(buf)[-lines:]) or "(no output yet)")

    @tool
    def stop_background(job_id: str) -> str:
        """Stop a running background job by its id."""
        if (item := _BG.get(str(job_id))) is None:
            return f"No background job #{job_id}"
        _kill_bg(item[0])
        return f"Stopped background job #{job_id}"

    return [start_background, list_background, read_background, stop_background]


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


def memories() -> list[str] | None:
    found = ["/memory/MEMORY.md"] if "memory" not in OFF and (HERE / "memory/MEMORY.md").is_file() else []
    if os.environ.get("DOCK_FOLDER") and LEVELS["read"] != "off" and (WORK / "AGENTS.md").is_file():  # of a folder that the person trusts
        found.append("/AGENTS.md")
    return found or None


def _skill_sources() -> list[str] | None:
    sources = ["/skills/"] if any(f"skills/{one.parent.name}" not in OFF for one in (HERE / "skills").glob("*/SKILL.md")) else []
    for idx in range(len(_extra_skill_dirs())):
        sources.append(f"/skills-extra-{idx}/")
    return sources or None


def _skill_scripts() -> dict[str, list[str]]:
    """Absolute paths to scripts in enabled bundled skills and extra skill dirs."""
    found: dict[str, list[str]] = {}
    roots = [(HERE / "skills", True), *((d, False) for d in _extra_skill_dirs())]
    for root, check_off in roots:
        if not root.is_dir():
            continue
        try:
            root_resolved = root.resolve()
        except OSError:
            continue
        for skill_dir in sorted(root.iterdir()):
            if skill_dir.name.startswith(".") or not skill_dir.is_dir():
                continue
            if check_off and f"skills/{skill_dir.name}" in OFF:
                continue
            try:
                skill_resolved = skill_dir.resolve()
            except OSError:
                continue
            if not skill_resolved.is_relative_to(root_resolved):
                continue
            has_skill = False
            skill_md = skill_dir / "SKILL.md"
            if skill_md.is_file():
                try:
                    has_skill = skill_md.resolve().is_relative_to(skill_resolved)
                except OSError:
                    has_skill = False
            scripts_dir = skill_dir / "scripts"
            if not scripts_dir.is_dir():
                if has_skill:
                    found.pop(skill_dir.name, None)
                continue
            try:
                scripts_resolved = scripts_dir.resolve()
            except OSError:
                if has_skill:
                    found.pop(skill_dir.name, None)
                continue
            if not scripts_resolved.is_relative_to(skill_resolved):
                if has_skill:
                    found.pop(skill_dir.name, None)
                continue
            scripts: list[str] = []
            for base, dirs, names in os.walk(scripts_dir):
                dirs[:] = sorted(d for d in dirs if d != "__pycache__" and not d.startswith("."))
                for name in sorted(names):
                    if name.startswith("."):
                        continue
                    candidate = Path(base) / name
                    try:
                        resolved = candidate.resolve()
                    except OSError:
                        continue
                    if resolved.is_relative_to(skill_resolved) and resolved.is_file():
                        scripts.append(str(resolved))
            if scripts:
                found[skill_dir.name] = scripts
            elif has_skill:
                found.pop(skill_dir.name, None)
    return found


def _system_prompt() -> str:
    base = (HERE / "instructions.md").read_text(encoding="utf-8").strip()
    scripts = _skill_scripts()
    if not scripts:
        return base
    lines = [f"- {name}: {', '.join(paths)}" for name, paths in sorted(scripts.items())]
    note = "## Skill scripts\nRun skill scripts via `execute` using their exact path:\n" + "\n".join(lines)
    return f"{base}\n\n{note}" if base else note


ASKS = [tool for group, tools in GROUPS.items() if LEVELS[group] == "ask" for tool in tools] + [name for name in TOOLS if may(name, "tools", "allow") == "ask"]
agent = create_deep_agent(
    limited(chat_model(MODEL)),
    [*TOOLS.values(), *_bg_tools(), *mcp_tools()],
    system_prompt=_system_prompt(),
    middleware=[ChosenModel()],
    subagents=subagents(),
    skills=_skill_sources(),
    memory=memories(),
    permissions=rules(),
    backend=backend(),
    interrupt_on=dict.fromkeys(ASKS, True),
)
