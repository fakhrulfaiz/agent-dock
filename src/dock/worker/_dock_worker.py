"""One agent's process. Speaks JSON lines with the service on stdin/stdout.

Runs inside the agent's own environment, so it imports only the standard library
and what the framework adapter needs. Framework code lives in the adapter:
`load(config) -> info`, `await run(request, emit)`, `await close()`.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextvars
import dataclasses
import importlib
import importlib.metadata
import inspect
import json
import os
import signal
import sys
import threading
import time
import traceback

import _dock_way_out
import _dock_folders
import dock_tools

PROTOCOL = 1  # of docs/design/contract.md; the service has the same number
CANCEL_GRACE = 5.0
MAX_SEEN = 200_000  # characters of one value that a page may see
MAX_SHOWN = 20_000  # characters of what went in or out of a step; the service has the same number
HOME_FOLDER = os.getcwd()  # the agent's folder; its code may change the working directory

current_run: contextvars.ContextVar[set | None] = contextvars.ContextVar("dock_run", default=None)


class TrackingExecutor(concurrent.futures.ThreadPoolExecutor):
    """Remembers which threads each run started: cancelling asyncio does not stop them."""

    def submit(self, fn, /, *args, **kwargs):
        future = super().submit(fn, *args, **kwargs)
        futures = current_run.get()
        if futures is not None:
            futures.add(future)
        return future


def die() -> None:
    """Ends this process and everything it started."""
    if hasattr(os, "killpg"):
        try:
            os.killpg(os.getpid(), signal.SIGKILL)  # we lead our own group
        except OSError:
            pass
    # On Windows the service ends the rest, and Windows does when the service is gone.
    os._exit(1)


def main() -> None:
    # Keep the protocol pipes private: agent code may print() or read stdin.
    commands = os.fdopen(os.dup(0), "r", encoding="utf-8")
    replies = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.dup2(2, 1)
    sys.stdout.reconfigure(line_buffering=True)  # what the agent prints is in the log at once, not lost at the end
    write_lock = threading.Lock()

    def send(message: dict) -> None:
        with write_lock:
            replies.write(json.dumps(message) + "\n")
            replies.flush()

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.set_default_executor(TrackingExecutor(max_workers=32))
    inbox: asyncio.Queue = asyncio.Queue()

    def read() -> None:
        # A thread, so the parent's death is noticed even while the loop is blocked.
        for line in commands:
            command = json.loads(line)
            if command["op"] == "result":  # here, as agent code may hold up the loop while it waits for this
                dock_tools.take(command)
            else:
                loop.call_soon_threadsafe(inbox.put_nowait, command)
        die()

    dock_tools.start(send)
    _dock_way_out.use()
    threading.Thread(target=read, daemon=True).start()
    loop.run_until_complete(serve(inbox, send))


async def serve(inbox: asyncio.Queue, send) -> None:
    adapter = None
    runs: dict[str, tuple[asyncio.Task, set]] = {}
    background: set[asyncio.Task] = set()
    while True:
        command = await inbox.get()
        op = command["op"]
        if op == "load":
            try:
                if command.get("protocol") != PROTOCOL:
                    raise RuntimeError("agent-dock was updated while it ran. Restart it")
                dock_tools.offered[:] = command.get("tools") or []
                dock_tools.shows.update(command.get("shows") or {})
                dock_tools.returning = command.get("returning") or ""
                dock_tools.files_folder = command.get("files") or ""
                kept = os.path.join(command["agent_dir"], "src")
                if os.path.isdir(kept) and not os.path.exists(os.path.join(kept, "__init__.py")):
                    sys.path.insert(0, kept)  # as many projects do, which name their modules without `src`
                _dock_folders.use(command["agent_dir"])
                if command.get("stand_ins"):
                    import _dock_stand_ins

                    _dock_stand_ins.use(command["stand_ins"])
                if command.get("practice") is not None:
                    import _dock_practice

                    _dock_practice.use(command["practice"])
                module = adapter_of(command)
                adapter = module.Adapter()
                info = await adapter.load(command)
                send({"type": "loaded", "ok": True, "protocol": PROTOCOL, **info})
            except Exception as error:
                traceback.print_exc()
                send({
                    "type": "loaded", "ok": False, "protocol": PROTOCOL, "problem": describe(error, command),
                    "where": where(error, HOME_FOLDER), "broken": broken(error, command),
                })
        elif op == "describe":
            try:
                view = adapter.describe()
                send({"type": "described", "view": await view if inspect.isawaitable(view) else view})
            except Exception as error:
                traceback.print_exc()
                send({"type": "described", "problem": describe(error, command)})
        elif op == "offered":  # while runs go on
            waiting = asyncio.create_task(offered(adapter, command, send))
            background.add(waiting)
            waiting.add_done_callback(background.discard)
        elif op == "run":
            run_id = command["run"]
            futures: set = set()
            context = contextvars.copy_context()
            context.run(current_run.set, futures)
            context.run(dock_tools.current.set, run_id)
            dock_tools.begin(run_id, command["messages"])
            task = asyncio.create_task(run(adapter, command, send), context=context)
            runs[run_id] = (task, futures)
            task.add_done_callback(lambda done, key=run_id: done.cancelled() or runs.pop(key, None))
            task.add_done_callback(lambda done, key=run_id: dock_tools.end(key))
        elif op == "cancel":
            waiting = asyncio.create_task(cancel(command["run"], runs, send))
            background.add(waiting)
            waiting.add_done_callback(background.discard)


async def offered(adapter, command: dict, send) -> None:
    try:
        send({"type": "offered", "servers": await adapter.offered()})
    except Exception as error:
        traceback.print_exc()
        send({"type": "offered", "problem": describe(error, command)})


async def run(adapter, command: dict, send) -> None:
    run_id = command["run"]

    def emit(event: dict) -> None:
        if event["type"] in ("done", "interrupt", "error") and command.get("practice"):
            send({"run": run_id, **sys.modules["_dock_practice"].current.report()})
        if event["type"] == "node":  # by the clock that times its models too, so that they stay in order when agent-dock is busy
            event = {**event, "when": time.time()}
        if tries := event.get("tries"):
            event = {**event, "tries": [hide(text, command)[:300] for text in tries]}
        if event["type"] != "trace" and ("got" in event or "gave" in event):  # what went in and out of a step leaves only when agent.yaml says so
            kept = {name: event[name] for name in ("got", "gave") if command.get("record") and event.get(name) is not None}
            event = {name: value for name, value in event.items() if name not in ("got", "gave")}
            event |= {name: hide(plain(value), command)[:MAX_SHOWN + 1] for name, value in kept.items()}
        if event["type"] == "trace":
            if not command.get("record"):
                return
            if event.get("gave") is not None and not isinstance(event["gave"], str):
                event = {**event, "json": True}  # so that a practice run gives back the same and not its text
            event = {name: cleaned(value, command) if name in ("got", "gave") else value for name, value in event.items() if value is not None}
        if event["type"] == "state" and (event := chosen(event["values"], command)) is None:
            return
        if event["type"] == "thought":
            event = {**event, "text": hide(event["text"], command)}
        if (work := event.get("work")) and work.get("output"):
            event = {**event, "work": {**work, "output": hide(work["output"], command)}}
        if event["type"] == "used":
            event = {**event, **({"arguments": seen(event["arguments"], command)} if "arguments" in event else {}),
                     **({"result": hide(plain(event["result"]), command)[:MAX_SEEN]} if "result" in event else {})}
        send({"run": run_id, **event})

    command["seen"] = lambda value: seen(value, command)  # as a page has it
    try:
        if getattr(adapter, "FILES_IN_MESSAGE", False):
            for message in command["messages"]:
                if message.get("files"):
                    message["text"] = await asyncio.to_thread(dock_tools.with_files, message["text"], message["files"])
        await adapter.run(command, emit)
    except asyncio.CancelledError:
        raise
    except BaseException as error:  # agent code may raise anything, SystemExit included
        traceback.print_exc()
        emit({"type": "error", "message": describe(error, command), "where": where(error, HOME_FOLDER)})


async def cancel(run_id: str, runs: dict, send) -> None:
    task, futures = runs.get(run_id, (None, set()))
    clean = True
    if task is not None:
        dock_tools.end(run_id)  # a thread may be waiting for a tool
        task.cancel()
        deadline = time.monotonic() + CANCEL_GRACE
        while time.monotonic() < deadline and not (task.done() and all(f.done() for f in list(futures))):
            await asyncio.sleep(0.02)
        clean = task.done() and all(f.done() for f in list(futures))
        runs.pop(run_id, None)
    send({"run": run_id, "type": "cancelled", "clean": clean})


def describe(error: BaseException, command: dict) -> str:
    """The first line of an error, without the values of the agent's variables."""
    name = command.get("name", "The agent")
    if isinstance(error, KeyError) and error.args:
        key = error.args[0]
        if isinstance(key, str) and key.isupper() and "_" in key and key not in os.environ:
            return f"{name} needs {key}"
    module = str(command.get("entry") or "").partition(":")[0]
    if isinstance(error, ModuleNotFoundError) and error.name and f"{module}.".startswith(f"{error.name}."):
        return f"No agent was found: entry '{command['entry']}' names {module.replace('.', '/')}.py, which is not there"
    if unset := settings_without(error):
        return f"{name} needs {', '.join(unset)}"
    lines = str(error).strip().splitlines()
    return hide(lines[0] if lines else type(error).__name__, command)[:500]


