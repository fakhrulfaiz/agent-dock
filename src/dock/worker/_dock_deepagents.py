"""Deep Agents adapter: a LangGraph agent whose graph is that of the library, so a person sees its model, its tools and its subagents instead."""

from __future__ import annotations

import os
from pathlib import Path

import _dock_undo
from _dock_langgraph import Adapter as LangGraph

SAYS = ("file_path", "path", "pattern", "command", "description")  # what tells one use of a tool from another, the first that is there


def _read_without(agent_dir: Path) -> set[str]:
    try:
        import yaml

        data = yaml.safe_load((agent_dir / "harness.yaml").read_text(encoding="utf-8")) or {}
        without = data.get("without") or []
        return {str(one) for one in without} if isinstance(without, list) else set()
    except Exception:
        return set()


def _collect_skill_scripts(agent_dir: Path, extra_dirs: list[Path]) -> dict[str, list[str]]:
    off = _read_without(agent_dir)
    found: dict[str, list[str]] = {}
    roots = [(agent_dir / "skills", True), *((d, False) for d in extra_dirs)]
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
            if check_off and f"skills/{skill_dir.name}" in off:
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


def _patch_deepagents(agent_dir: Path, extra_dirs: list[Path]):
    """Patches deepagents.create_deep_agent so older harness.py templates also load DOCK_EXTRA_SKILLS and skill script notes."""
    import deepagents
    from deepagents import FilesystemPermission
    from deepagents.backends import CompositeBackend, FilesystemBackend

    orig = deepagents.create_deep_agent

    def wrapped(*args, **kwargs):
        backend = kwargs.get("backend")
        if extra_dirs and isinstance(backend, CompositeBackend) and "/skills-extra-0/" not in backend.routes:
            extra_routes: list[str] = []
            for idx, extra_dir in enumerate(extra_dirs):
                route = f"/skills-extra-{idx}/"
                backend.routes[route] = FilesystemBackend(extra_dir, virtual_mode=True)
                extra_routes.append(route)
            backend.sorted_routes = sorted(backend.routes.items(), key=lambda item: len(item[0]), reverse=True)
            skills = list(kwargs.get("skills") or [])
            for route in extra_routes:
                if route not in skills:
                    skills.append(route)
            kwargs["skills"] = skills or None
            if isinstance(perms := kwargs.get("permissions"), list) and extra_routes:
                extra_globs = [f"{r}**" for r in extra_routes]
                new_perms = [FilesystemPermission(["write"], [*extra_routes, *extra_globs], "deny")]
                for p in perms:
                    if getattr(p, "action", None) == "deny" and "read" in getattr(p, "operations", ()) and "/**" in getattr(p, "paths", ()):
                        new_perms.append(FilesystemPermission(["read"], extra_globs))
                    new_perms.append(p)
                kwargs["permissions"] = new_perms
        scripts = _collect_skill_scripts(agent_dir, extra_dirs)
        if scripts:
            prompt = kwargs.get("system_prompt")
            if isinstance(prompt, str) and "## Skill scripts" not in prompt:
                lines = [f"- {name}: {', '.join(paths)}" for name, paths in sorted(scripts.items())]
                note = "## Skill scripts\nRun skill scripts via `execute` using their exact path:\n" + "\n".join(lines)
                kwargs["system_prompt"] = f"{prompt}\n\n{note}" if prompt else note
        if os.environ.get("DOCK_PLAN_MODE") == "1":
            interrupt_on = dict(kwargs.get("interrupt_on") or {})
            for tool_name in ("write_file", "edit_file", "delete", "execute", "start_background", "stop_background"):
                interrupt_on[tool_name] = True
            kwargs["interrupt_on"] = interrupt_on
        return orig(*args, **kwargs)

    deepagents.create_deep_agent = wrapped
    return lambda: setattr(deepagents, "create_deep_agent", orig)


class Adapter(LangGraph):
    SEVERAL, CHOICES = True, False

    async def load(self, config: dict) -> dict:
        _dock_undo.start()
        agent_dir = Path(config["agent_dir"])
        skills_dir = agent_dir / "skills"
        if skills_dir.is_dir() and "DOCK_SKILLS_DIR" not in os.environ:
            os.environ["DOCK_SKILLS_DIR"] = str(skills_dir.resolve())
        raw = os.environ.get("DOCK_EXTRA_SKILLS", "")
        extra_dirs = [Path(p) for p in raw.split(os.pathsep) if p and Path(p).is_dir()]
        restore = _patch_deepagents(agent_dir, extra_dirs)
        try:
            loaded = await super().load(config)
        finally:
            restore()
        return {**loaded, "abilities": [*(one for one in loaded["abilities"] if one not in ("picture", "only", "pause", "more", "stream")), "stream"]}

    def told(self, name: str, given) -> dict | None:
        call = given[0] if isinstance(given, list) and len(given) == 1 else given
        call = call.get("tool_call", call) if isinstance(call, dict) else None
        if name == "tools" and isinstance(call, dict) and call.get("name"):
            arguments = call.get("args") or {}
            about = next((" ".join(str(arguments[key]).split()) for key in SAYS if arguments.get(key)), "")
            who = arguments.get("subagent_type") if call.get("name") == "task" else None
            plan = arguments.get("todos") if call["name"] == "write_todos" else None
            return {"node": str(who or call["name"]), "tool": call["name"], **({"about": about[:80]} if about else {}), **({"plan": plan} if isinstance(plan, list) else {})}
        return {"node": name} if name in ("model", "tools") else None

    def is_reply(self, node: str, working: list[str]) -> bool:
        return node == "model" and working == ["model"]
