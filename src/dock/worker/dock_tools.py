"""The tools of the agent's MCP servers, as they are listed under `mcp` in agent.yaml.

An agent's own code may use this file:

    from dock_tools import mcp_tools

    TOOLS = [my_tool, *mcp_tools("github")]     # LangChain tools, for a LangGraph agent

A picture in an answer stays here, and the answer has `[picture <id>]` in its place. The adapters show the latest of them to the
model with each request (`to_show`), so that saved conversations hold words only. Pictures that came with a message work the same way.

`files()` lists what came with the message, and `give_file(path)` gives the person a file. For code that is not async: `give_file_and_wait`.

agent-dock is connected to the servers, runs the tool, and asks the person first where agent.yaml says so.
Imports the standard library only; a framework is imported by the function that needs it.
"""

from __future__ import annotations

import asyncio
import base64
import collections
import concurrent.futures
import contextvars
import itertools
import os
import re
import sys
import threading
from pathlib import Path

offered: list[dict] = []  # `name`, `server`, `description` and `schema` of each tool
shows: dict[str, list[str]] = {"state": [], "tools": []}  # what agent.yaml lets a page see
returning = ""  # what a model has to know about the object that it replies with
running: set[str] = set()
current: contextvars.ContextVar[str | None] = contextvars.ContextVar("dock_run_id", default=None)
_waiting: dict[str, tuple[str, concurrent.futures.Future]] = {}
_numbers = itertools.count(1)
_lock = threading.Lock()
_send = None

MARK = re.compile(r"\[picture ([0-9a-f]{12})\]")
SHOWN = 8  # how many pictures a model gets with one request: the latest
KEPT = 100_000_000  # characters of pictures this process keeps
_pictures: collections.OrderedDict[str, dict] = collections.OrderedDict()  # id -> `type`, such as image/png, and `data` in base64


files_folder = ""  # where the files of messages are: a folder for each run
_files: dict[str, list[dict]] = {}  # of the messages that are being answered, by run
SHOWABLE = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg", b"GIF8": "image/gif", b"RIFF": "image/webp", b"%PDF": "application/pdf"}


class Answer(str):
    """What a tool answered. `ok` is False when it failed or was not allowed."""

    ok = True


class Stopped(Exception):
    """The run was stopped while it waited for a tool."""


def start(send) -> None:
    global _send
    _send = send


def take(result: dict) -> None:
    """The service answers a call."""
    with _lock:
        _, future = _waiting.pop(result["id"], (None, None))
        for picture in result.get("pictures") or [] if future else []:
            _pictures[picture["id"]] = {"type": picture["type"], "data": picture["data"]}
        while len(_pictures) > 1 and sum(len(p["data"]) for p in _pictures.values()) > KEPT:
            _pictures.popitem(last=False)
    if future is not None and not future.done():
        answer = Answer(result["text"] if result["ok"] else f"Error: {result['text']}")
        answer.ok = result["ok"]
        future.set_result(answer)


def end(run: str) -> None:
    """A run is over: nothing of it waits any more."""
    running.discard(run)
    _files.pop(run, None)
    with _lock:
        left = [key for key, (of, _) in _waiting.items() if of == run]
        futures = [_waiting.pop(key)[1] for key in left]
    for future in futures:
        if not future.done():
            future.set_exception(Stopped("The run was stopped"))


def this_run() -> str | None:
    return current.get() or (next(iter(running)) if len(running) == 1 else None)


def request(name: str, arguments: dict, run: str | None = None, **more) -> tuple[str, concurrent.futures.Future]:
    if (run := run or this_run()) is None:
        raise RuntimeError(f"The tool {name} can only be used while the agent answers a message")
    if (practice := sys.modules.get("_dock_practice")) and practice.current:
        return "", practice.answered(name, arguments)
    return ask_service({"type": "call", "name": name, "arguments": arguments, **more}, run)


def ask_service(message: dict, run: str) -> tuple[str, concurrent.futures.Future]:
    key, future = f"call-{next(_numbers)}", concurrent.futures.Future()
    with _lock:
        _waiting[key] = (run, future)
    _send({"run": run, "id": key, **message})
    return key, future


def give_up(key: str) -> None:
    """Nobody waits for the result any more, so a person should not be asked about it."""
    with _lock:
        known = _waiting.pop(key, None)
    if known:
        _send({"run": known[0], "type": "uncall", "id": key})


async def use(name: str, arguments: dict, run: str | None = None, **more) -> str:
    """Uses a tool and returns its answer as text. One that failed or was not allowed starts with `Error:`."""
    return await answered(*request(name, arguments, run, **more))


async def answered(key: str, future: concurrent.futures.Future) -> str:
    try:
        return await asyncio.wrap_future(future)
    except asyncio.CancelledError:
        give_up(key)
        raise


