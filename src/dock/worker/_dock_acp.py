"""Coding agents: starts a program that speaks the Agent Client Protocol, version 1, and passes messages on to it.

A request for permission ends the run with a question while the program goes on waiting. The next run brings the answer,
so this process must be kept until then (`waits` in docs/design/contract.md).
"""

from __future__ import annotations

import asyncio
import base64
import difflib
import json
import math
import os
import re
import secrets
import sqlite3
import sys
import tempfile
from pathlib import Path

import _dock_ask
import dock_tools

LIMIT = 64 * 1024 * 1024  # one line of the program
SIGN_IN = -32000
LARGE = 400_000  # characters of a file whose change is not worked out
SHOWN, OUTPUT, FILES = 20_000, 4_000, 50  # most characters of a change and of an output, and files of one step

SMALL = 20_000  # bytes of a text file that is put into the message as well
PICTURES = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp"}


class Problem(Exception):
    """Something the person has to fix, or the program's own words."""


class Refused(Exception):
    """The program answered a request with an error."""

    def __init__(self, error: dict) -> None:
        self.code = error.get("code")
        text, data = str(error.get("message") or "It failed"), error.get("data")
        if text.lower() == "internal error" and data:  # the reason is beside it
            text = str((data.get("details") or data.get("message") or text) if isinstance(data, dict) else data)
        super().__init__(text)


class Turn:
    """One prompt, from the message to its end. It may take several runs, with a question between them."""

    def __init__(self) -> None:
        self.events: asyncio.Queue = asyncio.Queue()
        self.tools: dict[str, dict] = {}  # what the program said about each piece of work
        self.steps: dict[str, bool] = {}  # by id: still open
        self.asked: tuple[object, dict] | None = None  # (id of the request, its parameters)
        self.refused: set[str] = set()  # steps the person said no to
        self.message: str | None = None  # id of the message the text belongs to
        self.worked = False  # since the latest text


def one_line(text) -> str:
    return " ".join(str(text or "").split())


def command_of(tool: dict) -> str | None:
    given = tool.get("rawInput")
    command = given.get("command") if isinstance(given, dict) else None
    return " ".join(map(str, command)) if isinstance(command, list) else command if isinstance(command, str) else None


def change(item: dict, folder: str) -> dict:
    """What changes in one file, as the lines of a diff."""
    old, new, path = item.get("oldText"), str(item.get("newText") or ""), str(item.get("path") or "")
    if path.startswith(folder + os.sep):
        path = path[len(folder) + 1:]
    about = {"path": path, "new": old is None, "text": None, "added": 0, "removed": 0, "cut": 0}
    old = str(old or "")
    if len(old) + len(new) > LARGE:
        return about
    lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm=""))[2:]
    about["added"], about["removed"] = (sum(line.startswith(sign) for line in lines) for sign in "+-")
    size = 0
    for i, line in enumerate(lines):
        size += len(line) + 1
        if size > SHOWN:
            about["cut"], lines = len(lines) - i, lines[:i]
            break
    return about | {"text": "\n".join(lines)}


def work_of(tool: dict, folder: str) -> dict:
    """What a step does, for people who want to look."""
    texts = [c["content"].get("text") for c in tool.get("content") or []
             if isinstance(c, dict) and c.get("type") == "content" and isinstance(c.get("content"), dict)]
    output = "\n".join(text for text in texts if isinstance(text, str))
    return {
        "kind": tool.get("kind"), "command": command_of(tool), "output": output[:OUTPUT], "output_cut": len(output) > OUTPUT,
        "changes": [change(item, folder) for item in (tool.get("diffs") or [])[:FILES]], "more": max(0, len(tool.get("diffs") or []) - FILES),
    }


def wanted(tool: dict) -> dict:
    """What the program wants to do. Commands and paths are whole, as the title is only its own summary."""
    title = one_line(tool.get("title")) or tool.get("kind") or "Something it does not describe"
    command = command_of(tool)
    if not isinstance(command, str):
        command = ""
    if command and one_line(command).startswith(title.rstrip(".… ")):  # the command again, on one line
        title = ""
    paths = [c.get("path") for c in tool.get("diffs") or []]
    paths += [place.get("path") for place in tool.get("locations") or [] if isinstance(place, dict)]
    return {"title": title, "command": command, "paths": [p for p in dict.fromkeys(paths) if isinstance(p, str) and p and p not in (title, command)]}


