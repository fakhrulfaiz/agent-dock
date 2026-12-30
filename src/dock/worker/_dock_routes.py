"""What a LangGraph graph chose at a fork, and what the model said that it chose by.

LangGraph runs a deciding function outside of its nodes, so nothing of it is in the stream. This listens where the way is picked. When another
version of LangGraph works differently, the choices are only not told.
"""

from __future__ import annotations

import functools
import uuid
from contextvars import ContextVar

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.graph import END, START

telling: ContextVar = ContextVar("telling", default=None)  # emit, of the run under way
deciding: ContextVar = ContextVar("deciding", default=None)
plain = {"tools"}  # the nodes that run tools: that a model called one is told by the tool itself


def places(space) -> list[str]:
    """The steps that something is inside of, each as `node:id`. LangGraph puts a bare number between them for the second graph that one node runs."""
    return [part for part in (space.split("|") if isinstance(space, str) else space or ()) if ":" in part]


class Choice:
    """One decision. It is told from when a model is asked, as that takes time, or else once it is made."""

    def __init__(self, emit, config: dict) -> None:
        self.emit, self.id, self.told, self.said = emit, str(uuid.uuid4()), False, []
        space = places((config.get("metadata") or {}).get("langgraph_checkpoint_ns"))
        self.parent = space[-2].rsplit(":", 1)[-1] if len(space) > 1 else None
        self.source = (config.get("metadata") or {}).get("langgraph_node") or START

    def tell(self, name: str, **more) -> None:
        self.told = True
        self.emit({"type": "node" if self.parent else "step", "node": name, "id": self.id, "path": f"{self.source} →", "state": "running", "again": False,
                   **({"parent": self.parent} if self.parent else {}), **more})

    def end(self, state: str = "done") -> None:
        self.emit({"type": "node", "id": self.id, "state": state})


class Listener(BaseCallbackHandler):
    """The models that a deciding function asks."""

    run_inline = True

    def on_chat_model_start(self, *args, **kwargs) -> None:
        if (choice := deciding.get()) and not choice.told:
            choice.tell("Choosing")

    def on_llm_start(self, *args, **kwargs) -> None:
        self.on_chat_model_start()

    def on_llm_end(self, response, **kwargs) -> None:
        if (choice := deciding.get()) and response.generations and response.generations[0]:
            choice.said.append(response.generations[0][0].text or "")


def listen() -> None:
    """Has to come before the graph is compiled."""
    try:
        from langgraph.graph._branch import BranchSpec
    except ImportError:
        return
    if hasattr(BranchSpec, "_dock") or not all(hasattr(BranchSpec, name) for name in ("_route", "_aroute", "_finish")):
        return
    route, aroute, finish = BranchSpec._route, BranchSpec._aroute, BranchSpec._finish

    def begin(config):
        return deciding.set(Choice(emit, config or {}) if (emit := telling.get()) else None)

    def failed() -> None:
        if (choice := deciding.get()) and choice.told:
            choice.end("failed")

    @functools.wraps(route)
    def _route(self, input, config, **more):
        mark = begin(config)
        try:
            return route(self, input, config, **more)
        except Exception:
            failed()
            raise
        finally:
            deciding.reset(mark)

    @functools.wraps(aroute)
    async def _aroute(self, input, config, **more):
        mark = begin(config)
        try:
            return await aroute(self, input, config, **more)
        except Exception:
            failed()
            raise
        finally:
            deciding.reset(mark)

    @functools.wraps(finish)
    def _finish(self, writer, input, result, config):
        found = finish(self, writer, input, result, config)
        if choice := deciding.get():
            answers = result if isinstance(result, (list, tuple)) else [result]
            ways = [(answer, self.ends.get(answer, answer) if self.ends else answer) for answer in answers if isinstance(answer, (str, int))]
            names = list(dict.fromkeys(str(way) for _, way in ways))
            if names and (choice.told or not {*names} <= plain | {END}):
                about = ", ".join(dict.fromkeys(str(answer) for answer, way in ways if str(answer) != str(way) and way != END or way == END and str(answer) != END))
                said = choice.said[-1].strip() if choice.said else ""
                choice.tell(f"Chose {', '.join('to end' if name == END else name for name in names)}", **({"about": about} if about else {}),
                            **({"work": {"output": said[:4000]}} if said else {}))
                choice.end()
        return found

    BranchSpec._route, BranchSpec._aroute, BranchSpec._finish, BranchSpec._dock = _route, _aroute, _finish, True