def settings_without(error: BaseException) -> list[str]:
    """The variables that a class of settings (pydantic-settings) did not find. Its own words only say how many."""
    settings = sys.modules.get("pydantic_settings")
    if settings is None or type(error).__name__ != "ValidationError" or not hasattr(error, "errors"):
        return []
    classes, waiting = {}, [settings.BaseSettings]
    while waiting:
        for one in waiting.pop().__subclasses__():
            classes[one.__name__] = one
            waiting.append(one)
    if (made := classes.get(getattr(error, "title", ""))) is None:
        return []
    prefix = made.model_config.get("env_prefix") or ""
    names = [str(one["loc"][0]) for one in error.errors(include_input=False) if one["type"] == "missing" and one["loc"]]
    return [(f"{prefix}{name}" if name in made.model_fields and made.model_fields[name].validation_alias is None else name).upper() for name in names]


def seen(value, command: dict):
    """A value as JSON, without the values of the agent's variables."""
    try:
        return json.loads(hide(json.dumps(value, ensure_ascii=False, default=simple), command))
    except Exception:  # see plain
        return None


def chosen(values: dict, command: dict) -> dict | None:
    """The fields of the state that agent.yaml names under `shows`, for a page. None when nothing of them is there."""
    found = {name: seen(values[name], command) for name in dock_tools.shows["state"] if name in values}
    for name in [name for name, value in found.items() if len(json.dumps(value)) > MAX_SEEN]:
        print(f"{name} is too large to be shown on a page", flush=True)
        del found[name]
    return {"type": "state", "values": found} if found else None