def described(tool: dict) -> str:
    about = wanted(tool)
    return "\n".join(filter(None, (about["title"], about["command"], *about["paths"])))


def question(name: str, tool: dict, options: list[dict]) -> str:
    choices = "\n".join(f"{i}. {one_line(o.get('name'))}" for i, o in enumerate(options, 1))
    return f"{name} asks for permission:\n{described(tool)}\n\n{choices}"


def chosen(answer: str, options: list[dict]) -> dict | None:
    """The one choice the answer names. None when it is not clear."""
    answer = one_line(answer).casefold().rstrip(".!")
    if re.fullmatch(r"[0-9]{1,3}", answer):
        return options[int(answer) - 1] if 1 <= int(answer) <= len(options) else None
    found = [o for o in options if one_line(o.get("name")).casefold().rstrip(".!") == answer]
    if not found and answer in ("yes", "no"):
        found = [o for o in options if o.get("kind") == ("allow_once" if answer == "yes" else "reject_once")]
    return found[0] if len(found) == 1 else None


def prepare(db: sqlite3.Connection) -> None:
    """Creates the table of sessions, or adds what an earlier version did not have. `cost` is the total so far; NULL: not known."""
    db.execute("CREATE TABLE IF NOT EXISTS sessions (context TEXT PRIMARY KEY, session TEXT, cost REAL, currency TEXT)")
    have = {row[1] for row in db.execute("PRAGMA table_info(sessions)")}
    for name, kind in (("cost", "REAL"), ("currency", "TEXT")):
        if name not in have:
            db.execute(f"ALTER TABLE sessions ADD COLUMN {name} {kind}")


def reported(update: dict) -> tuple[dict | None, dict | None]:
    """(what the session cost until now, how full it is), each only when it makes sense."""
    cost, used, size = update.get("cost"), update.get("used"), update.get("size")
    total = None
    if isinstance(cost, dict):
        amount, currency = cost.get("amount"), cost.get("currency")
        if type(amount) in (int, float) and math.isfinite(amount) and amount >= 0 and isinstance(currency, str) and 0 < len(currency) <= 20:
            total = {"amount": float(amount), "currency": currency}
    return total, {"used": used, "size": size} if type(used) is int and type(size) is int and used >= 0 and size > 0 else None


# A tool of our own beside those of agent.yaml, as a reply of these programs is only text and pictures.
GIVE = {"name": "give_file", "schema": {"type": "object", "required": ["path"], "properties": {
    "path": {"type": "string", "description": "The file, in the folder you work in or in the temporary folder"},
    "name": {"type": "string", "description": "What the person sees as its name. Without it, the name of the file"},
}}, "description": "Gives the person a file they can save, such as a report or a picture. Use it when they ask for a file, and not for each file you change."}


def ours(asked: dict, tool: dict) -> bool:
    """Whether a program asks about a tool that agent-dock gives it. Those are not asked about twice: agent-dock does it where agent.yaml says so.

    Only what the program itself says counts, never a title, as a command could be named like a tool."""
    names = {GIVE["name"], *(about["name"] for about in dock_tools.offered)}
    meta = {**(tool.get("_meta") or {}), **((asked.get("toolCall") or {}).get("_meta") or {})}
    if mcp := (meta.get("gemini-cli") or {}).get("mcp"):
        return mcp.get("server_name") == "agent-dock" and mcp.get("tool_name") in names
    if name := (meta.get("claudeCode") or {}).get("toolName"):
        return name.startswith("mcp__agent-dock__") and name.removeprefix("mcp__agent-dock__") in names
    given = tool.get("rawInput")
    return (asked.get("_meta") or {}).get("is_mcp_tool_approval") is True and isinstance(given, dict) and given.get("server") == "agent-dock" and given.get("tool") in names


