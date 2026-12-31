"""The full screen of a harness that is a program of its own: the conversation, its plan and what it asks. The work is in dock.terminal."""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import re
import time
from pathlib import Path

from rich.syntax import Syntax
from rich.text import Text
from textual import events, on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Input, Label, Markdown, OptionList, Select, Static, TextArea
from textual.widgets.option_list import Option

from dock import files, harness, spending
from dock.files import FileProblem
from dock.keys import keys
from dock.process import AgentError
from dock.limits import dollars
from dock.prices import AS_OF, prices
from dock.terminal import CHANGES, PLAN_DENIED, PLAN_DENY_REASON, WORDS, Chat, Session, Trusted, changed_text, custom_commands, list_runtime_skills, project_files, run_custom_command, told

MARKS = {"completed": "✓", "in_progress": "▸", "pending": "·"}
ACCENTS = {"blue": "#3b82f6", "green": "#22c55e", "amber": "#f59e0b", "purple": "#a855f7", "coral": "#f97316", "teal": "#14b8a6"}
COMMANDS = {
    "new": "Start a new chat", "compact": "Summarize this chat into a fresh conversation", "resume": "Go on with an earlier chat of this folder", "undo": "Put back the files that the last message changed",
    "rewind": "Go back to any earlier message and restore files: /rewind [n]", "model": "Choose the model",
    "limit": "What a chat may cost: /limit 2, or /limit off", "price": "What the model costs: /price 0.3 0.5", "parts": "What is on, and what asks first",
    "allow": "Commands always allowed in this folder: /allow, or /allow clear", "jobs": "Background commands: /jobs, /jobs start <cmd>, /jobs read <id>, /jobs stop <id>",
    "runs": "Send chats and cost to Agent dock Runs: /runs on, or /runs off",
    "skills": "List active skills",
    "plan": "Toggle read-only plan mode (no edits or commands)",
    "key": "Set a key again", "side": "Show or hide the plan", "help": "Keys and commands", "exit": "Leave",
}
HELP = """**Enter** sends, **Ctrl+J** makes a new line, **Up** brings back what you wrote. Type **`@`** to attach a file or picture.

**Esc** or **Ctrl+C** stops the work. **Ctrl+C** on an empty line leaves, **Ctrl+B** shows the plan.

""" + "\n".join(f"- `/{name}` {about}" for name, about in COMMANDS.items())


def changed_lines(folder: Path, name: str, args: dict) -> str | None:
    """What a change of a file would do, as a diff."""
    if (texts := changed_text(folder, name, args)) is None:
        return None
    lines = list(difflib.unified_diff(texts[0].splitlines(), texts[1].splitlines(), lineterm="", n=2))[3:]  # without the names and the first place
    return "\n".join(" …" if line.startswith("@@") else line for line in lines)


class Prompt(TextArea):
    """Where a person writes. Enter sends."""

    class Sent(Message):
        def __init__(self, text: str) -> None:
            super().__init__()
            self.text = text

    def __init__(self) -> None:
        super().__init__(id="prompt", compact=True, highlight_cursor_line=False, placeholder="Ask anything, / for commands")
        self.before: list[str] = []
        self.back = 0

    async def _on_key(self, event: events.Key) -> None:
        menu = self.app.query_one("#menu", OptionList)
        if event.key == "enter" and menu.display and menu.highlighted is not None:
            self.app.take(menu.get_option_at_index(menu.highlighted).id)
        elif event.key == "enter":
            if self.text.strip():
                self.before.append(self.text)
                self.back = 0
                self.post_message(self.Sent(self.text.strip()))
        elif event.key in ("ctrl+j", "shift+enter"):
            self.insert("\n")
        elif event.key in ("up", "down") and menu.display:
            menu.action_cursor_up() if event.key == "up" else menu.action_cursor_down()
        elif event.key == "tab" and menu.display and menu.highlighted is not None:
            picked = menu.get_option_at_index(menu.highlighted).id
            if picked.startswith("@"):
                self.app.take(picked)
            else:
                self.text = f"/{picked} "
                self.move_cursor(self.document.end)
        elif event.key == "up" and self.cursor_location[0] == 0 and self.back < len(self.before) and (not self.text or self.back):
            self.back += 1
            self.text = self.before[-self.back]
        elif event.key == "down" and self.back and self.cursor_location[0] == self.document.line_count - 1:
            self.back -= 1
            self.text = self.before[-self.back] if self.back else ""
        else:
            await super()._on_key(event)
            return
        event.stop()
        event.prevent_default()


