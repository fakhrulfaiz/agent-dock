"""A harness that is a program of its own, spoken to over the Agent Client Protocol: an editor or another host starts it and draws what it does.

JSON-RPC lines over standard input and output, version 1 of https://agentclientprotocol.com. The work is in dock.terminal, as for the full screen.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sys
import threading
from pathlib import Path

from dock import harness
from dock.process import AgentError
from dock.terminal import CHANGES, WORDS, Chat, Session, changed_text, hindrance, told

log = logging.getLogger("dock")

KINDS = {"read_file": "read", "ls": "search", "glob": "search", "grep": "search", "write_file": "edit", "edit_file": "edit", "delete": "delete", "execute": "execute", "write_todos": "think"}
YES_OR_NO = [{"optionId": "yes", "name": "Allow", "kind": "allow_once"}, {"optionId": "no", "name": "Do not allow", "kind": "reject_once"}]
SIGN_IN = -32000  # what the protocol has for it


class Wrong(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class Host:
    """The other side: what is sent to it, and what it answers."""

    def __init__(self, write) -> None:
        self.write, self.count, self.waiting = write, 0, {}

    def send(self, message: dict) -> None:
        self.write(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False) + "\n")

    async def ask(self, method: str, params: dict) -> dict:
        self.count += 1
        answer = self.waiting[self.count] = asyncio.get_running_loop().create_future()
        self.send({"id": self.count, "method": method, "params": params})
        return await answer

    def heard(self, message: dict) -> None:
        answer = self.waiting.pop(message.get("id"), None)
        if answer is not None and not answer.done():
            answer.set_result(message.get("result") or {})  # an error counts as no answer


class Talk:
    """One session of the host."""

    def __init__(self, host: Host, agents: Path, agent_id: str, folder: Path, state: Path) -> None:
        self.host, self.free = host, False  # changes files without asking, as the person said
        self.session = Session(agents, agent_id, folder, state, self.allowed, self.reach)
        self.titles: dict[str, str] = {}

    @property
    def id(self) -> str:
        return self.session.chat.id

    def tell(self, kind: str, /, **more) -> None:
        self.host.send({"method": "session/update", "params": {"sessionId": self.id, "update": {"sessionUpdate": kind, **more}}})

    async def permit(self, tool: dict, options: list[dict]) -> str | None:
        """The option that was chosen. None: the host was told to stop."""
        said = await self.host.ask("session/request_permission", {"sessionId": self.id, "toolCall": {"toolCallId": "question", "status": "pending", **tool}, "options": options})
        outcome = said.get("outcome") or {}
        return outcome.get("optionId") if outcome.get("outcome") == "selected" else None

    async def allowed(self, tool, arguments: dict) -> bool:
        return await self.permit({"title": f"{tool.server.name}: {tool.original}", "kind": "other", "rawInput": arguments}, YES_OR_NO) == "yes"

    async def reach(self, host: str, port: int) -> bool:
        return await self.permit({"title": f"Reach {host}:{port}, which is not on its list of sites", "kind": "fetch"}, YES_OR_NO) == "yes"

    def options(self) -> list[dict]:
        agent = self.session.agent()
        offered = list(dict.fromkeys(filter(None, (agent.model, *agent.models))))
        return [{"id": "model", "name": "Model", "category": "model", "type": "select", "currentValue": self.session.model or agent.model, "options": [{"value": one, "name": one} for one in offered]}] if len(offered) > 1 else []

    def skills(self) -> None:
        found = [one for one in harness.parts(self.session.agent())["parts"] if one["group"] == "skills" and one["on"]]
        self.tell("available_commands_update", availableCommands=[{"name": "undo", "description": "Put back the files that the last message changed"}, *({"name": one["name"], "description": one["about"], "input": {"hint": ""}} for one in found)])

    def began(self) -> dict:
        """What a session has from its start."""
        asyncio.get_running_loop().call_soon(self.skills)  # after the answer, so that the host knows the session
        return {"configOptions": found} if (found := self.options()) else {}

    async def prompt(self, text: str) -> str:
        """Why it ended."""
        if text.strip() == "/undo":
            self.say(self.take_back())
            return "end_turn"
        if text.startswith("/"):
            name, _, rest = text[1:].partition(" ")
            if any(one["key"] == f"skills/{name}" and one["on"] for one in harness.parts(self.session.agent())["parts"]):
                text = f"Use the skill {name}. {rest}".strip()
        if self.session.waits:  # it goes along as the answer to its last question, and the chat has to show it
            self.session.chats.add(self.session.chat, "you", text)
        message: str | None = text
        while message is not None:
            message, reason = await self.turn(message)
        return reason

    def take_back(self) -> str:
        if (turn := self.session.last_changes()) is None:
            return "No message in this chat changed a file"
        return told(*self.session.put_back(turn))

    async def turn(self, message: str) -> tuple[str | None, str]:
        """One run: the answer to its question, when it has one, and why it ended."""
        streamed = False
        events = self.session.say(message)
        async with contextlib.aclosing(events):
            async for event in events:
                kind = event["type"]
                if kind == "token":
                    streamed = True
                    self.say(event["text"])
                elif kind == "thought":
                    self.tell("agent_thought_chunk", content={"type": "text", "text": event["text"]})
                elif kind in ("step", "node"):
                    self.step(event)
                elif kind == "fenced":
                    self.say(f"\n\n{event['text']}\n\n")
                elif kind == "error":
                    raise Wrong(-32603, event["message"])
                elif kind == "stopped":
                    return None, "cancelled"
                elif kind == "done":
                    if not streamed and event["reply"]:
                        self.say(event["reply"])
                elif kind == "interrupt":
                    return await self.answer(event)
        return None, "end_turn"

    def say(self, text: str) -> None:
        self.tell("agent_message_chunk", content={"type": "text", "text": text})

    def step(self, event: dict) -> None:
        key, name = event["id"], event.get("tool")
        if event["state"] != "running":
            if key in self.titles and event["state"] in ("done", "failed"):
                self.tell("tool_call_update", toolCallId=key, status="completed" if event["state"] == "done" else "failed")
        elif name and key not in self.titles:
            about = event.get("about") or ""
            self.titles[key] = f"{event['node']}: {about}" if name == "task" else f"{WORDS.get(name, name)} {about.lstrip('/')}".strip()
            where = {"locations": [{"path": str(self.session.folder / about.lstrip("/"))}]} if name in {"read_file", *CHANGES} and about else {}
            self.tell("tool_call", toolCallId=key, title=self.titles[key], kind=KINDS.get(name, "other"), status="in_progress", **where)
        if plan := event.get("plan"):
            self.tell("plan", entries=[{"content": str(one.get("content", "")), "priority": "medium", "status": one.get("status", "pending")} for one in plan if isinstance(one, dict)])

    async def answer(self, event: dict) -> tuple[str | None, str]:
        actions = event.get("actions") or []
        if actions:
            changes = all(one["name"] in CHANGES for one in actions)
            if changes and self.free:
                return "yes", "end_turn"
            shown = []
            for one in actions:
                if (texts := changed_text(self.session.folder, one["name"], one["args"])) is not None:
                    path = str(self.session.folder / str(one["args"].get("file_path") or "").lstrip("/"))
                    shown.append({"type": "diff", "path": path, "oldText": texts[0] or None, "newText": texts[1]})
                elif one["name"] == "execute":
                    shown.append({"type": "content", "content": {"type": "text", "text": f"$ {one['args'].get('command', '')}"}})
            title = ", ".join(f"{WORDS.get(one['name'], one['name'])} {str(one['args'].get('file_path') or one['args'].get('command') or '').lstrip('/')}".strip() for one in actions)
            options = [YES_OR_NO[0], *([{"optionId": "all", "name": "Allow all file changes in this chat", "kind": "allow_always"}] if changes else []), YES_OR_NO[1]]
            said = await self.permit({"title": title, "kind": KINDS.get(actions[0]["name"], "other"), "content": shown, "rawInput": actions[0]["args"]}, options)
            self.free = self.free or said == "all"
            return (None, "cancelled") if said is None else ("yes" if said in ("yes", "all") else "no", "end_turn")
        names = [one["name"] for one in (event.get("ask") or {}).get("choices", ())]
        if names:
            said = await self.permit({"title": event["ask"]["text"], "kind": "other"}, [{"optionId": str(at), "name": name, "kind": "allow_once"} for at, name in enumerate(names)])
            return (None, "cancelled") if said is None else (names[int(said)], "end_turn")
        self.say(event["question"])  # the next message is the answer
        return None, "end_turn"


def text_of(blocks) -> str:
    """The words of a message, with what the host put beside them."""
    found = []
    for one in blocks if isinstance(blocks, list) else []:
        if one.get("type") == "text":
            found.append(one["text"])
        elif one.get("type") == "resource_link":
            found.append(f"[{one.get('name') or 'file'}]({one.get('uri')})")
        elif one.get("type") == "resource" and "text" in (inside := one.get("resource") or {}):
            found.append(f"{inside.get('uri')}:\n<<<\n{inside['text']}\n>>>")
    return "\n\n".join(found).strip()


class Server:
    def __init__(self, about: dict, agents: Path, state: Path, write) -> None:
        self.about, self.agents, self.state, self.host = about, agents, state, Host(write)
        self.talks: dict[str, Talk] = {}
        self.tasks: set[asyncio.Task] = set()

    def talk(self, params: dict) -> Talk:
        if (found := self.talks.get(params.get("sessionId"))) is None:
            raise Wrong(-32602, "There is no such session")
        return found

    def open(self, params: dict) -> Talk:
        folder = Path(str(params.get("cwd") or ""))
        if not folder.is_absolute() or not folder.is_dir():
            raise Wrong(-32602, "cwd has to be a folder of this computer")
        if why := hindrance(folder):
            raise Wrong(-32602, why)
        talk = Talk(self.host, self.agents, self.about["id"], folder.resolve(), self.state)
        if needs := talk.session.agent().needs():
            raise Wrong(SIGN_IN, f"{needs}. Run {self.about['command']} once in a terminal, where it asks for it")
        return talk

    async def handle(self, method: str, params: dict) -> dict:
        if method == "initialize":
            return {
                "protocolVersion": 1, "agentInfo": {"name": self.about["command"], "title": self.about["name"], "version": self.about["version"]}, "authMethods": [],
                "agentCapabilities": {"loadSession": True, "promptCapabilities": {"image": False, "audio": False, "embeddedContext": True}},
            }
        if method == "session/new":
            talk = self.open(params)
            self.talks[talk.id] = talk
            return {"sessionId": talk.id, **talk.began()}
        if method == "session/load":
            talk = self.open(params)
            chat: Chat | None = next((one for one in talk.session.chats.of(talk.session.folder) if one.id == params.get("sessionId")), None)
            if chat is None:
                raise Wrong(-32602, "There is no such chat in this folder")
            if before := self.talks.pop(chat.id, None):
                await before.session.close()
            talk.session.begin(chat)
            self.talks[chat.id] = talk
            for one in chat.said:
                talk.tell("user_message_chunk" if one["who"] == "you" else "agent_message_chunk", content={"type": "text", "text": one["text"]})
            return talk.began()
        if method == "session/set_config_option":
            talk, value = self.talk(params), params.get("value")
            if params.get("configId") != "model" or not talk.session.agent().offers(value):
                raise Wrong(-32602, "It does not offer this")
            talk.session.model = value
            return {"configOptions": talk.options()}
        if method == "session/prompt":
            talk = self.talk(params)
            if talk.session.run_id is not None:
                raise Wrong(-32600, "It still works on the message before")
            if not (text := text_of(params.get("prompt"))):
                raise Wrong(-32602, "The message has no text")
            return {"stopReason": await talk.prompt(text)}
        raise Wrong(-32601, f"There is no method {method}")

    async def respond(self, message: dict) -> None:
        try:
            result = {"result": await self.handle(message["method"], message.get("params") or {})}
        except Wrong as problem:
            result = {"error": {"code": problem.code, "message": str(problem)}}
        except AgentError as problem:
            result = {"error": {"code": -32603, "message": str(problem)}}
        except Exception as error:
            log.exception("A request of the host failed")
            result = {"error": {"code": -32603, "message": (str(error).splitlines() or [type(error).__name__])[0]}}
        self.host.send({"id": message["id"], **result})

    def begin(self, work) -> None:
        task = asyncio.create_task(work)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def take(self, line: str) -> None:
        try:
            message = json.loads(line)
        except ValueError:
            self.host.send({"id": None, "error": {"code": -32700, "message": "This is no JSON"}})
            return
        if "method" not in message:
            self.host.heard(message)
        elif "id" in message:
            self.begin(self.respond(message))
        elif message["method"] == "session/cancel" and (talk := self.talks.get((message.get("params") or {}).get("sessionId"))):
            self.begin(talk.session.stop())

    async def close(self) -> None:
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await asyncio.gather(*(one.session.close() for one in self.talks.values()), return_exceptions=True)


async def serve(about: dict, agents: Path, state: Path) -> None:
    """Until the host closes the input."""
    out, loop, lines = sys.stdout, asyncio.get_running_loop(), asyncio.Queue()
    sys.stdout = sys.stderr  # nothing else may write there

    def write(text: str) -> None:
        out.write(text)
        out.flush()

    def read() -> None:
        for line in sys.stdin:
            loop.call_soon_threadsafe(lines.put_nowait, line)
        loop.call_soon_threadsafe(lines.put_nowait, None)

    threading.Thread(target=read, daemon=True).start()
    server = Server(about, agents, state, write)
    try:
        while (line := await lines.get()) is not None:
            if line.strip():
                server.take(line)
    finally:
        await server.close()