class Bridge:
    """Where the MCP server that a coding agent starts (_dock_mcp_bridge.py) brings its calls, over a port of this computer."""

    def __init__(self, folder: str, gives: bool) -> None:
        self.folder, self.offered = folder, [*dock_tools.offered]
        if gives and all(about["name"] != GIVE["name"] for about in self.offered):
            self.offered.append(GIVE)
        self.secrets: dict[str, str] = {}  # secret -> conversation
        self.runs: dict[str, str] = {}  # conversation -> its run now
        self.server: asyncio.Server | None = None

    def servers(self, context: str) -> list[dict]:
        """What a program is told about MCP servers when it starts or continues a conversation."""
        if self.server is None:
            return []
        secret = secrets.token_urlsafe(24)
        self.secrets[secret] = context
        port = self.server.sockets[0].getsockname()[1]
        return [{"name": "agent-dock", "command": sys.executable, "args": [str(Path(__file__).with_name("_dock_mcp_bridge.py"))],
                 "env": [{"name": "DOCK_BRIDGE", "value": f"{port}:{secret}"}]}]

    async def open(self) -> None:
        if self.offered:
            self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0, limit=LIMIT)

    async def use(self, name: str, arguments: dict, run: str) -> str:
        if name != GIVE["name"] or GIVE not in self.offered:
            return await dock_tools.use(name, arguments, run)
        path, shown = arguments.get("path"), arguments.get("name")
        if not isinstance(path, str) or not path or not isinstance(shown, str | None):
            return "Error: path must be the path of a file, and name a text"
        try:
            return f"The person has {await dock_tools.give_file(os.path.join(self.folder, path), shown, run)} now"
        except RuntimeError as problem:
            return f"Error: {problem}"

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        calls: dict[object, asyncio.Task] = {}

        def send(message: dict) -> None:
            writer.write((json.dumps(message) + "\n").encode())

        async def use(asked: dict) -> None:
            try:
                while context not in self.runs:  # a person is being asked about something else of the same conversation
                    await asyncio.sleep(0.05)
                text = await self.use(str(asked["name"]), asked["arguments"], self.runs[context])
            except dock_tools.Stopped:
                text = "Error: The person stopped this"
            send({"id": asked["id"], "text": text, "pictures": dock_tools.pictures_in(text)})

        try:
            context = self.secrets.get(json.loads(await reader.readline()).get("secret"))
            if context is None:
                return
            send({"tools": self.offered})
            while line := await reader.readline():
                asked = json.loads(line)
                if "cancel" in asked:
                    if task := calls.pop(asked["cancel"], None):
                        task.cancel()
                    continue
                task = calls[asked["id"]] = asyncio.create_task(use(asked))
                task.add_done_callback(lambda _, key=asked["id"]: calls.pop(key, None))
        except (ConnectionError, ValueError):
            pass
        finally:
            for task in list(calls.values()):
                task.cancel()
            writer.close()