class Ask(Vertical):
    """A question in the conversation. It is answered with a choice, or with words in the prompt."""

    def __init__(self, title: str, choices: list[tuple[str, str]], *more) -> None:
        super().__init__(classes="ask")
        self.title_text, self.choices, self.more = title, choices, more
        self.answered: asyncio.Future = asyncio.get_running_loop().create_future()

    def compose(self) -> ComposeResult:
        yield Label(self.title_text, markup=False, classes="title")
        yield from self.more
        yield OptionList(*(Option(Text(text), id=key) for key, text in self.choices))

    def on_mount(self) -> None:
        self.query_one(OptionList).focus()

    @on(OptionList.OptionSelected)
    def chosen(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self.answer(event.option.id)

    def answer(self, what: str) -> None:
        if not self.answered.done():
            self.answered.set_result(what)
            self.query_one(OptionList).remove()
            said = dict(self.choices).get(what, what)
            self.mount(Label(f"→ {said}", markup=False, classes="quiet"))


class Pick(ModalScreen):
    """One of several."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Close")]

    def __init__(self, title: str, choices: list[tuple[str, str]]) -> None:
        super().__init__()
        self.title_text, self.choices = title, choices

    def compose(self) -> ComposeResult:
        with Vertical(classes="box"):
            yield Label(self.title_text, classes="title")
            yield OptionList(*(Option(Text(text), id=key) for key, text in self.choices))

    @on(OptionList.OptionSelected)
    def chosen(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)


class Secret(ModalScreen):
    """A key, which is kept on this computer."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Close")]

    def __init__(self, name: str) -> None:
        super().__init__()
        self.key_name = name

    def compose(self) -> ComposeResult:
        with Vertical(classes="box"):
            yield Label(self.key_name, classes="title")
            yield Input(password=True, placeholder="Paste it here")
            yield Label("Enter saves it on this computer", classes="quiet")

    @on(Input.Submitted)
    def given(self, event: Input.Submitted) -> None:
        if event.value.strip():
            self.dismiss(event.value.strip())