def use_and_wait(name: str, arguments: dict, **more) -> str:
    """The same for code that is not async."""
    return request(name, arguments, **more)[1].result()


def of(*servers: str) -> list[dict]:
    """The offered tools of these servers, or of all."""
    if missing := set(servers) - {tool["server"] for tool in offered}:
        print(f"agent.yaml allows no tool of the MCP server {', '.join(sorted(missing))}", flush=True)
    return [tool for tool in offered if not servers or tool["server"] in servers]


def permission(question: str) -> dict:
    """What is sent with a question that a yes or a no answers: buttons where there are some, and words where there are not."""
    return {"question": f"{question} (yes or no)",
            "ask": {"text": question, "step": None, "choices": [{"name": "Allow", "kind": "allow_once"}, {"name": "Do not allow", "kind": "reject_once"}]}}


def shown(name: str) -> bool:
    """Whether a page may see what this tool of the agent itself gets and answers. Those of MCP servers go through the service, which knows it."""
    return name in shows["tools"] and all(name != tool["name"] for tool in offered)


# ---------- other agents ----------


def asking(agent: str, message) -> tuple[str, dict]:
    """The tool that asks another agent, and what it gets."""
    name = next((tool["name"] for tool in offered if tool["server"] == "agents" and tool.get("tool") == agent), None)
    if name is None:
        raise RuntimeError(f"There is no agent {agent} that this one may ask. Add it to agents in agent.yaml")
    return name, message if isinstance(message, dict) else {"message": str(message)}


def answer_from(answer: Answer) -> str:
    if not answer.ok:
        raise RuntimeError(answer.removeprefix("Error: "))
    return str(answer)


async def ask_agent(agent: str, message, files: list[str] = ()) -> str:
    """Asks another agent that is listed under `agents` in agent.yaml, and returns its reply. `message` is a text, or an object for an agent that takes one.

    It sees nothing of this conversation, so the message has to say all it needs. `files` are names of files it gets too: of this message, or
    given to the person before. Raises when it could not answer."""
    return answer_from(await use(*asking(agent, message), **({"files": list(files)} if files else {})))


def ask_agent_and_wait(agent: str, message, files: list[str] = ()) -> str:
    """The same for code that is not async."""
    return answer_from(use_and_wait(*asking(agent, message), **({"files": list(files)} if files else {})))


# ---------- files ----------


def begin(run: str, messages: list[dict]) -> None:
    running.add(run)
    _files[run] = [file for message in messages for file in message.get("files") or []]


def files() -> list[dict]:
    """The files that came with the message: `name`, `type`, `size`, and the `path` where your code can read each."""
    return [{key: file[key] for key in ("name", "type", "size", "path")} for file in _files.get(this_run() or "", [])]


def giving(path, name: str | None, run: str | None = None) -> tuple[str, concurrent.futures.Future]:
    if (run := run or this_run()) is None:
        raise RuntimeError("A file can only be given while the agent answers a message")
    return ask_service({"type": "file", "path": os.path.abspath(path), **({"name": str(name)} if name else {})}, run)


async def give_file(path, name: str | None = None, run: str | None = None) -> str:
    """Gives the person a file from the agent's folder or the temporary folder. It is copied at once, so it may be deleted then. Raises when that is not possible."""
    return answer_from(await answered(*giving(path, name, run)))


def give_file_and_wait(path, name: str | None = None) -> str:
    """The same for code that is not async."""
    return answer_from(giving(path, name)[1].result())


def with_files(text: str, files: list[dict]) -> str:
    """The message with its text files in it. A picture or a PDF has a mark in its place, and the model gets it with each request."""
    parts = [text]
    for file in files:
        if file.get("text"):
            content = Path(file["path"]).read_text(encoding="utf-8-sig")
            fence = "`" * max(3, 1 + max(map(len, re.findall("`+", content)), default=0))
            parts.append(f"File {file['name']}:\n{fence}\n{content.rstrip()}\n{fence}")
        elif file["type"].startswith("image/") or file["type"] == "application/pdf":
            parts.append(f"File {file['name']}: [picture {file['id']}]")
        else:
            parts.append(f"File {file['name']} ({file['type']}, {file['size']} bytes)")
    return "\n\n".join(parts)


def picture(key: str) -> dict | None:
    """One from a tool, or one that came with a message. The latter are files, so that they are still there after a restart."""
    if key in _pictures or not files_folder:
        return _pictures.get(key)
    try:
        data = next(Path(files_folder).glob(f"*/{key}.*")).read_bytes()
    except (StopIteration, OSError):
        return None
    kind = next((kind for begin, kind in SHOWABLE.items() if data.startswith(begin) and (begin != b"RIFF" or data[8:12] == b"WEBP")), None)
    return {"type": kind, "data": base64.b64encode(data).decode()} if kind else None


# ---------- pictures ----------