def plain(value) -> str:
    """Anything a framework hands from step to step, as text for a person."""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, indent=2, default=simple)
    except Exception:  # keys that are no text, something in a circle, or code of the agent that fails
        return f"({type(value).__name__}, which cannot be shown)"


def simple(value):
    if isinstance(value, (set, frozenset)):
        return list(value)
    if hasattr(value, "type") and hasattr(value, "content"):  # a message; the rest of it is of no use here
        return {"type": value.type, "content": value.content, **({"tool_calls": value.tool_calls} if getattr(value, "tool_calls", None) else {})}
    if hasattr(value, "model_dump"):
        return value.model_dump(exclude_none=True)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field.name: getattr(value, field.name) for field in dataclasses.fields(value)}
    return str(value)


def hide(text: str, command: dict) -> str:
    for variable in command.get("env", []):
        value = os.environ.get(variable, "")
        if len(value) >= 6:
            text = text.replace(value, "***")
    return text


def cleaned(value, command: dict):
    """What went in or out of a call: messages as they are, anything else as text. Both without the values of the agent's variables."""
    if not (isinstance(value, list) and value and isinstance(value[0], dict) and "role" in value[0]):
        return hide(plain(value), command)[:MAX_SHOWN + 1]

    def clean(one):
        if isinstance(one, str):
            return hide(one, command)
        if isinstance(one, dict):
            return {hide(str(name), command): clean(some) for name, some in one.items()}
        if isinstance(one, (list, tuple)):
            return [clean(some) for some in one]
        return one if one is None or isinstance(one, (bool, int, float)) else hide(plain(one), command)

    return clean(value)


def adapter_of(command: dict):
    """The code of agent-dock for its framework. None of the agent's own code runs yet, so what fails here is the version of a package."""
    try:
        return importlib.import_module(command["adapter"])
    except ImportError as error:
        found = []
        for one in command.get("made_with") or []:
            name, _, wanted = one.partition("==")
            name = name.partition("[")[0]
            try:
                there = f"has {importlib.metadata.version(name)}"
            except importlib.metadata.PackageNotFoundError:
                there = "does not have it"
            found.append(f"{name} {wanted} (this agent {there})")
        if not found:
            raise
        raise ImportError(f"The packages of this agent do not fit agent-dock, which works with {', '.join(found)}. Change that in pyproject.toml. What failed: {error}") from error


def broken(error: BaseException, command: dict) -> bool:
    """Whether its code has to change, whatever values it gets. A problem that shows a value or the name of one is not of that kind."""
    text = str(error)
    if any(name in text or (len(value := os.environ.get(name, "")) >= 6 and value in text) for name in command.get("env", [])):
        return False
    # The adapters raise `Problem` when the entry is not what their framework needs.
    return isinstance(error, (ImportError, SyntaxError, NameError, FileNotFoundError)) or type(error).__name__ == "Problem" or "running event loop" in text


def where(error: BaseException, directory: str) -> dict | None:
    """The last line of the agent's own files an error went through."""
    root = os.path.realpath(directory) + os.sep
    places = [(f.filename, f.lineno) for f in traceback.extract_tb(error.__traceback__)]
    if isinstance(error, SyntaxError) and error.filename:
        places.append((error.filename, error.lineno))
    for name, line in reversed(places):
        path = os.path.realpath(name)
        if path.startswith(root) and ".venv" not in path[len(root):].split(os.sep):
            return {"file": path[len(root):].replace(os.sep, "/"), "line": line or 1}
    return None


if __name__ == "__main__":
    main()
