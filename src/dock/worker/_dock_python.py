"""Python functions: `run(message, context)` returns the reply, or yields it in pieces."""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import sys

import _dock_way_out
import dock_tools
from _dock_calls import CHANGES, Calls, Latest
from _dock_memory import Store


class Problem(Exception):
    """Something the author of the agent has to fix."""


class Context:
    """What a function gets beside the message."""

    def __init__(self, request: dict, emit, memory: Store | None = None) -> None:
        self.history: list[dict] = request.get("earlier") or []  # {"role": "user" or "assistant", "content": text}
        self.conversation_id: str = request["context"]
        self.model: str | None = request.get("model")
        self.data: dict | None = request.get("data")  # with `takes` in agent.yaml: the message as an object
        self.page: dict = request.get("page") or {}  # with `page_state` in agent.yaml: what a web page has set
        self.files: list[dict] = dock_tools.files()  # that came with the message: `name`, `type`, `size` and `path`
        self.tools: list[dict] = dock_tools.offered  # of its MCP servers: `name`, `server`, `description` and `schema`
        self.memory: Store | None = memory  # persistent per-agent key-value memory (Data -> Memory)
        self._emit = emit
        self._steps, self._gave = 0, None
        self._shown, self._used, self._given = dict(self.page), 0, False

    def step(self, name: str, got=None) -> None:
        """Says what the function does now. The step before it is done. `got`, what goes into it, is kept unless agent.yaml has `record: false`."""
        name = " ".join(str(name).split())[:200]
        if not name:
            raise ValueError("A step needs a name")
        self._end("done")
        self._steps, self._gave = self._steps + 1, None
        step = f"step-{self._steps}"
        Latest.step = step
        self._emit({"type": "step", "node": name, "id": step, "path": step, "state": "running", "got": got})

    def gave(self, value) -> None:
        """What came out of the step. Kept unless agent.yaml has `record: false`."""
        self._gave = value

    def use(self, tool: str, **arguments) -> str:
        """Uses a tool of an MCP server and returns its answer as text. In an async function: `await asyncio.to_thread(context.use, …)`."""
        return self._kept(tool, arguments, lambda: dock_tools.use_and_wait(tool, arguments))

    def look(self, tool: str, **arguments) -> tuple[str, list[dict]]:
        """The same, with the pictures in the answer: `type`, such as image/png, and `data` in base64. In the text, `[picture …]` is their place."""
        answer = self.use(tool, **arguments)
        return answer, dock_tools.pictures_in(answer)

    def ask_agent(self, agent: str, message, files: list[str] = ()) -> str:
        """Asks another agent that is listed under `agents` in agent.yaml, and returns its reply. `message` is a text, or an object for an agent that takes one.
        `files` are names of files it gets too."""
        return self._kept(*dock_tools.asking(agent, message), lambda: dock_tools.ask_agent_and_wait(agent, message, files))

    def file(self, path, name: str | None = None) -> None:
        """Gives the person a file from the agent's folder or the temporary folder. It is copied at once. `name` is what the person sees."""
        dock_tools.give_file_and_wait(path, name)
        self._given = True

    def show(self, name: str, value) -> None:
        """Shows a value on a web page that talks over AG-UI, when agent.yaml has the name in `state` under `shows`. The same name again replaces it."""
        self._shown = {**self._shown, name: value}
        self._emit({"type": "state", "values": self._shown})

    def think(self, text: str) -> None:
        """What a model thinks before it answers, in pieces. The page of agent-dock shows it, and a web page with `reasoning: true` under `shows`."""
        self._emit({"type": "thought", "text": str(text)})

    def used(self, name: str, arguments: dict, result) -> None:
        """Says that the function used a tool of its own. A page sees it when agent.yaml has the name in `tools` under `shows`."""
        if dock_tools.shown(name):
            self._used += 1
            self._emit({"type": "used", "id": f"used-{self._used}", "name": name, "arguments": arguments, "result": result})

    def _kept(self, name: str, arguments: dict, use) -> str:
        key = object()
        Latest.calls.begin(key, name, lambda: arguments, Latest.step, "tool")
        try:
            answer = use()
        except Exception as error:
            Latest.calls.end(key, lambda text=str(error): text, state="failed")
            raise
        Latest.calls.end(key, lambda: str(answer), state="done" if getattr(answer, "ok", True) else "failed")
        return answer

    def _end(self, state: str) -> None:
        if self._steps:
            self._emit({"type": "node", "id": f"step-{self._steps}", "state": state, "gave": self._gave})


def text(value, returns: bool = False) -> str:
    if value is None:
        raise Problem("The function returned nothing. Return the reply as text, or yield it in pieces")
    if returns and isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, default=str)
    if not isinstance(value, str):
        raise Problem(f"The reply must be text, not {type(value).__name__}")
    return value


class Adapter:
    async def load(self, config: dict) -> dict:
        sys.path.insert(0, config["agent_dir"])  # already the working directory
        self.returns = bool(config.get("returns"))
        self.memory = Store(config["store"]) if config.get("store") else None
        _dock_way_out.change(CHANGES)  # before its code imports them
        module, _, name = config["entry"].partition(":")
        self.function = getattr(importlib.import_module(module), name, None)
        if not callable(self.function):
            raise Problem(f"entry '{config['entry']}' must be a function")
        try:
            inspect.signature(self.function).bind("message", "context")
        except TypeError:
            raise Problem(f"The function '{name}' must take two arguments: message and context") from None
        return {
            "input": "message", "output": "what the function returns", "inputs": ["message"], "outputs": ["text"],
            "abilities": ["stream", "steps", "models", "history"],
        }

    async def run(self, request: dict, emit) -> None:
        context, pieces = Context(request, emit, self.memory), []
        Latest.calls, Latest.step = Calls(emit, request), None

        def piece(value) -> None:
            if value := text(value):
                pieces.append(value)
                emit({"type": "token", "text": value})

        def work():
            result = self.function("\n\n".join(m["text"] for m in request["messages"]), context)
            if not inspect.isgenerator(result):
                return result
            for value in result:
                piece(value)
            return ""

        try:
            # In a thread, as it may block. Stop ends this process, which has no other run.
            result = await asyncio.to_thread(work)
            if inspect.isasyncgen(result):
                async for value in result:
                    piece(value)
                result = ""
            elif inspect.isawaitable(result):
                result = await result
            result = "" if result is None and context._given and not self.returns else text(result, self.returns)
        except BaseException:
            context._end("failed")
            raise
        context._end("done")
        streamed = "".join(pieces)
        emit({"type": "done", "reply": streamed or result, "streamed": streamed, "usage": None})