def pictures_in(text: str) -> list[dict]:
    """The pictures of an answer that are still here."""
    return [found for key in dict.fromkeys(MARK.findall(text)) if (found := picture(key))]


def unseen(text: str) -> str:
    """The same answer for a model that cannot see."""
    return MARK.sub("[a picture, which this model cannot see]", text)


def sees(model: str | None) -> bool | None:
    """Whether a model takes pictures. None: that is not known here."""
    name = (model or "").lower()
    if "deepseek" in name:  # it refuses the whole request otherwise
        old = name.endswith(("deepseek-chat", "deepseek-reasoner"))  # their provider answers these with deepseek-flash
        return old or any(word in name for word in ("flash", "vision", "-vl", "ocr"))
    return None


def to_show(texts: list[str | None]) -> dict[int, list[tuple[str, dict]]]:
    """Which pictures a model gets, and after which message. `texts` has the answer of a tool, or what a person sent, for each message, or None.

    They come after all answers that belong together, as providers want no other message between those."""
    places, seen = [], set()
    for at, text in enumerate(texts):
        for key in MARK.findall(text or ""):
            if key not in seen:
                seen.add(key)
                while at + 1 < len(texts) and texts[at + 1] is not None:
                    at += 1
                places.append((at, key))
    found: dict[int, list] = {}
    left = SHOWN
    for at, key in reversed(places):
        if left and (one := picture(key)):
            left -= 1
            found.setdefault(at, []).insert(0, (f"[picture {key}]", one))
    return found


def as_urls(shown: list[tuple[str, dict]]) -> list[dict]:
    """Pictures the way most libraries take them."""
    return [part for name, picture in shown for part in ({"type": "text", "text": name}, {
        "type": "file", "source_type": "base64", "mime_type": picture["type"], "data": picture["data"], "filename": "file.pdf",
    } if picture["type"] == "application/pdf" else {"type": "image_url", "image_url": {"url": f"data:{picture['type']};base64,{picture['data']}"}})]


def for_provider(provider: str, shown: list[tuple[str, dict]]) -> list[dict]:
    """The same for libraries that pass a message on as it is: each provider has its own way to write a picture and a PDF."""
    parts = []
    for name, one in shown:
        pdf, kind, data = one["type"] == "application/pdf", one["type"], one["data"]
        if provider in ("gemini", "google"):
            parts += [{"text": name}, {"inlineData": {"mimeType": kind, "data": data}}]
        elif provider == "bedrock":
            source = {"bytes": base64.b64decode(data)}
            parts += [{"text": name}, {"document": {"format": "pdf", "name": "file", "source": source}} if pdf else {"image": {"format": kind.partition("/")[2], "source": source}}]
        elif not pdf:  # also for Anthropic, where CrewAI writes it anew
            parts += as_urls([(name, one)])
        elif provider == "anthropic":
            parts += [{"type": "text", "text": name}, {"type": "document", "source": {"type": "base64", "media_type": kind, "data": data}}]
        else:
            parts += [{"type": "text", "text": name}, {"type": "file", "file": {"filename": "file.pdf", "file_data": f"data:{kind};base64,{data}"}}]
    return parts


def show_to_langchain() -> None:
    """Every chat model of LangChain turns its input into messages in one place. There it gets the pictures."""
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import HumanMessage
    from langchain_core.prompt_values import ChatPromptValue

    before = getattr(BaseChatModel, "_convert_input", None)
    if before is None or hasattr(before, "of_dock"):
        return

    def convert(self, value):
        prompt = before(self, value)
        messages = prompt.to_messages()
        if any(m.type == "human" and isinstance(m.content, list) and m.content and isinstance(m.content[0], dict) and MARK.fullmatch(str(m.content[0].get("text"))) for m in messages):
            return prompt  # one request can come by here twice
        texts = [m.content if isinstance(m.content, str) and (m.type == "tool" or m.type == "human" and MARK.search(m.content)) else None for m in messages]
        if not any(MARK.search(text or "") for text in texts):
            return prompt
        able = sees(getattr(self, "model_name", None) or getattr(self, "model", None))
        if able is None:
            able = (getattr(self, "profile", None) or {}).get("image_inputs") is not False
        if not able:
            return ChatPromptValue(messages=[m if text is None else m.model_copy(update={"content": unseen(text)}) for m, text in zip(messages, texts)])
        shown = to_show(texts)
        return ChatPromptValue(messages=[one for at, m in enumerate(messages) for one in (m, *([HumanMessage(as_urls(shown[at]))] if at in shown else []))])

    convert.of_dock = True
    BaseChatModel._convert_input = convert


def mcp_tools(*servers: str) -> list:
    """The tools of these MCP servers, or of all, for LangChain and LangGraph."""
    from langchain_core.tools import StructuredTool

    show_to_langchain()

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
