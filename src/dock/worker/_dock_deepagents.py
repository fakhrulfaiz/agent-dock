"""Deep Agents adapter: a LangGraph agent whose graph is that of the library, so a person sees its model, its tools and its subagents instead."""

from __future__ import annotations

import os
from pathlib import Path

import _dock_undo
from _dock_langgraph import Adapter as LangGraph

SAYS = ("file_path", "path", "pattern", "command", "description")  # what tells one use of a tool from another, the first that is there


def _inject_extra_skills(extra_dirs: list[Path]):
    """Patches deepagents.create_deep_agent so older harness.py templates also load DOCK_EXTRA_SKILLS."""
    import deepagents
    from deepagents import FilesystemPermission
    from deepagents.backends import CompositeBackend, FilesystemBackend

    orig = deepagents.create_deep_agent

    def wrapped(*args, **kwargs):
        backend = kwargs.get("backend")
        if isinstance(backend, CompositeBackend) and "/skills-extra-0/" not in backend.routes:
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
        return orig(*args, **kwargs)

    deepagents.create_deep_agent = wrapped
    return lambda: setattr(deepagents, "create_deep_agent", orig)


class Adapter(LangGraph):
    SEVERAL, CHOICES = True, False

    async def load(self, config: dict) -> dict:
        _dock_undo.start()
        raw = os.environ.get("DOCK_EXTRA_SKILLS", "")
        extra_dirs = [Path(p) for p in raw.split(os.pathsep) if p and Path(p).is_dir()]
        restore = _inject_extra_skills(extra_dirs) if extra_dirs else None
        try:
            loaded = await super().load(config)
        finally:
            if restore is not None:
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