class Adapter:
    async def load(self, config: dict) -> dict:
        options = config["options"]
        self.name, self.sign_in, self.folder = options["name"], options["sign_in"], options["folder"]
        self.mode, self.rules = options["mode"], options["rules"]
        self.edits = options.get("edits")
        # In Ask with "Decides itself": its own mode that judges each action, and what agent-dock answers with yes by itself.
        self.judging, self.allow = options.get("judging"), options.get("allow")
        self.meta = {"_meta": options["meta"]} if options.get("meta") else {}  # with every session, also one that goes on
        self.db = sqlite3.connect(config["checkpoint"], isolation_level=None)
        prepare(self.db)
        self.waiting: dict[int, asyncio.Future] = {}  # our requests
        self.number = 0
        self.turns: dict[str, Turn] = {}  # by session
        self.open: dict[str, dict] = {}  # sessions this program has loaded, with their `configOptions` and `modes`
        self.ready = False
        self.bridge = Bridge(self.folder, options.get("gives", False))
        await self.bridge.open()
        try:
            self.process = await asyncio.create_subprocess_exec(
                *options["command"], cwd=self.folder, limit=LIMIT, env=os.environ | options["env"],
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            )
        except OSError as error:
            raise Problem(f"{self.name} could not be started: {error.strerror or error}") from error
        self.reader = asyncio.create_task(self.read())
        about = await self.ask("initialize", {
            "protocolVersion": 1, "clientInfo": {"name": "agent-dock", "version": "1"},
            "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
        })
        if about.get("protocolVersion") != 1:
            raise Problem(f"{self.name} speaks another version of the Agent Client Protocol than agent-dock")
        self.ready = True
        can = about.get("agentCapabilities") or {}
        self.can = can.get("sessionCapabilities") or {}
        self.sees = bool((can.get("promptCapabilities") or {}).get("image"))
        self.resume = (
            "session/resume" if self.can.get("resume") is not None
            else "session/load" if can.get("loadSession") else None
        )
        return {
            "input": "message", "output": "what the program says", "inputs": ["message"], "outputs": ["text"],
            "warnings": options["warnings"],
            "abilities": ["stream", "steps", "ask", "waits", "models", "offers", "usage", *(["keeps"] if self.resume else [])],
        }

    async def describe(self) -> dict:
        """The models the program has. It only tells them for a session, which is removed again."""
        try:
            made = await asyncio.wait_for(self.ask("session/new", {"cwd": self.folder, "mcpServers": [], **self.meta}), 30)
        except TimeoutError as error:
            raise Problem(f"{self.name} did not say which models it has") from error
        except Refused as error:
            raise self.explained(error) from error
        self.open[made["sessionId"]] = made
        option = self.option(made["sessionId"], "model") or {}
        way = next((way for way in ("delete", "close") if self.can.get(way) is not None), None)
        if way is not None:
            try:
                await asyncio.wait_for(self.ask(f"session/{way}", {"sessionId": made["sessionId"]}), 5)
            except (Refused, TimeoutError) as error:
                print(f"{self.name} keeps an empty session: {error}", file=sys.stderr)
        models = [{"id": v["value"], "name": one_line(v.get("name")) or v["value"]} for v in self.values(option)]
        return {"models": models, "model": option.get("currentValue")}

    @staticmethod
    def values(option: dict) -> list[dict]:
        """The choices of an option, which may be in groups."""
        return [v for o in option.get("options") or [] for v in (o.get("options") or [o]) if v.get("value")]

    def explained(self, error: Refused) -> Exception:
        return Problem(f"Sign in to {self.name} first: {self.sign_in}") if error.code == SIGN_IN else error

    # ---------- the wire ----------

    def send(self, message: dict) -> None:
        self.process.stdin.write((json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode())

    def request(self, method: str, params: dict) -> asyncio.Future:
        self.number += 1
        future = self.waiting[self.number] = asyncio.get_running_loop().create_future()
        self.send({"id": self.number, "method": method, "params": params})
        return future

    async def ask(self, method: str, params: dict) -> dict:
        return await self.request(method, params) or {}

    async def read(self) -> None:
        try:
            while line := await self.process.stdout.readline():
                try:
                    message = json.loads(line)
                except ValueError:
                    message = None
                if isinstance(message, dict):
                    self.take(message)
                elif line.strip():
                    print(line.decode(errors="replace").rstrip(), file=sys.stderr)  # not the protocol: to the log
        except Exception as error:
            print(f"Lost contact with {self.name}: {error}", file=sys.stderr)
        if self.ready:
            # Nothing can go on without it. The service sees this process end, and starts another for the next message.
            print(f"{self.name} ended", file=sys.stderr, flush=True)
            sys.modules["__main__"].die()
        for future in self.waiting.values():
            if not future.done():
                future.set_exception(Problem(f"{self.name} ended while it started; see the service log"))

    def take(self, message: dict) -> None:
        method, params = message.get("method"), message.get("params") or {}
        if method is None:
            future = self.waiting.pop(message.get("id"), None)
            if future is not None and not future.done():
                if error := message.get("error"):
                    future.set_exception(Refused(error))
                else:
                    future.set_result(message.get("result"))
            return
        session = params.get("sessionId")
        turn = self.turns.get(session)
        if method == "session/update":
            update = params.get("update") or {}
            if update.get("sessionUpdate") == "config_option_update" and session in self.open:
                self.open[session]["configOptions"] = update.get("configOptions")
            elif update.get("sessionUpdate") == "current_mode_update" and session in self.open:
                self.open[session]["modes"] = (self.open[session].get("modes") or {}) | {"currentModeId": update.get("currentModeId")}
            elif turn is not None:
                turn.events.put_nowait(("update", update))
        elif method == "session/request_permission":
            if turn is None or not params.get("options"):
                self.answer(message["id"], None)
            else:
                turn.events.put_nowait(("permission", (message["id"], params)))
        elif "id" in message:
            self.send({"id": message["id"], "error": {"code": -32601, "message": "Method not found"}})

    def answer(self, request, option: dict | None) -> None:
        outcome = {"outcome": "selected", "optionId": option["optionId"]} if option else {"outcome": "cancelled"}
        self.send({"id": request, "result": {"outcome": outcome}})

    # ---------- conversations ----------

    async def session(self, context: str) -> tuple[str, bool]:
        """The program's session for a conversation, and whether it is new."""
        row = self.db.execute("SELECT session FROM sessions WHERE context=?", (context,)).fetchone()
        if row is None:
            made = await self.ask("session/new", {"cwd": self.folder, "mcpServers": self.bridge.servers(context), **self.meta})
            session = made["sessionId"]
            self.db.execute("INSERT INTO sessions (context, session, cost) VALUES (?,?,0)", (context, session))
            self.open[session] = made
            return session, True
        session = row[0]
        if session not in self.open:
            lost = f"{self.name} cannot continue this conversation. Start a new one"
            if self.resume is None:
                raise Problem(lost)
            try:
                found = await self.ask(self.resume, {"sessionId": session, "cwd": self.folder, "mcpServers": self.bridge.servers(context), **self.meta})
            except Refused as error:
                if error.code == SIGN_IN:
                    raise
                print(f"{self.name}: {error}", file=sys.stderr)
                raise Problem(lost) from error
            self.open[session] = found
        return session, False

    async def choose_model(self, session: str, model: str) -> None:
        option = self.option(session, "model")
        if option is None:
            raise Problem(f"{self.name} does not let agent-dock choose its model. Remove model from agent.yaml")
        if model not in [v["value"] for v in self.values(option)]:
            raise Problem(f"{self.name} has no model '{model}'")
        await self.set_option(session, option, model)

    def option(self, session: str, category: str) -> dict | None:
        options = self.open[session].get("configOptions") or []
        return next((o for o in options if category in (o.get("category"), o.get("id"))), None)

    async def set_option(self, session: str, option: dict, value: str) -> None:
        if option.get("currentValue") != value:
            changed = await self.ask("session/set_config_option", {"sessionId": session, "configId": option["id"], "value": value})
            if changed.get("configOptions"):
                self.open[session]["configOptions"] = changed["configOptions"]

    async def let_it_judge(self, session: str) -> bool:
        """Its careful mode, where it judges each action itself. False when it does not have it, also not for this model."""
        if self.judging is None:
            return False
        modes = self.open[session].get("modes") or {}
        try:
            if option := self.option(session, "mode"):
                offered = [v["value"] for v in self.values(option)]
                if offered and self.judging not in offered:
                    return False
                if option.get("currentValue") != self.judging:
                    await self.set_option(session, option, self.judging)
                    if self.option(session, "mode") is option:  # it did not say what the mode is now
                        option["currentValue"] = self.judging
                return self.option(session, "mode").get("currentValue") == self.judging
            if modes.get("currentModeId") != self.judging:
                await self.ask("session/set_mode", {"sessionId": session, "modeId": self.judging})
                self.open[session]["modes"] = modes | {"currentModeId": self.judging}
        except Refused as error:
            print(f"{self.name}: {error}", file=sys.stderr)
            return False
        return True

    def by_itself(self, tool: dict) -> bool:
        """Whether the person need not be asked."""
        if not self.allow:
            return False
        if self.allow.get("all"):  # behind a fence: it cannot reach more than the copy, and the fence asks about sites itself
            return tool.get("kind") != "switch_mode"
        return _dock_ask.harmless(tool, self.allow["places"])

    async def make_it_ask(self, session: str) -> None:
        """Most programs start in a mode that decides for the person. Without the mode that asks, nothing is run."""
        if self.mode is None:
            return
        modes = self.open[session].get("modes") or {}
        try:
            if option := self.option(session, "mode"):
                await self.set_option(session, option, self.mode)
            elif modes.get("currentModeId") != self.mode:
                await self.ask("session/set_mode", {"sessionId": session, "modeId": self.mode})
                self.open[session]["modes"] = modes | {"currentModeId": self.mode}
        except Refused as error:
            print(f"{self.name}: {error}", file=sys.stderr)
            if self.edits:
                raise Problem(f"{self.name} does not change files here without asking. Start it once in {self.folder} in a terminal and trust the folder, or remove asks from agent.yaml") from error
            raise Problem(f"{self.name} could not be set to ask before it acts, so agent-dock does not use it") from error

    # ---------- runs ----------

    async def run(self, request: dict, emit) -> None:
        text = "\n\n".join(m["text"] for m in request["messages"])
        self.bridge.runs[request["context"]] = request["run"]
        try:
            row = self.db.execute("SELECT session FROM sessions WHERE context=?", (request["context"],)).fetchone()
            turn = self.turns.get(row[0]) if row else None
            if turn is not None and turn.asked:
                session = row[0]
                number, asked = turn.asked
                option = chosen(text, asked["options"])
                if option is None:
                    again = question(self.name, self.tool(turn, asked), asked["options"])
                    emit({
                        "type": "interrupt", "question": f"Answer with the number or the name of a choice.\n\n{again}", "usage": None,
                        "ask": self.choices(turn, asked),
                    })
                    return
                turn.asked = None
                if str(option.get("kind")).startswith("reject"):
                    turn.refused.add((asked.get("toolCall") or {}).get("toolCallId") or "permission")
                self.answer(number, option)
                for key in [k for k, still in turn.steps.items() if still]:  # the service closed them with the question
                    turn.steps[key] = False
                    self.step(turn, key, turn.tools[key].get("title"), emit)
            else:
                session, new = await self.session(request["context"])
                if self.judging and request.get("model"):  # whether it can judge depends on the model
                    await self.choose_model(session, request["model"])
                if not await self.let_it_judge(session):
                    await self.make_it_ask(session)
                if request.get("model"):
                    await self.choose_model(session, request["model"])
                if new and request.get("history"):
                    text = f"Earlier in this conversation:\n{request['history']}\n\nNew message:\n{text}"
                if new and self.rules:
                    text = f"{self.rules}\n\n{text}"
                turn = self.turns[session] = Turn()
                prompt = self.request("session/prompt", {"sessionId": session, "prompt": self.prompt(text, [file for m in request["messages"] for file in m.get("files") or []])})
                prompt.add_done_callback(lambda done: turn.events.put_nowait(("end", done)))
            await self.follow(session, turn, emit)
        except Refused as error:
            raise self.explained(error) from error
        finally:
            self.bridge.runs.pop(request["context"], None)

    def prompt(self, text: str, files: list[dict]) -> list[dict]:
        """The message for the program. A file is a path that it can read, a small text is there at once, and so are pictures when it takes them."""
        blocks = []
        for file in files:
            text += f"\n\nAttached file {file['name']}: {file['path']}"
            if file.get("text") and file["size"] <= SMALL:
                text = dock_tools.with_files(text, [file])
            elif self.sees and file["type"] in PICTURES:
                blocks.append({"type": "image", "mimeType": file["type"], "data": base64.b64encode(Path(file["path"]).read_bytes()).decode()})
        return [{"type": "text", "text": text}, *blocks]

    async def picture(self, content: dict) -> None:
        """A picture in the reply becomes a file for the person."""
        kind = content.get("mimeType")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, f"picture{PICTURES.get(kind, '')}")
            try:
                path.write_bytes(base64.b64decode(content.get("data") or ""))
                await dock_tools.give_file(path)
            except (ValueError, OSError, RuntimeError) as error:
                print(f"A picture of {self.name} could not be shown: {error}", file=sys.stderr)

    def spend(self, session: str, total: dict | None) -> float | None:
        """Keeps the total of a session, and returns what was added since the last time. None when that cannot be known."""
        if total is None:
            return None
        cost, currency = self.db.execute("SELECT cost, currency FROM sessions WHERE session=?", (session,)).fetchone() or (None, None)
        self.db.execute("UPDATE sessions SET cost=?, currency=? WHERE session=?", (total["amount"], total["currency"], session))
        if cost is None or currency not in (None, total["currency"]) or total["amount"] < cost:
            return None
        return round(total["amount"] - cost, 9)

    def count(self, session: str, update: dict, spent: dict, emit) -> None:
        """Tells what this run cost so far, and how full the conversation is."""
        total, context = reported(update)
        more = self.spend(session, total)
        if more is not None:
            before = spent["cost"]["amount"] if spent.get("cost") and spent["cost"]["currency"] == total["currency"] else 0
            spent["cost"] = {"amount": round(before + more, 9), "currency": total["currency"]}
        if context is not None:
            spent["context"] = context
        if more is not None or context is not None:
            emit({"type": "spent", "cost": spent.get("cost"), "context": spent.get("context")})

    async def follow(self, session: str, turn: Turn, emit) -> None:
        """Passes on what the program does, until it asks for permission or is done."""
        said: list[str] = []
        spent: dict = {}
        try:
            while True:
                kind, data = await turn.events.get()
                if kind == "update" and data.get("sessionUpdate") == "usage_update":
                    self.count(session, data, spent, emit)
                elif kind == "update" and data.get("sessionUpdate") == "agent_message_chunk" and (data.get("content") or {}).get("type") == "image":
                    await self.picture(data["content"])
                elif kind == "update":
                    self.update(turn, data, said, emit)
                elif kind == "permission":
                    tool = self.tool(turn, data[1])
                    if ours(data[1], tool) and (yes := next((o for o in data[1]["options"] if o.get("kind") == "allow_once"), None)):
                        self.answer(data[0], yes)
                        continue
                    if self.by_itself(tool) and (yes := next((o for o in data[1]["options"] if o.get("kind") == "allow_once"), None)):
                        self.step(turn, tool.get("toolCallId") or "permission", tool.get("title"), emit)  # it stays to be seen
                        self.answer(data[0], yes)
                        continue
                    turn.asked = data
                    key = tool.get("toolCallId") or "permission"
                    self.step(turn, key, tool.get("title"), emit)
                    emit({
                        "type": "interrupt", "question": question(self.name, tool, data[1]["options"]), "usage": None,
                        "ask": self.choices(turn, data[1]),
                    })
                    return
                else:
                    break
        except asyncio.CancelledError:
            # Stop. The worker ends this whole process when the program does not come to an end soon.
            self.send({"method": "session/cancel", "params": {"sessionId": session}})
            while (event := await turn.events.get())[0] != "end":
                if event[0] == "permission":
                    self.answer(event[1][0], None)
                elif event[0] == "update" and event[1].get("sessionUpdate") == "usage_update":
                    self.count(session, event[1], spent, emit)  # or the next run would have it
            event[1].exception()  # looked at, as nobody else does
            self.turns.pop(session, None)
            raise
        self.turns.pop(session, None)
        result = data.result() or {}
        for key in [k for k, still in turn.steps.items() if still]:
            emit({"type": "node", "id": key, "state": "refused" if key in turn.refused else "done"})
        reason, reply = result.get("stopReason"), "".join(said)
        if reason == "refusal":
            raise Problem(f"{self.name} refused this message")
        if reason in ("max_tokens", "max_turn_requests"):
            raise Problem(f"{self.name} reached its limit before it was done")
        if reason == "cancelled" and not turn.refused:
            raise Problem(f"{self.name} stopped before it was done")
        if turn.refused and not reply:
            reply = f"{self.name} stopped, because you said no."
            emit({"type": "token", "text": reply})
        used = result.get("usage")
        emit({"type": "done", "reply": reply, "streamed": reply, "usage": {
            "input_tokens": sum(used.get(k) or 0 for k in ("inputTokens", "cachedReadTokens", "cachedWriteTokens")),
            "output_tokens": used.get("outputTokens") or 0, "cached_tokens": used.get("cachedReadTokens") or 0,
        } if isinstance(used, dict) else None})

    def tool(self, turn: Turn, asked: dict) -> dict:
        about = asked.get("toolCall") or {}
        return self.learn(turn, about.get("toolCallId") or "permission", about)

    def learn(self, turn: Turn, key: str, about: dict) -> dict:
        """What the program says about a piece of work, added to what it said before."""
        tool = turn.tools[key] = turn.tools.get(key, {}) | {k: v for k, v in about.items() if v is not None}
        # Its result often no longer has the change it asked for.
        if diffs := [c for c in tool.get("content") or [] if isinstance(c, dict) and c.get("type") == "diff"]:
            tool["diffs"] = diffs
        return tool

    def choices(self, turn: Turn, asked: dict) -> dict:
        """The question in parts, for a client that shows buttons."""
        tool = self.tool(turn, asked)
        return {
            "text": f"{self.name} asks for permission:\n{described(tool)}", "step": tool.get("toolCallId") or "permission", **wanted(tool),
            "choices": [{"name": one_line(o.get("name")), "kind": o.get("kind")} for o in asked["options"]],
        }

    def step(self, turn: Turn, key: str, name, emit) -> None:
        """Starts a step, or says more about one that has started."""
        started, turn.steps[key] = turn.steps.get(key), True
        turn.tools.setdefault(key, {"title": name})
        plan = key.startswith("plan-")
        emit({
            "type": "node" if started else "step", "node": one_line(name)[:200] or "Working", "id": key, "path": "plan" if plan else "tool",
            "state": "running", **({} if plan else {"work": work_of(turn.tools[key], self.folder)}),
        })

    def update(self, turn: Turn, update: dict, said: list[str], emit) -> None:
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = update.get("content") or {}
            if content.get("type") != "text" or not content.get("text"):
                return
            text, message = content["text"], update.get("messageId")
            # Text before and after some work, or of two messages, would run together.
            if said and (turn.worked or message and turn.message and message != turn.message):
                text = "\n\n" + text
            turn.message, turn.worked = message or turn.message, False
            said.append(text)
            emit({"type": "token", "text": text})
        elif kind == "agent_thought_chunk":
            if text := (update.get("content") or {}).get("text"):
                emit({"type": "thought", "text": text})
        elif kind in ("tool_call", "tool_call_update"):
            turn.worked = True
            key = update["toolCallId"]
            tool = self.learn(turn, key, update)
            state = tool.get("status") or "pending"
            if state != "pending" and key not in turn.steps:  # its title is often only complete when it starts
                self.step(turn, key, tool.get("title"), emit)
            if state in ("completed", "failed") and turn.steps.get(key):
                turn.steps[key] = False
                emit({"type": "node", "id": key, "state": "done" if state == "completed" else "refused" if key in turn.refused else "failed", "work": work_of(tool, self.folder)})
        elif kind == "plan":
            states = {"in_progress": "running", "completed": "done"}
            emit({"type": "plan", "entries": [
                {"text": one_line(e.get("content")), "state": states.get(e.get("status"), "pending")} for e in update.get("entries") or []
            ]})
            for i, entry in enumerate(update.get("entries") or []):
                key, state = f"plan-{i}", entry.get("status")
                if state == "in_progress" and not turn.steps.get(key):
                    self.step(turn, key, entry.get("content"), emit)
                elif state == "completed" and turn.steps.get(key):
                    turn.steps[key] = False
                    emit({"type": "node", "id": key, "state": "done"})