class Parts(ModalScreen):
    """The switches of the harness, as on its page. Ctrl+S saves them at once."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Close"), Binding("ctrl+s", "save", "Save")]

    def __init__(self, parts: list[dict], boxed: bool) -> None:
        super().__init__()
        self.parts, self.boxed = [one for one in parts if one["level"] or one["group"] in ("skills", "subagents", "memory")], boxed

    def compose(self) -> ComposeResult:
        with Vertical(classes="box wide"):
            yield Label("Parts", classes="title")
            with VerticalScroll():
                for at, one in enumerate(self.parts):
                    with Horizontal(classes="part"):
                        yield Label(one["name"], markup=False)
                        if one["level"]:
                            levels = [("Allow", "allow"), ("Ask me", "ask"), ("Off", "off")][1 if one["key"] == "commands" and not self.boxed else 0:]
                            yield Select(levels, value=one["level"], allow_blank=False, id=f"part-{at}", compact=True)
                        else:
                            yield Select([("On", "on"), ("Off", "off")], value="on" if one["on"] else "off", allow_blank=False, id=f"part-{at}", compact=True)
            yield Label("Ctrl+S saves, Esc leaves it as it was", classes="quiet")

    def action_save(self) -> None:
        changes = []
        for at, one in enumerate(self.parts):
            now = self.query_one(f"#part-{at}", Select).value
            if one["level"] and now != one["level"]:
                changes.append({"part": one["key"], "level": now})
            elif not one["level"] and (now == "on") != one["on"]:
                changes.append({"part": one["key"], "on": now == "on"})
        self.dismiss(changes)


class Program(App):
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    Screen { layout: vertical; }
    #top { height: 1; padding: 0 1; background: $panel; }
    #middle { height: 1fr; }
    #talk { width: 1fr; padding: 1 1 0 1; scrollbar-size-vertical: 1; }
    #side { width: 36; padding: 1; border-left: solid $panel; display: none; }
    #side.shown { display: block; }
    #menu { height: auto; max-height: 9; display: none; margin: 0 1; border: none; background: $surface; }
    #bottom { height: auto; border: round $primary-darken-1; margin: 0 1; padding: 0 1; }
    #bottom:focus-within { border: round $primary; }
    #prompt { height: auto; max-height: 10; border: none; padding: 0; background: transparent; }
    #status { height: 1; padding: 0 2; color: $text-muted; }
    .you { margin: 0 0 1 0; padding: 0 1; background: $boost; border-left: thick $primary; height: auto; }
    .step { color: $text-muted; height: auto; }
    .inner { padding-left: 4; }
    .quiet { color: $text-muted; }
    .bad { color: $error; margin-bottom: 1; }
    .title { text-style: bold; }
    Markdown { margin: 1 0 0 0; padding: 0; background: transparent; }
    .ask { height: auto; margin: 1 0; padding: 0 1; border: round $warning; }
    .ask OptionList { height: auto; border: none; background: transparent; padding: 0; }
    .ask .change { height: auto; max-height: 24; margin: 0; overflow-y: auto; }
    ModalScreen { align: center middle; }
    .box { width: 64; height: auto; max-height: 80%; padding: 1 2; border: round $primary; background: $surface; }
    .box.wide { width: 80; }
    .box OptionList, .box VerticalScroll { height: auto; max-height: 20; border: none; }
    .part { height: 1; } .part Label { width: 1fr; } .part Select { width: 16; }
    """
    BINDINGS = [
        Binding("ctrl+c", "interrupt", "Stop", priority=True, show=False), Binding("escape", "halt", "Stop", show=False), Binding("ctrl+b", "side", "Plan", priority=True, show=False),
    ]

    def __init__(self, name: str, agents: Path, agent_id: str, folder: Path, state: Path, message: str = "", model: str | None = None, goes_on: bool = False, look: dict | None = None, runs: dict | None = None) -> None:
        super().__init__()
        self.look = look or {}
        self.title = str(self.look.get("title") or name)
        self.accent = ACCENTS.get(str(self.look.get("color") or ""), str(self.look.get("color") or ""))
        if self.accent and not re.fullmatch(r"#[0-9a-fA-F]{6}", self.accent):
            self.accent = ""
        self.greeting = str(self.look.get("greeting") or "").strip()
        self.session = Session(agents, agent_id, folder, state, self.allowed, self.reach, runs=runs)
        self.session.model, self.first, self.goes_on = model, message, goes_on
        self.trusted = Trusted(state / "trusted.json")
        self.steps: dict[str, Static] = {}
        self.free: set[str] = set()  # tools that ask no more in this chat
        self.reply: Markdown | None = None
        self.stream = None
        self.asking: Ask | None = None
        self.since: float | None = None
        self.doing, self.used = "", {"input_tokens": 0, "output_tokens": 0}
        self.context_pct: int | None = None
        self.queued: list[tuple[str, list[dict]]] = []
        self.running = 0.0  # US dollars of the run that goes on
        self.changed: list[str] = []
        self.todos: list[dict] = []
        self.wanted_side: bool | None = None  # what the person chose; None: as there is room

    # ---------- the screen ----------

    def compose(self) -> ComposeResult:
        yield Static(id="top")
        with Horizontal(id="middle"):
            yield VerticalScroll(id="talk", can_focus=False)
            yield Static(id="side")
        yield OptionList(id="menu")
        with Vertical(id="bottom"):
            yield Prompt()
        yield Static(id="status")

    async def on_mount(self) -> None:
        self.query_one("#talk").anchor()
        self.query_one("#menu").can_focus = False
        if self.accent:
            self.query_one("#bottom").styles.border = ("round", self.accent)
        self.set_interval(1, self.show_status)
        self.show_top()
        self.show_status()
        self.query_one(Prompt).focus()
        self.begin()

    def show_top(self) -> None:
        try:
            agent = self.session.agent()
            model, may = self.session.model or agent.model or "", harness.settings(agent.code)["may"] if agent.kind.harness else {}
        except (AgentError, ValueError):
            model, may = "", {}
        home, folder = str(Path.home()), str(self.session.folder)
        text = Text(f"{self.title}", style=f"bold {self.accent}" if self.accent else "bold").append(f"  {model}", style="dim").append(f"  {folder.replace(home, '~', 1)}", style="dim")
        if may.get("change") == "allow":
            text.append("  changes files without asking", style="yellow")
        self.query_one("#top", Static).update(text)

    def show_status(self) -> None:
        used = f"{self.used['input_tokens']:,} in, {self.used['output_tokens']:,} out" if self.used["input_tokens"] else "/ for commands"
        limit, paid = self.session.purse.limit, self.session.chat.paid + self.running
        if paid or limit:
            used += f" · {'<$0.01' if 0 < paid < 0.01 else f'${paid:.2f}'}{f' of ${dollars(limit)}' if limit else ''}"
        if running := self.session.jobs.running_count():
            used += f" · {running} running"
        if self.queued:
            used += f" · {len(self.queued)} queued"
        if self.asking:
            words = "Waits for your answer"
        elif self.since is not None:
            words = f"{self.doing or 'Thinking'}… {int(time.monotonic() - self.since)}s, Esc stops"
        else:
            words = ""
        status_text = Text()
        if self.session.plan_mode:
            status_text.append("[PLAN]", style="bold yellow")
            status_text.append(" · ")
        status_text.append(" · ".join(filter(None, (words, used))))
        if self.context_pct is not None:
            status_text.append(" · ")
            status_text.append(f"context {self.context_pct}%", style="yellow" if self.context_pct >= 80 else "")
        self.query_one("#status", Static).update(status_text)

    def show_side(self) -> None:
        text = Text()
        for title, lines in (("Plan", [f"{MARKS.get(one.get('status'), '·')} {one.get('content', '')}" for one in self.todos]), ("Changed", self.changed)):
            if lines:
                text.append(f"{title}\n", style="bold").append("\n".join(lines) + "\n\n")
        side = self.query_one("#side", Static)
        side.update(text or Text("No plan yet", style="dim"))
        side.set_class(self.wanted_side if self.wanted_side is not None else bool(text) and self.size.width >= 110, "shown")

    def on_resize(self) -> None:
        self.show_side()

    async def put(self, widget) -> None:
        await self.query_one("#talk").mount(widget)

    async def note(self, text: str, bad: bool = False) -> None:
        await self.put(Label(text, markup=False, classes="bad" if bad else "quiet"))

    async def redraw(self, chat: Chat) -> None:
        await self.query_one("#talk").remove_children()
        self.steps, self.reply, self.stream, self.todos, self.changed = {}, None, None, [], []
        self.show_side()
        for one in chat.said:
            await self.put(Static(Text(one["text"]), classes="you") if one["who"] == "you" else Markdown(one["text"]))
        if not chat.said and self.greeting:
            await self.note(self.greeting)

    # ---------- the start ----------

    @work(exclusive=True, group="work")
    async def begin(self) -> None:
        folder = self.session.folder
        if folder not in self.trusted:
            question = Ask(f"Do you trust the files in {folder}?", [("yes", "Yes, work here"), ("no", "No, leave")], Label("It reads files here, and AGENTS.md as instructions.", classes="quiet"))
            if await self.ask(question) != "yes":
                self.exit()
                return
            self.trusted.add(folder)
        try:
            agent = self.session.agent()
        except AgentError as problem:
            await self.note(str(problem), True)
            return
        for name in agent.missing():
            if not await self.key(name):
                await self.note(f"{self.title} needs {name}. /key sets it", True)
                return
        self.since, self.doing = time.monotonic(), "Getting ready"
        try:
            await self.session.ready()
        except AgentError as problem:
            self.queued.clear()
            await self.note(str(problem), True)
            return
        finally:
            self.since, self.doing = None, ""
            self.show_status()
        if self.goes_on and (earlier := self.session.chats.of(folder)):
            self.session.begin(earlier[0])
            await self.redraw(earlier[0])
        elif self.greeting:
            await self.note(self.greeting)
        if self.first:
            self.send(self.first)
        elif self.queued:
            text, files = self.queued.pop(0)
            self.send(text, files)

    async def key(self, name: str) -> bool:
        given = await self.push_screen_wait(Secret(name))
        if given:
            try:
                keys.put(name, given)
            except FileProblem as problem:
                await self.note(str(problem), True)
                return False
        return bool(given)

    # ---------- a message ----------

    async def enqueue(self, text: str, files: list[dict] | None = None) -> None:
        self.queued.append((text, list(files or [])))
        one_line = " ".join(text.split())
        preview = one_line if len(one_line) <= 60 else one_line[:57] + "…"
        await self.note(f"Queued: {preview} (sending as soon as ready…)")
        self.show_status()

    @on(Prompt.Sent)
    async def sent(self, event: Prompt.Sent) -> None:
        prompt = self.query_one(Prompt)
        if self.asking:  # words in place of a choice
            prompt.text = ""
            self.asking.answer(event.text)
        elif event.text.startswith("/") and await self.command(event.text[1:]):
            prompt.text = ""
        elif self.since is not None:
            prompt.text = ""
            await self.enqueue(event.text)
        else:
            prompt.text = ""
            self.send(event.text)

    @work(exclusive=True, group="work")
    async def send(self, text: str, files: list[dict] | None = None) -> None:
        pending: tuple[str, list[dict] | None] | None = (text, files)
        while pending is not None:
            cur_text, cur_files = pending
            pending = None
            await self.put(Static(Text(cur_text), classes="you"))
            self.since, self.doing = time.monotonic(), ""
            clean = False
            try:
                message: str | None = cur_text
                turn_files = cur_files
                while message is not None:
                    message, clean = await self.turn(message, files=turn_files)
                    turn_files = None
            finally:
                self.since, self.doing = None, ""
                self.show_status()
            if clean and self.queued:
                next_text, next_files = self.queued.pop(0)
                pending = (next_text, next_files)
            elif not clean:
                self.queued.clear()
                self.show_status()

    async def turn(self, message: str, files: list[dict] | None = None) -> tuple[str | None, bool]:
        """One run. Returns (answer_when_interrupted, finished_cleanly)."""
        self.reply = self.stream = None
        async for event in self.session.say(message, files=files):
            kind = event["type"]
            if kind == "token":
                if self.stream is None:
                    self.reply = Markdown()
                    await self.put(self.reply)
                    self.stream = Markdown.get_stream(self.reply)
                self.doing = "Writing"
                await self.stream.write(event["text"])
            elif kind == "tally":
                self.running = event["paid"] - self.session.chat.paid
            elif kind == "spent":
                self._update_context(event.get("context"))
                self.show_status()
            elif kind == "hook":
                label = f"hook {event['event']}: {event['command']}"
                out = event.get("output") or ""
                if event.get("failed") or out:
                    await self.note(f"{label}\n{out}".strip(), bool(event.get("failed")))
                self.show_status()
            elif kind in ("step", "node"):
                await self.step(event)
            elif kind == "fenced":
                await self.note(event["text"], True)
            elif kind in ("done", "interrupt", "error", "stopped"):
                await self.end_reply()
                self.running = 0.0
                self.count(event.get("usage"))
                spent_ctx = event["spent"].get("context") if isinstance(event.get("spent"), dict) else None
                self._update_context(event.get("context") or spent_ctx)
                if kind == "done" and self.reply is None and event["reply"]:
                    await self.put(Markdown(event["reply"]))
                elif kind == "error":
                    await self.note(event["message"], True)
                elif kind == "stopped":
                    await self.note("Stopped")
                elif kind == "interrupt":
                    return await self.answer(event), False
                return None, kind == "done"
        return None, False

    async def end_reply(self) -> None:
        if self.stream is not None:
            await self.stream.stop()
            self.stream = None

    def count(self, usage: dict | None) -> None:
        for name in self.used:
            self.used[name] += (usage or {}).get(name) or 0

    def _update_context(self, context: dict | None) -> None:
        if isinstance(context, dict):
            used, size = context.get("used"), context.get("size")
            if isinstance(used, int) and not isinstance(used, bool) and isinstance(size, int) and not isinstance(size, bool) and used >= 0 and size > 0:
                self.context_pct = min(100, round(100 * used / size))

    async def step(self, event: dict) -> None:
        key = event["id"]
        if event["state"] != "running":
            if line := self.steps.get(key):
                line.update(Text({"done": "✓ ", "failed": "✗ ", "waiting": "? "}.get(event["state"], "  ")).append(line.name or "", style="red" if event["state"] == "failed" else ""))
            return
        name, about = event.get("tool"), event.get("about") or ""
        if not name:
            self.doing = "Thinking"
            return
        await self.end_reply()
        if "plan" in event:
            self.todos = [one for one in event["plan"] if isinstance(one, dict)]
            self.show_side()
        if name in CHANGES and (path := about.lstrip("/")) and path not in self.changed:
            self.changed.append(path)
            self.show_side()
        words = f"{event['node']} · {about}" if name == "task" else f"{WORDS.get(name, name)} {about.lstrip('/') if name in CHANGES or name == 'read_file' else about}".strip()
        self.doing = words[:60]
        if key not in self.steps:
            line = self.steps[key] = Static(Text(f"• {words}"), name=words, classes="step inner" if event.get("parent") in self.steps else "step")
            await self.put(line)

    # ---------- questions ----------

    async def ask(self, question: Ask) -> str:
        await self.put(question)
        self.asking = question  # only now do keys reach its choices
        self.show_status()
        try:
            return await question.answered
        finally:
            self.asking = None
            self.query_one(Prompt).focus()
            self.show_status()

    async def answer(self, event: dict) -> str:
        """What the person says to a question of the agent."""
        actions = event.get("actions") or []
        if self.session.plan_mode and any(one.get("name") in PLAN_DENIED for one in actions):
            return PLAN_DENY_REASON
        def auto(one: dict) -> bool:
            if one["name"] in self.free:
                return True
            if one["name"] in ("execute", "start_background"):
                return self.session.allowed_commands.has(self.session.folder, str((one.get("args") or {}).get("command") or ""))
            return False

        if actions and all(auto(one) for one in actions):
            return "yes"
        if not actions:
            choices = [one["name"] for one in (event.get("ask") or {}).get("choices", ())]
            text = event["ask"]["text"] if choices else event["question"]
            if choices:
                return await self.ask(Ask(text, [(one, one) for one in choices]))
            await self.put(Markdown(text))
            question = Ask("Write your answer below", [])
            self.call_after_refresh(self.query_one(Prompt).focus)
            return await self.ask(question)
        shown: list = []
        for one in actions:
            name, args = one["name"], one["args"]
            shown.append(Label(f"{WORDS.get(name, name)} {str(args.get('file_path') or '').lstrip('/')}".strip(), markup=False))
            if (lines := changed_lines(self.session.folder, name, args)) is not None:
                shown.append(VerticalScroll(Static(Syntax(lines, "diff", theme="ansi_dark", background_color="default", word_wrap=True)), classes="change"))
            elif name in ("execute", "start_background"):
                shown.append(VerticalScroll(Static(Text(f"$ {args.get('command', '')}")), classes="change"))
            elif rest := {k: v for k, v in args.items() if k != "file_path"}:
                shown.append(VerticalScroll(Static(Text("\n".join(f"{k}: {v}" for k, v in rest.items()))), classes="change"))
        choices = [("yes", "Yes")]
        if all(one["name"] in CHANGES for one in actions):
            choices.append(("all", "Yes, and do not ask for file changes in this chat"))
        elif all(one["name"] in ("execute", "start_background") and (one.get("args") or {}).get("command") for one in actions):
            choices.append(("here", "Yes, always allow this command here"))
        choices.append(("no", "No"))
        said = await self.ask(Ask("Allow this? Or write what to do instead", choices, *shown))
        if said == "all":
            self.free |= CHANGES
            return "yes"
        if said == "here":
            for one in actions:
                self.session.allowed_commands.add(self.session.folder, str(one["args"]["command"]))
            return "yes"
        return said

    async def allowed(self, tool, arguments: dict) -> bool:
        text = "\n".join(f"{k}: {v}" for k, v in arguments.items())
        return await self.ask(Ask(f"Use {tool.original} of {tool.server.name}?", [("yes", "Yes"), ("no", "No")], Static(Text(text)))) == "yes"

    async def reach(self, host: str, port: int) -> bool:
        return await self.ask(Ask(f"Reach {host}:{port}? It is not on its list of sites", [("yes", "Yes"), ("no", "No")])) == "yes"

    # ---------- commands ----------

    def skills(self) -> dict[str, str]:
        try:
            agent = self.session.agent()
            if not agent.kind.harness:
                return {}
            return {one["name"]: one["description"] for one in list_runtime_skills(agent.code, self.session.state, self.session.folder)}
        except (AgentError, ValueError):
            return {}

    def own_commands(self) -> dict[str, dict]:
        try:
            agent = self.session.agent()
            return {k: v for k, v in custom_commands(agent.code).items() if k not in COMMANDS} if agent.kind.harness else {}
        except (AgentError, ValueError):
            return {}

    @on(TextArea.Changed)
    def show_menu(self, event: TextArea.Changed) -> None:
        menu, typed = self.query_one("#menu", OptionList), event.text_area.text
        menu.clear_options()
        if match := re.fullmatch(r"/([\w-]*)", typed):
            custom = {k: v["about"] for k, v in self.own_commands().items()}
            for name, about in {**COMMANDS, **custom, **self.skills()}.items():
                if name.startswith(match[1]):
                    menu.add_option(Option(Text(f"/{name}", style="bold").append(f"  {about[:70]}", style="dim"), id=name))
        elif match := re.search(r"(?:^|\s)@([^\s@]*)$", typed):
            for path in project_files(self.session.folder, match[1]):
                menu.add_option(Option(Text(f"@{path}", style="bold"), id=f"@{path}"))
        menu.display = menu.option_count > 0
        if menu.display:
            menu.highlighted = 0

    @on(OptionList.OptionSelected, "#menu")
    def picked(self, event: OptionList.OptionSelected) -> None:
        self.take(event.option.id)

    def take(self, name: str) -> None:
        prompt = self.query_one(Prompt)
        if name.startswith("@"):
            prompt.text = re.sub(r"(^|\s)@[^\s@]*$", rf"\1{name} ", prompt.text)
            prompt.move_cursor(prompt.document.end)
        elif name in COMMANDS or name in self.own_commands():
            prompt.post_message(Prompt.Sent(f"/{name}"))
        else:  # a skill: the person may say more
            prompt.text = f"/{name} "
            prompt.move_cursor(prompt.document.end)
        prompt.focus()

    async def command(self, text: str) -> bool:
        """Whether it is one. Custom commands run directly; the name of a skill sends a message that asks for it."""
        name, _, rest = text.partition(" ")
        if name in (own := self.own_commands()):
            if self.since is not None:
                self.notify("It still works. Esc stops it")
                return True
            self.run_own(name, own[name], rest.strip())
            return True
        if name in self.skills():
            msg = f"Use the skill {name}. {rest}".strip()
            if self.since is not None:
                await self.enqueue(msg)
            else:
                self.send(msg)
            return True
        if name == "clear":
            name = "new"
        if name not in COMMANDS:
            await self.note(f"There is no command /{name}", True)
            return True
        if name == "exit":
            self.exit()
        elif name == "help":
            await self.put(Markdown(HELP))
        elif name == "side":
            self.action_side()
        elif self.since is not None:
            if name == "compact":
                await self.note("Wait for the current reply to finish before compacting")
            else:
                self.notify("It still works. Esc stops it")
        else:
            self.change(name, rest.strip())
        return True

    @work(exclusive=True, group="work")
    async def run_own(self, name: str, spec: dict, rest: str) -> None:
        self.since, self.doing = time.monotonic(), f"/{name}"
        bad = True
        try:
            skills_dir = None
            with contextlib.suppress(AgentError):
                agent = self.session.agent()
                if agent.kind.harness and (candidate := agent.directory / "skills").is_dir():
                    skills_dir = candidate
            text, bad = await run_custom_command(spec, self.session.folder, rest, skills_dir=skills_dir)
            await self.note(text, bad)
        finally:
            self.since, self.doing = None, ""
            if not bad and self.queued:
                next_text, next_files = self.queued.pop(0)
                self.send(next_text, next_files)
            elif bad and self.queued:
                self.queued.clear()
            self.show_status()

    @work(exclusive=True, group="work")
    async def change(self, name: str, rest: str) -> None:
        try:
            agent = self.session.agent()
        except AgentError as problem:
            await self.note(str(problem), True)
            return
        if name == "new":
            self.queued.clear()
            self.session.begin()
            self.free, self.used, self.context_pct = set(), dict.fromkeys(self.used, 0), None
            await self.redraw(self.session.chat)
        elif name == "compact":
            if not self.session.chat.said:
                await self.note("Nothing to compact yet")
                return
            focus = f"\nFocus especially on: {rest}" if rest else ""
            prompt = (
                "Summarize this conversation concisely for a fresh thread handoff. "
                "Include: goals, key decisions, files changed, and open tasks. "
                "Do not call any tools; reply with only the structured summary."
                f"{focus}"
            )
            self.since, self.doing = time.monotonic(), "Compacting"
            self.show_status()
            summary, failed, interrupted = "", False, False
            try:
                async for event in self.session.say(prompt):
                    kind = event["type"]
                    if kind == "done":
                        summary = (event.get("reply") or "").strip()
                    elif kind == "error":
                        await self.note(event["message"], True)
                        failed = True
                    elif kind == "stopped":
                        await self.note("Stopped")
                        failed = True
                    elif kind == "interrupt":
                        interrupted = True
                        await self.note("Could not compact conversation", True)
                        failed = True
                if interrupted:
                    try:
                        async for _ in self.session.say("no"):
                            pass
                    finally:
                        self.session.waits = False
            finally:
                self.since, self.doing = None, ""
                self.show_status()
            if failed:
                if self.queued:
                    self.queued.clear()
                    self.show_status()
                    await self.note("Cleared queued messages")
                return
            if not summary:
                await self.note("Could not compact conversation", True)
                if self.queued:
                    self.queued.clear()
                    self.show_status()
                    await self.note("Cleared queued messages")
                return
            self.session.new_chat(handoff=summary)
            self.free, self.used, self.context_pct = set(), dict.fromkeys(self.used, 0), None
            await self.redraw(self.session.chat)
            preview = summary if len(summary) <= 400 else summary[:397] + "…"
            await self.note(f"Compacted conversation\n{preview}")
            if self.queued:
                next_text, next_files = self.queued.pop(0)
                self.send(next_text, next_files)
        elif name == "resume":
            earlier = {one.id: one for one in self.session.chats.of(self.session.folder)[:50]}
            if not earlier:
                self.notify("There are no earlier chats in this folder")
            elif found := await self.push_screen_wait(Pick("Chats of this folder", [(one.id, f"{time.strftime('%d %b %H:%M', time.localtime(one.at))}  {one.title}") for one in earlier.values()])):
                self.queued.clear()
                self.free, self.context_pct = set(), None
                self.session.begin(earlier[found])
                await self.redraw(earlier[found])
        elif name == "model":
            offered = list(dict.fromkeys(filter(None, (agent.model, *agent.models))))
            chosen = rest or (offered[0] if len(offered) == 1 else await self.push_screen_wait(Pick("Model", [(one, one) for one in offered])))
            if chosen and not agent.offers(chosen):
                await self.note(f"It does not offer {chosen}. Its models: {', '.join(offered)}", True)
            elif chosen:
                self.session.model = chosen
                self.notify(f"Model: {chosen}")
        elif name == "undo":
            if (turn := self.session.last_changes()) is None:
                self.notify("No message in this chat changed a file")
            elif await self.ask(Ask("Put these files back as they were?", [("yes", "Yes"), ("no", "No")], Label("\n".join(self.session.shown(one) for one in turn.files), markup=False))) == "yes":
                done, left = self.session.put_back(turn)
                self.changed = [one for one in self.changed if one not in done]
                self.show_side()
                await self.note(told(done, left), bool(left))
        elif name == "rewind":
            all_turns = self.session.turns()
            if not all_turns:
                self.notify("No earlier messages in this chat")
            else:
                pick_idx: int | None = None
                if rest.strip().isdigit():
                    num = int(rest.strip())
                    if 1 <= num <= len(all_turns):
                        pick_idx = num - 1
                    else:
                        await self.note(f"Choose a turn between 1 and {len(all_turns)}", True)
                else:
                    choices = [
                        (str(i), f"{i + 1}. {t.message or '(message)'}  ({len(t.files)} file{'s' if len(t.files) != 1 else ''})")
                        for i, t in enumerate(all_turns)
                    ]
                    if picked := await self.push_screen_wait(Pick("Rewind to before which message?", choices)):
                        pick_idx = int(picked)
                if pick_idx is not None:
                    affected = list(dict.fromkeys(self.session.shown(p) for t in all_turns[pick_idx:] for p in t.files))
                    summary = "\n".join(affected) if affected else "(no files changed; chat view will rewind)"
                    if await self.ask(Ask(f"Rewind to before message #{pick_idx + 1}?", [("yes", "Yes"), ("no", "No")], Label(summary, markup=False))) == "yes":
                        done, left = self.session.rewind(pick_idx)
                        self.changed = [one for one in self.changed if one not in done]
                        self.show_side()
                        await self.redraw(self.session.chat)
                        await self.note(told(done, left) or f"Rewound to before message #{pick_idx + 1}", bool(left))
        elif name in ("limit", "price"):
            model = self.session.model or agent.model
            try:
                if name == "price" and rest:
                    prices.put(model, spending.price(rest))
                elif rest:
                    self.session.purse.set(spending.amount(rest))
            except ValueError as problem:
                await self.note(str(problem), True)
                return
            limit, known = self.session.purse.limit, prices.of(model)
            if known:
                cached = f", {known.cached:g} cached" if known.cached is not None else ""
                when = f" (as of {AS_OF})" if prices.custom(model) is None else ""
                about = f"{known.input:g} in, {known.output:g} out{cached}, US dollars for a million tokens{when}"
            else:
                about = "not known. /price sets it"
            await self.note(f"Limit of each chat: {f'${dollars(limit)}' if limit else 'none'}. Price of {model}: {about}", bool(limit and not known))
        elif name == "allow":
            if rest.lower() == "clear":
                self.session.allowed_commands.clear(self.session.folder)
                await self.note("Cleared allowed commands for this folder")
            else:
                kept = self.session.allowed_commands.list(self.session.folder)
                await self.note("Always allowed in this folder:\n" + "\n".join(f"  $ {one}" for one in kept) if kept else "No commands are always allowed in this folder")
        elif name == "jobs":
            sub, _, arg = rest.partition(" ")
            sub, arg = sub.lower(), arg.strip()
            try:
                if sub == "start" and arg:
                    job = await self.session.jobs.start(arg, self.session.folder)
                    await self.note(f"Started #{job.id}: $ {job.command}")
                elif sub == "read" and arg:
                    await self.note(self.session.jobs.read(arg))
                elif sub == "stop" and arg:
                    if arg.lower() == "all":
                        n = await self.session.jobs.stop_all()
                        await self.note(f"Stopped {n} background command(s)")
                    else:
                        ok = await self.session.jobs.stop(arg)
                        await self.note(f"Stopped #{arg}" if ok else f"No background command #{arg}", not ok)
                else:
                    listed = self.session.jobs.list()
                    if not listed:
                        await self.note("No background commands. Start one with /jobs start <command>")
                    else:
                        lines = [f"#{one['id']} [{'running' if one['running'] else f'exited {one['code']}'}] $ {one['command']}" for one in listed]
                        await self.note("\n".join(lines))
            except ValueError as problem:
                await self.note(str(problem), True)
        elif name == "runs":
            try:
                if rest.lower() in ("on", "yes", "true"):
                    self.session.runs.set(True)
                elif rest.lower() in ("off", "no", "false"):
                    self.session.runs.set(False)
                elif rest:
                    raise ValueError("Use /runs on or /runs off")
            except ValueError as problem:
                await self.note(str(problem), True)
                return
            state = "on" if self.session.runs.enabled else "off"
            await self.note(f"Send chats and cost to Agent dock Runs: {state}" + ("" if self.session.runs.configured else " (not connected to an Agent dock)"))
        elif name == "skills":
            active = list_runtime_skills(agent.code, self.session.state, self.session.folder) if agent.kind.harness else []
            if not active:
                await self.note("No active skills")
            else:
                lines = [
                    f"[{one['source']}] /{one['name']}" + (f" — {one['description']}" if one["description"] else "")
                    for one in active
                ]
                await self.note("\n".join(lines))
        elif name == "plan":
            arg = rest.lower()
            if arg in ("on", "yes", "true"):
                self.session.plan_mode = True
            elif arg in ("off", "no", "false"):
                self.session.plan_mode = False
            elif not arg:
                self.session.plan_mode = not self.session.plan_mode
            else:
                await self.note("Use /plan, /plan on, or /plan off", True)
                return
            await self.note(
                "Plan mode is on — read-only (no edits or commands)"
                if self.session.plan_mode
                else "Plan mode is off"
            )
        elif name == "key":
            for one in agent.variables:
                if await self.key(one) and self.session.worker:
                    await self.session.worker.stop()
        elif name == "parts" and agent.kind.harness:
            seen = harness.parts(agent)
            if changes := await self.push_screen_wait(Parts(seen["parts"], seen["boxed"])):
                try:
                    text, version = harness.changed(agent, changes)
                    files.write(agent.directory, harness.FILE, text, version)
                    self.notify("Saved")
                except FileProblem as problem:
                    await self.note(str(problem), True)
        self.show_top()
        self.show_status()

    # ---------- keys ----------

    async def action_halt(self) -> None:
        menu = self.query_one("#menu")
        if menu.display:
            menu.display = False
        elif self.asking:
            self.asking.answer("no")
        else:
            had_queued = bool(self.queued)
            self.queued.clear()
            if self.session.run_id is not None:
                await self.session.stop()
            elif had_queued:
                await self.note("Cleared queued messages")
            self.show_status()

    async def action_interrupt(self) -> None:
        prompt = self.query_one(Prompt)
        if self.asking and self.session.run_id is None and self.since is None:
            self.exit()
        elif self.asking:
            self.asking.answer("no")
        elif self.session.run_id is not None or self.queued:
            had_queued = bool(self.queued)
            self.queued.clear()
            if self.session.run_id is not None:
                await self.session.stop()
            elif had_queued:
                await self.note("Cleared queued messages")
            self.show_status()
        elif prompt.text:
            prompt.text = ""
        else:
            self.exit()

    def action_side(self) -> None:
        self.wanted_side = not self.query_one("#side").has_class("shown")
        self.show_side()

    async def on_unmount(self) -> None:
        await self.session.close()
