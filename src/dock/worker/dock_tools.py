"""The tools of the agent's MCP servers, as they are listed under `mcp` in agent.yaml.

An agent's own code may use this file:

    from dock_tools import mcp_tools

    TOOLS = [my_tool, *mcp_tools("github")]     # LangChain tools, for a LangGraph agent

agent-dock is connected to the servers, runs the tool, and asks the person first where agent.yaml says so.
Imports the standard library only; a framework is imported by the function that needs it.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextvars
import itertools
import threading

offered: list[dict] = []  # `name`, `server`, `description` and `schema` of each tool
running: set[str] = set()
current: contextvars.ContextVar[str | None] = contextvars.ContextVar("dock_run_id", default=None)
_waiting: dict[str, tuple[str, concurrent.futures.Future]] = {}
_numbers = itertools.count(1)
_lock = threading.Lock()
_send = None


class Stopped(Exception):
    """The run was stopped while it waited for a tool."""


def start(send) -> None:
    global _send
    _send = send


def take(result: dict) -> None:
    """The service answers a call."""
    with _lock:
        _, future = _waiting.pop(result["id"], (None, None))
    if future is not None and not future.done():
        future.set_result(result["text"] if result["ok"] else f"Error: {result['text']}")


def end(run: str) -> None:
    """A run is over: nothing of it waits any more."""
    running.discard(run)
    with _lock:
        left = [key for key, (of, _) in _waiting.items() if of == run]
        futures = [_waiting.pop(key)[1] for key in left]
    for future in futures:
        if not future.done():
            future.set_exception(Stopped("The run was stopped"))


def request(name: str, arguments: dict, run: str | None = None) -> tuple[str, concurrent.futures.Future]:
    run = run or current.get() or (next(iter(running)) if len(running) == 1 else None)
    if run is None:
        raise RuntimeError(f"The tool {name} can only be used while the agent answers a message")
    key, future = f"call-{next(_numbers)}", concurrent.futures.Future()
    with _lock:
        _waiting[key] = (run, future)
    _send({"run": run, "type": "call", "id": key, "name": name, "arguments": arguments})
    return key, future


def give_up(key: str) -> None:
    """Nobody waits for the result any more, so a person should not be asked about it."""
    with _lock:
        known = _waiting.pop(key, None)
    if known:
        _send({"run": known[0], "type": "uncall", "id": key})


async def use(name: str, arguments: dict, run: str | None = None) -> str:
    """Uses a tool and returns its answer as text. One that failed or was not allowed starts with `Error:`."""
    key, future = request(name, arguments, run)
    try:
        return await asyncio.wrap_future(future)
    except asyncio.CancelledError:
        give_up(key)
        raise


def use_and_wait(name: str, arguments: dict) -> str:
    """The same for code that is not async."""
    return request(name, arguments)[1].result()


def of(*servers: str) -> list[dict]:
    """The offered tools of these servers, or of all."""
    if missing := set(servers) - {tool["server"] for tool in offered}:
        print(f"agent.yaml allows no tool of the MCP server {', '.join(sorted(missing))}", flush=True)
    return [tool for tool in offered if not servers or tool["server"] in servers]


def mcp_tools(*servers: str) -> list:
    """The tools of these MCP servers, or of all, for LangChain and LangGraph."""
    from langchain_core.tools import StructuredTool

    def one(tool: dict) -> StructuredTool:
        name = tool["name"]

        async def later(**arguments) -> str:
            return await use(name, arguments)

        def now(**arguments) -> str:
            return use_and_wait(name, arguments)

        return StructuredTool.from_function(func=now, coroutine=later, name=name, description=tool["description"], args_schema=tool["schema"])

    return [one(tool) for tool in of(*servers)]


def described(tool: dict) -> dict:
    """A tool as the picture shows it."""
    properties = tool["schema"].get("properties") or {}
    return {"name": tool["name"], "description": tool["description"], "args": [
        {"name": name, "type": str(about.get("type", "any")), "description": str(about.get("description", "")),
         "default": repr(about["default"]) if "default" in about else None}
        for name, about in properties.items() if isinstance(about, dict)
    ]}
