"""Deep Agents adapter: a LangGraph agent whose graph is that of the library, so a person sees its model, its tools and its subagents instead."""

from __future__ import annotations

import _dock_undo
from _dock_langgraph import Adapter as LangGraph

SAYS = ("file_path", "path", "pattern", "command", "description")  # what tells one use of a tool from another, the first that is there


class Adapter(LangGraph):
    SEVERAL, CHOICES = True, False

    async def load(self, config: dict) -> dict:
        _dock_undo.start()
        loaded = await super().load(config)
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
