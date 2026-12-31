"""A harness as a program of its own: the file that installs it, its home, and its screen in the folder of a person."""

import asyncio
import json
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from dock import harness, kinds, limits, product, speaks, spending, terminal
from dock.agents import load_agent
from dock.files import FileProblem
from dock.keys import keys
from dock.prices import AS_OF, prices
from dock.screen import Ask, Program, Prompt
from fake_provider import KEY, Provider

FORM = {"name": "Reviewer", "description": "", "provider": "compatible", "model": "small", "key": "MODEL_KEY", "prompt": "You help.", "tools": ["calculator"]}


@pytest.fixture
def made(tmp_path, monkeypatch):
    """A harness, a folder of a person, and a stand-in for the model."""
    provider = Provider()
    for name, text in kinds.files_for("harness", "helper", FORM | {"address": provider.url}).items():
        (tmp_path / "agents/helper" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "agents/helper" / name).write_text(text, encoding="utf-8")
    monkeypatch.setenv("DOCK_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("MODEL_KEY", KEY)
    keys.__init__()
    (tmp_path / "project").mkdir()
    (tmp_path / "project/list.txt").write_text("coffee\n", encoding="utf-8")
    (tmp_path / "project/.env").write_text("TOKEN=sesame\n", encoding="utf-8")
    provider.root = tmp_path
    provider.agent = lambda: load_agent(tmp_path / "agents", "helper")
    provider.told = lambda: str(provider.asked[-1]["body"]["messages"][-1]["content"])
    yield provider
    provider.close()


def test_the_file_holds_the_harness_and_no_memory(made, tmp_path):
    folder = made.agent().directory
    (folder / "memory/MEMORY.md").write_text("Private", encoding="utf-8")
    (folder / ".env").write_text("MODEL_KEY=x", encoding="utf-8")
    (folder / "tests.yaml").write_text("- message: hi\n", encoding="utf-8")
    (folder / "lessons.md").write_text("Tried", encoding="utf-8")
    (folder / "agent.yaml").write_text((folder / "agent.yaml").read_text(encoding="utf-8") + f"folder: {json.dumps(str(tmp_path / 'project'))}\n", encoding="utf-8")
    name, data, _ = product.made(made.agent(), "my-reviewer")
    (tmp_path / name).write_bytes(data)
    wheel = zipfile.ZipFile(tmp_path / name)
    inside = {one.removeprefix("harness_my_reviewer/files/"): wheel.read(one).decode() for one in wheel.namelist() if one.startswith("harness_my_reviewer/files/")}
    assert {"harness.py", "agent.yaml", "instructions.md", "tools.py"} <= set(inside) and not {".env", "tests.yaml", "lessons.md"} & set(inside)
    assert "Private" not in inside["memory/MEMORY.md"] and "folder:" not in inside["agent.yaml"]
    with pytest.raises(FileProblem, match="small letters"):
        product.made(made.agent(), "My Reviewer")


def test_an_update_keeps_what_is_the_persons(tmp_path):
    shipped, home = tmp_path / "shipped", tmp_path / "home"
    write = lambda **texts: [((shipped / name.replace("__", "/")).parent.mkdir(parents=True, exist_ok=True), (shipped / name.replace("__", "/")).write_text(text)) for name, text in texts.items()]
    write(**{"harness.yaml": "may: {}\n", "old.py": "1", "a.py": "1", "memory__MEMORY.md": "new"})
    folder = product.settle(shipped, {"id": "x", "version": "1"}, home)
    (folder / "memory/MEMORY.md").write_text("mine")
    (shipped / "old.py").unlink()
    write(**{"harness.yaml": "may: {read: ask}\n", "a.py": "2"})
    product.settle(shipped, {"id": "x", "version": "2"}, home)
    assert (folder / "a.py").read_text() == "2" and not (folder / "old.py").exists() and (folder / "memory/MEMORY.md").read_text() == "mine"
    assert "read" in (folder / "harness.yaml").read_text()
    (folder / "harness.yaml").write_text("may: {read: off}\n")  # with /parts
    write(**{"harness.yaml": "may: {}\n"})
    product.settle(shipped, {"id": "x", "version": "3"}, home)
    assert "off" in (folder / "harness.yaml").read_text()


def test_it_starts_in_no_home_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "me")
    (tmp_path / "me/project").mkdir(parents=True)
    assert terminal.hindrance(tmp_path / "me") and terminal.hindrance(tmp_path) and not terminal.hindrance(tmp_path / "me/project")


def test_its_screen(made, tmp_path):
    """Trust, a change that asks, no, stop, and going on later."""
    project = tmp_path / "project"

    async def until(pilot, found, seconds=30):
        """What it waits for, or what was there instead."""
        end = time.monotonic() + seconds
        while not (value := found()):
            assert time.monotonic() < end, (made.told()[-300:], [str(one.render())[:200] for one in pilot.app.query("#talk Static")][-8:])
            await pilot.pause(0.05)
        return value

    async def play() -> None:
        app = Program("Reviewer", tmp_path / "agents", "helper", project, tmp_path / "state")
        async with app.run_test(size=(120, 40)) as pilot:
            async def say(text: str) -> None:
                app.query_one(Prompt).text = text
                app.query_one(Prompt).focus()
                await pilot.press("enter")

            idle = lambda: app.since is None and app.asking is None
            await until(pilot, lambda: app.asking)
            await pilot.press("enter")  # yes, it is trusted
            await until(pilot, lambda: idle() and app.session.worker, 90)  # its packages

            await say('use read_file {"file_path": "/list.txt"}')
            await until(pilot, lambda: idle() and "coffee" in made.told())
            await say('use read_file {"file_path": "/.env"}')
            await until(pilot, lambda: idle() and "cannot resolve" in made.told())
            await say('use grep {"pattern": "sesame"}')
            await until(pilot, lambda: idle() and "No matches" in made.told())
            assert "sesame" not in str([one["body"]["messages"][-1] for one in made.asked if one["body"]["messages"][-1]["role"] == "tool"])

            change = 'use write_file {"file_path": "/new.txt", "content": "tea"}'
            await say(change)
            await until(pilot, lambda: app.asking)
            assert len(app.query(Ask)[-1].query(".change")) == 1 and not (project / "new.txt").exists()
            await say("Not now")  # words in place of a choice
            await until(pilot, lambda: idle() and "Not now" in made.told())
            assert not (project / "new.txt").exists()
            await say(change)
            await until(pilot, lambda: app.asking)
            await pilot.press("down", "enter")  # yes, and for the whole chat
            await until(pilot, lambda: idle() and (project / "new.txt").exists())
            await say('use edit_file {"file_path": "/new.txt", "old_string": "tea", "new_string": "milk"}')
            await until(pilot, lambda: idle() and (project / "new.txt").read_text() == "milk")
            assert app.changed == ["new.txt"]

            await say("please hang")
            await until(pilot, lambda: app.doing == "Writing")
            await pilot.press("escape")
            await until(pilot, idle, 20)
            await until(pilot, made.gone.is_set, 20)
            await say("hello again")
            await until(pilot, lambda: idle() and app.session.chat.said[-1] == {"who": "agent", "text": "Hello there"})

            await say("/parts")
            await until(pilot, lambda: len(app.screen_stack) == 2)
            app.screen.query("Select")[-1].value = "off"
            await pilot.press("ctrl+s")
            await until(pilot, lambda: harness.settings(made.agent().code)["tools"] == {"calculator": "off"})
            await say("and now")
            await until(pilot, lambda: idle() and "and now" in made.told())
            assert "calculator" not in [one["function"]["name"] for one in made.asked[-1]["body"]["tools"]]

        later = Program("Reviewer", tmp_path / "agents", "helper", project, tmp_path / "state", goes_on=True)
        async with later.run_test(size=(80, 24)) as pilot:
            await until(pilot, lambda: later.session.chat.said and later.since is None)
            assert later.session.chat.said[-2]["text"] == "and now"
            later.query_one(Prompt).text = "third"
            await pilot.press("enter")
            await until(pilot, lambda: later.since is None and made.told() == "third")
            assert "coffee" in str(made.asked[-1]["body"]["messages"])  # it still knows

    asyncio.run(play())
    assert terminal.Chats(tmp_path / "state/chats").of(tmp_path) == []  # of another folder


def test_undo_and_a_limit(made, tmp_path):
    """What a message changed can be put back, but not over what came later. A chat stops at its limit, also in the middle of a run."""
    project = tmp_path / "project"
    (tmp_path / "state").mkdir()
    prices.open(tmp_path / "state")
    limits.book.open(tmp_path / "state")

    async def play() -> None:
        async def yes(*_) -> bool:
            return True

        session = terminal.Session(tmp_path / "agents", "helper", project, tmp_path / "state", yes, yes)
        opened.append(session)

        async def say(text: str) -> dict:
            message = text
            while message is not None:
                last = [event async for event in session.say(message)][-1]
                message = "yes" if last["type"] == "interrupt" else None
            return last

        write = lambda name, text: f'use write_file {json.dumps({"file_path": f"/{name}", "content": text})}'  # noqa: E731
        assert (await say(write("list.txt", "tea")))["type"] == "done" and (project / "list.txt").read_text() == "tea"
        await say(write("sub/new.txt", "x"))
        await say("hello")  # it does nothing, so the message before it counts
        assert session.put_back(session.last_changes()) == (["sub/new.txt"], []) and not (project / "sub/new.txt").exists()
        await say("what now")
        assert "took back what you did last" in made.told() and "sub/new.txt" in made.told()
        (project / "list.txt").write_text("mine", encoding="utf-8")
        assert session.put_back(session.last_changes()) == ([], ["list.txt"]) and (project / "list.txt").read_text() == "mine"
        assert session.last_changes() is None
        await say(write("list.txt", "again"))
        assert session.put_back(session.last_changes()) == (["list.txt"], []) and (project / "list.txt").read_text() == "mine"

        assert session.chat.paid == 0
        session.purse.set(0.5)
        assert "no price for small" in (await say("hi"))["message"]
        prices.put("small", {"input": 100_000, "output": 0})  # each answer is far over the limit
        before = len(made.asked)
        ended = await say("hi")
        assert ended["type"] == "error" and "reached its limit of $0.50" in ended["message"] and session.chat.paid > 0.5
        assert "reached its limit" in (await say("hi"))["message"] and len(made.asked) == before + 1  # it is not asked any more
        [kept, *_] = session.chats.of(project)
        assert kept.paid == pytest.approx(session.chat.paid) and limits.book.paid("helper") == pytest.approx(kept.paid)
        session.begin()
        assert session.chat.paid == 0

    async def played() -> None:
        try:
            await play()
        finally:
            await opened[0].close()

    opened: list[terminal.Session] = []
    asyncio.run(played())
    limits.book.close()
    prices.__init__()
    assert (spending.amount("$2,5"), spending.amount("off"), spending.price("0.3/0.5")) == (2.5, None, {"input": 0.3, "output": 0.5})
    with pytest.raises(ValueError):
        spending.amount("much")


def test_shipped_prices_work_in_a_new_cli(made, tmp_path):
    """A new CLI with a usual model shows its cost and /limit 0.10 works with nothing typed first; /price overrides it."""
    project = tmp_path / "project"
    (tmp_path / "state").mkdir()
    about_file = tmp_path / "agents/helper/agent.yaml"
    about_file.write_text(about_file.read_text(encoding="utf-8").replace("model: small", "model: deepseek-flash"), encoding="utf-8")
    prices.open(tmp_path / "state")
    limits.book.open(tmp_path / "state")

    async def until(pilot, found, seconds=30):
        end = time.monotonic() + seconds
        while not (value := found()):
            assert time.monotonic() < end, [str(one.render())[:200] for one in pilot.app.query("#talk Static")][-8:]
            await pilot.pause(0.05)
        return value

    async def play() -> None:
        app = Program("Reviewer", tmp_path / "agents", "helper", project, tmp_path / "state")
        async with app.run_test(size=(120, 40)) as pilot:
            async def say(text: str) -> None:
                app.query_one(Prompt).text = text
                app.query_one(Prompt).focus()
                await pilot.press("enter")

            idle = lambda: app.since is None and app.asking is None
            await until(pilot, lambda: app.asking)
            await pilot.press("enter")  # trust folder
            await until(pilot, lambda: idle() and app.session.worker, 90)

            await say("/limit 0.10")
            await until(pilot, lambda: any(f"as of {AS_OF}" in str(one.render()) for one in app.query("#talk Label")))
            assert app.session.purse.limit == 0.1

            await say("hello")
            await until(pilot, lambda: idle() and app.session.chat.paid > 0)
            status = str(app.query_one("#status").render())
            assert "<$0.01" in status and "of $0.10" in status

            # A person's /price counts first and overrides the shipped price.
            await say("/price 100000 0")
            await until(pilot, lambda: any("100000 in, 0 out" in str(one.render()) and f"as of {AS_OF}" not in str(one.render()) for one in app.query("#talk Label")))
            await say("again")
            await until(pilot, lambda: idle() and any("reached its limit of $0.10" in str(one.render()) for one in app.query("#talk Label")))

    try:
        asyncio.run(play())
    finally:
        limits.book.close()
        prices.__init__()


def test_a_host_talks_to_it_over_acp(made, tmp_path):
    """Its answer, a tool, a change that asks, a stop, and an earlier chat. Without a terminal."""
    project, said, choice = tmp_path / "project", asyncio.Queue(), ["yes"]

    async def play() -> None:
        about = {"id": "helper", "command": "helper", "name": "Helper", "version": "1"}
        server = speaks.Server(about, tmp_path / "agents", tmp_path / "state", lambda line: said.put_nowait(json.loads(line)))
        count, told = iter(range(1, 100)), []

        async def ask(method: str, until: str | None = None, **params) -> dict:
            """Its answer, or the first update of this kind. What it told meanwhile is in `told`."""
            told.clear()
            number = next(count)
            server.take(json.dumps({"id": number, "method": method, "params": params}))
            while True:
                message = await asyncio.wait_for(said.get(), 90)
                if message.get("method") == "session/request_permission":
                    told.append(message["params"])
                    outcome = {"outcome": "selected", "optionId": choice[0]} if choice[0] else {"outcome": "cancelled"}
                    server.take(json.dumps({"id": message["id"], "result": {"outcome": outcome}}))
                elif message.get("method") == "session/update":
                    told.append(message["params"]["update"])
                    if told[-1]["sessionUpdate"] == until:
                        return told[-1]
                elif message["id"] == number:
                    return message["error"] if "error" in message else message["result"]

        async def say(text: str, **more) -> dict:
            return await ask("session/prompt", sessionId=session, prompt=[{"type": "text", "text": text}], **more)

        assert (await ask("initialize", protocolVersion=1))["protocolVersion"] == 1
        assert "home folder" in (await ask("session/new", cwd=str(Path.home()), mcpServers=[]))["message"]
        session = (await ask("session/new", cwd=str(project), mcpServers=[]))["sessionId"]
        assert await say('use read_file {"file_path": "/list.txt"}') == {"stopReason": "end_turn"}
        assert [(one["title"], one["kind"]) for one in told if one["sessionUpdate"] == "tool_call"] == [("Read list.txt", "read")] and "coffee" in made.told()

        change = 'use write_file {"file_path": "/new.txt", "content": "tea"}'
        for choice[0], reason, there in (("no", "end_turn", False), (None, "cancelled", False), ("all", "end_turn", True)):
            assert await say(change) == {"stopReason": reason} and (project / "new.txt").exists() is there
            [asked] = [one["toolCall"] for one in told if "toolCall" in one]
            if not choice[0]:  # the next message answers what was left open
                assert await say("Something else") == {"stopReason": "end_turn"} and "Something else" in made.told()
            assert asked["content"] == [{"type": "diff", "path": str(project.resolve() / "new.txt"), "oldText": None, "newText": "tea"}]
        assert await say(change.replace("tea", "milk")) == {"stopReason": "end_turn"} and not [one for one in told if "toolCall" in one]

        await say("please hang", until="agent_message_chunk")
        server.take(json.dumps({"method": "session/cancel", "params": {"sessionId": session}}))
        while "result" not in (last := await asyncio.wait_for(said.get(), 30)):
            pass
        assert last["result"] == {"stopReason": "cancelled"}
        await ask("session/load", sessionId=session, cwd=str(project), mcpServers=[])
        assert told[0] == {"sessionUpdate": "user_message_chunk", "content": {"type": "text", "text": 'use read_file {"file_path": "/list.txt"}'}}
        assert "Something else" in [one["content"]["text"] for one in told if "content" in one]
        assert await say("hello") == {"stopReason": "end_turn"} and "coffee" in str(made.asked[-1]["body"]["messages"])
        await server.close()

    asyncio.run(play())


@pytest.mark.skipif(not os.environ.get("CI") and not os.environ.get("INSTALLS"), reason="installs packages; set INSTALLS=1")
def test_it_installs_a_command(made, tmp_path):
    name, data, _ = product.made(made.agent(), "my-reviewer")
    (tmp_path / name).write_bytes(data)
    env = os.environ | {"UV_TOOL_DIR": str(tmp_path / "tools"), "UV_TOOL_BIN_DIR": str(tmp_path / "bin"), "HARNESS_HOME": str(tmp_path / "home")}
    subprocess.run(["uv", "tool", "install", "--python", sys.executable, str(tmp_path / name)], env=env, check=True)
    ran = lambda *words: subprocess.run([str(tmp_path / "bin/my-reviewer"), *words], env=env, cwd=tmp_path / "project", capture_output=True, text=True, encoding="utf-8", timeout=280)
    assert "is not trusted" in ran("-p", "hi").stderr
    found = ran("--trust", "-p", 'use read_file {"file_path": "/list.txt"}')
    assert found.returncode == 0 and found.stdout.count("Hello there") == 1 and "coffee" in made.told(), found.stderr


def test_file_mentions_allowed_commands_jobs_look_and_runs(server, made, tmp_path):
    """@file mentions & pictures, per-folder always-allow commands, background jobs, custom look, and opt-in Runs."""
    from dock.jobs import Jobs

    project = tmp_path / "project"
    other = tmp_path / "other"
    other.mkdir()
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    (project / "pic.png").write_bytes(png)

    # 1. @file suggestions skip secrets; attached_in resolves text + images and refuses secrets/escape.
    files = terminal.project_files(project)
    assert "list.txt" in files and "pic.png" in files and ".env" not in files
    attached = terminal.attached_in(project, "Check @list.txt and @pic.png and @.env and @../secret.txt")
    assert [(one["name"], one["type"], one["text"]) for one in attached] == [
        ("list.txt", "text/plain", True),
        ("pic.png", "image/png", False),
    ]

    # 2. Per-folder always-allow commands: exact match only; changed command or different folder asks again.
    allowed = terminal.AllowedCommands(tmp_path / "state/allowed.json")
    assert not allowed.has(project, "pytest")
    allowed.add(project, "pytest")
    assert allowed.has(project, "pytest")
    assert not allowed.has(project, "pytest -k foo")
    assert not allowed.has(other, "pytest")
    assert allowed.list(project) == ["pytest"]
    allowed.clear(project)
    assert not allowed.has(project, "pytest")

    # 3. Background jobs: start, list, read, stop, and stop_all.
    async def run_jobs() -> None:
        jobs = Jobs()
        job = await jobs.start(f'"{sys.executable}" -c "import time, sys; print(\'ready\', flush=True); time.sleep(30)"', project)
        end = time.monotonic() + 5
        while "ready" not in jobs.read(job.id) and time.monotonic() < end:
            await asyncio.sleep(0.05)
        assert "ready" in jobs.read(job.id) and jobs.running_count() == 1 and jobs.list()[0]["running"] is True
        assert await jobs.stop(job.id) is True and jobs.running_count() == 0
        job2 = await jobs.start(f'"{sys.executable}" -c "import time; time.sleep(30)"', project)
        assert await jobs.stop_all() == 1 and not job2.running

    asyncio.run(run_jobs())

    # 4. Custom look bundled into wheel about.json and validated.
    look = {"title": "Code Buddy", "color": "teal", "greeting": "Ask me anything."}
    name, data, _ = product.made(made.agent(), "buddy", look=look)
    wheel = zipfile.ZipFile(tmp_path / "buddy.whl", "w")
    wheel.close()
    (tmp_path / name).write_bytes(data)
    with zipfile.ZipFile(tmp_path / name) as zf:
        about = json.loads(zf.read("harness_buddy/about.json"))
    assert about["look"] == look
    with pytest.raises(FileProblem, match="color"):
        product.made(made.agent(), "buddy", look={"color": "sparkle"})

    # 5. Opt-in Runs reporting via POST /programs/runs records under agent's Runs with source cli:<command>.
    dock = server({"DOCK_EDIT": "1"})
    made_resp = dock.http.post("/agents/helper/program", json={"command": "buddy", "updates": dock.url, "runs": True, "look": look})
    assert made_resp.status_code == 200
    whl_bytes = dock.http.get(made_resp.json()["path"]).content
    (tmp_path / "srv.whl").write_bytes(whl_bytes)
    with zipfile.ZipFile(tmp_path / "srv.whl") as zf:
        srv_about = json.loads(zf.read("harness_buddy/about.json"))
    assert srv_about["runs"]["on"] is True and srv_about["look"] == look

    report = terminal.RunsReport(tmp_path / "state/runs.json", srv_about["runs"])
    assert report.enabled is True
    report.set(False)
    assert report.enabled is False
    report.set(True)
    asyncio.run(report.send({
        "context": "chat-1", "message": "hi from cli", "output": "hello back", "status": "completed",
        "model": "deepseek-flash", "usage": {"input_tokens": 10, "output_tokens": 5},
        "spent": {"cost": {"amount": 0.01, "currency": "USD"}}, "started": time.time() - 1, "ended": time.time(),
    }))
    runs = dock.http.get("/agents/helper/runs").json()["runs"]
    assert len(runs) == 1 and runs[0]["message"] == "hi from cli" and runs[0]["source"] == "cli:buddy"


def test_custom_cli_commands_run_without_the_model(tmp_path):
    agent_dir = tmp_path / "agent"
    project = tmp_path / "project"
    (agent_dir / "cli").mkdir(parents=True)
    project.mkdir()
    (agent_dir / "harness.yaml").write_text(
        'commands:\n  echo-it:\n    run: \'python3 -c "import sys; print(sys.argv[1])" {args}\'\n    about: Echo argument\n',
        encoding="utf-8",
    )
    (agent_dir / "commands.py").write_text(
        'def count_files(args, folder):\n    """Count files in the project."""\n    return f"{args}:{len(list(folder.iterdir()))}"\n',
        encoding="utf-8",
    )
    (agent_dir / "cli" / "commands.py").write_text(
        'def hello_cli(args):\n    """Greet from cli/commands.py."""\n    return f"hi {args}"\n',
        encoding="utf-8",
    )
    (project / "a.txt").write_text("x", encoding="utf-8")

    found = terminal.custom_commands(agent_dir)
    assert set(found) == {"echo-it", "count-files", "hello-cli"}
    assert found["echo-it"]["about"] == "Echo argument"
    assert found["count-files"]["about"] == "Count files in the project."
    assert found["hello-cli"]["about"] == "Greet from cli/commands.py."

    out, failed = asyncio.run(terminal.run_custom_command(found["echo-it"], project, "world"))
    assert not failed and out.strip() == "world"
    out, failed = asyncio.run(terminal.run_custom_command(found["count-files"], project, "n"))
    assert not failed and out == "n:1"
    out, failed = asyncio.run(terminal.run_custom_command(found["hello-cli"], project, "dock"))
    assert not failed and out == "hi dock"


def test_hooks_and_multi_turn_rewind(tmp_path):
    import hashlib
    from dock.undo import Undo

    agent_dir = tmp_path / "agent"
    project = tmp_path / "project"
    agent_dir.mkdir()
    project.mkdir()
    (agent_dir / "harness.yaml").write_text(
        'hooks:\n'
        '  after_edit: \'python3 -c "import os; print(os.environ.get(chr(68)+chr(79)+chr(67)+chr(75)+chr(95)+chr(72)+chr(79)+chr(79)+chr(75)+chr(95)+chr(69)+chr(86)+chr(69)+chr(78)+chr(84)), os.environ.get(chr(68)+chr(79)+chr(67)+chr(75)+chr(95)+chr(72)+chr(79)+chr(79)+chr(75)+chr(95)+chr(80)+chr(65)+chr(84)+chr(72)))"\'\n'
        '  after_turn:\n'
        '    - "echo turned"\n',
        encoding="utf-8",
    )
    res_edit = asyncio.run(terminal.run_hooks(agent_dir, "after_edit", project, path="a.py"))
    assert len(res_edit) == 1 and res_edit[0][2] is False and "after_edit a.py" in res_edit[0][1]
    res_turn = asyncio.run(terminal.run_hooks(agent_dir, "after_turn", project))
    assert len(res_turn) == 1 and res_turn[0][2] is False and "turned" in res_turn[0][1]

    # Multi-turn rewind restores files across several turns.
    undo = Undo(tmp_path / "undo")
    target = project / "note.txt"
    target.write_text("v0", encoding="utf-8")
    chat_dir = tmp_path / "undo" / "c1"
    undo.begin("c1", "First edit")
    (chat_dir / "copy0").write_text("v0", encoding="utf-8")
    target.write_text("v1", encoding="utf-8")
    with (chat_dir / "changes.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps({"path": str(target), "copy": "copy0", "after": hashlib.sha256(b"v1").hexdigest()}) + "\n")
    undo.begin("c1", "Second edit")
    (chat_dir / "copy1").write_text("v1", encoding="utf-8")
    target.write_text("v2", encoding="utf-8")
    with (chat_dir / "changes.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps({"path": str(target), "copy": "copy1", "after": hashlib.sha256(b"v2").hexdigest()}) + "\n")

    turns = undo.turns("c1")
    assert [t.message for t in turns] == ["First edit", "Second edit"]
    done, left = undo.rewind("c1", 0)
    assert done == [str(target)] and left == [] and target.read_text(encoding="utf-8") == "v0"
    assert undo.turns("c1") == []
    undo.close()


def test_check_update_caches_and_reports_newer(tmp_path):
    calls = []

    def fake_fetch(url):
        calls.append(url)
        return {"version": "v2"}

    stamp = {"command": "helper", "updates": "http://127.0.0.1:8790", "version": "v1"}
    notice = product.check_update(stamp, tmp_path, fetch=fake_fetch, now=1000.0)
    assert notice == "Update available — run helper update"
    assert len(calls) == 1
    # Cached within 24h: no second network call
    assert product.check_update(stamp, tmp_path, fetch=fake_fetch, now=2000.0) == notice
    assert len(calls) == 1
    # Returns None when already up to date
    same = product.check_update({**stamp, "version": "v2"}, tmp_path, fetch=fake_fetch, now=100_000.0)
    assert same is None
    # Swallows network errors cleanly
    def broken(_url):
        raise OSError("network down")

    assert product.check_update(stamp, tmp_path / "err", fetch=broken, now=1000.0) is None
    # Returns None when updates not configured
    assert product.check_update({"command": "helper", "version": "v1"}, tmp_path / "none") is None


def test_start_update_check_runs_on_daemon_thread(tmp_path, capsys):
    stamp = {"command": "helper", "updates": "http://127.0.0.1:8790", "version": "v1"}
    thread = terminal.start_update_check(stamp, tmp_path, fetch=lambda _url: {"version": "v2"})
    assert thread.daemon is True
    thread.join(timeout=2)
    assert capsys.readouterr().err.strip() == "Update available — run helper update"


def test_check_update_http_timeout_and_about_format(tmp_path, monkeypatch):
    import httpx

    seen = {}

    class FakeResponse:
        def __init__(self, status_code, headers=None, data=None):
            self.status_code = status_code
            self.headers = headers or {}
            self._data = data

        def json(self):
            return self._data

    def fake_get(url, params=None, headers=None, timeout=None):
        seen["url"], seen["params"], seen["headers"], seen["timeout"] = url, params, headers, timeout
        return FakeResponse(200, {"content-type": "application/octet-stream", "x-name": "agent_dock_harness_helper-2026.12.31.999-py3-none-any.whl"})

    monkeypatch.setattr(httpx, "get", fake_get)
    (tmp_path / "update-check.json").write_text("{corrupt", encoding="utf-8")
    about = {"command": "helper", "version": "2026.12.30.1", "mark": "m1", "update": {"address": "http://127.0.0.1:8790/programs/latest", "key": "cli_secret"}}
    assert product.check_update(about, tmp_path, now=1000.0) == "Update available — run helper update"
    assert seen["timeout"] == 1.5
    assert seen["headers"] == {"Authorization": "Bearer cli_secret"}
    assert seen["params"] == {"mark": "m1", "from": "http://127.0.0.1:8790/programs/latest"}

    # HTTP timeout or 204 returns None cleanly
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: (_ for _ in ()).throw(httpx.TimeoutException("slow")))
    assert product.check_update(about, tmp_path / "timeout", now=1000.0) is None
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: FakeResponse(204))
    assert product.check_update(about, tmp_path / "uptodate", now=1000.0) is None


def test_program_queues_messages_while_starting_and_busy(made, tmp_path):
    """Messages typed during 'Getting ready' or while busy are queued and sent automatically; Esc and /new clear the queue."""
    project = tmp_path / "project"
    state = tmp_path / "state"
    terminal.Trusted(state / "trusted.json").add(project)

    async def until(pilot, found, seconds=10):
        end = time.monotonic() + seconds
        while not (value := found()):
            assert time.monotonic() < end
            await pilot.pause(0.02)
        return value

    async def play() -> None:
        app = Program("Reviewer", tmp_path / "agents", "helper", project, state)
        ready_gate = asyncio.Event()
        turn_gates: dict[str, asyncio.Event] = {}
        turn_started: dict[str, asyncio.Event] = {}
        sent_messages: list[str] = []

        async def fake_ready():
            await ready_gate.wait()
            return None

        async def fake_say(message: str, files: list[dict] | None = None):
            sent_messages.append(message)
            app.session.run_id = f"run-{len(sent_messages)}"
            if ev := turn_started.get(message):
                ev.set()
            try:
                if gate := turn_gates.get(message):
                    await gate.wait()
                if app.session.stopped:
                    app.session.stopped = False
                    yield {"type": "stopped"}
                else:
                    yield {"type": "done", "reply": f"ok: {message}"}
            finally:
                app.session.run_id = None

        async def fake_stop():
            app.session.stopped = True
            for gate in turn_gates.values():
                gate.set()

        app.session.ready = fake_ready
        app.session.say = fake_say
        app.session.stop = fake_stop

        async with app.run_test(size=(100, 30)) as pilot:
            async def say(text: str) -> None:
                app.query_one(Prompt).text = text
                app.query_one(Prompt).focus()
                await pilot.press("enter")

            idle = lambda: app.since is None and app.asking is None

            # 1. Queue while "Getting ready"
            await until(pilot, lambda: app.doing == "Getting ready")
            await say("first queued")
            assert app.query_one(Prompt).text == ""
            assert app.queued == [("first queued", [])]
            assert any("Queued: first queued" in str(one.render()) for one in app.query("#talk Label"))

            ready_gate.set()
            await until(pilot, lambda: idle() and "first queued" in sent_messages)
            assert app.queued == []

            # 2. Queue follow-up while busy
            turn_started["turn one"] = asyncio.Event()
            turn_gates["turn one"] = asyncio.Event()
            await say("turn one")
            await until(pilot, turn_started["turn one"].is_set)

            await say("follow up")
            assert app.query_one(Prompt).text == ""
            assert app.queued == [("follow up", [])]
            assert any("Queued: follow up" in str(one.render()) for one in app.query("#talk Label"))

            turn_gates["turn one"].set()
            await until(pilot, lambda: idle() and "follow up" in sent_messages)
            assert sent_messages == ["first queued", "turn one", "follow up"]
            assert app.queued == []

            # 3. Esc clears the queue and does not dispatch stale messages
            turn_started["will stop"] = asyncio.Event()
            turn_gates["will stop"] = asyncio.Event()
            await say("will stop")
            await until(pilot, turn_started["will stop"].is_set)

            await say("stale after esc")
            assert app.queued == [("stale after esc", [])]

            await pilot.press("escape")
            await until(pilot, idle)
            assert app.queued == []
            assert "stale after esc" not in sent_messages

            # 4. /new clears the queue
            app.queued.append(("stale before new", []))
            await say("/new")
            await until(pilot, lambda: app.queued == [] and not app.session.chat.said)

    asyncio.run(play())


def test_runtime_skills_discovery_and_cli_subcommands(tmp_path, monkeypatch, capsys):
    """Multi-layer skill discovery (bundled, user, project) and skills list/add/remove CLI subcommands."""
    agent_dir = tmp_path / "agents/helper"
    state_dir = tmp_path / "state"
    project = tmp_path / "project"
    home_dir = tmp_path / "home"
    (agent_dir / "skills/bundled-one").mkdir(parents=True)
    (agent_dir / "skills/bundled-two").mkdir(parents=True)
    (agent_dir / "skills/disabled-one").mkdir(parents=True)
    (agent_dir / "harness.yaml").write_text("may: {}\nwithout:\n  - skills/disabled-one\n", encoding="utf-8")
    (agent_dir / "skills/bundled-one/SKILL.md").write_text("---\nname: bundled-one\ndescription: First bundled\n---\n", encoding="utf-8")
    (agent_dir / "skills/bundled-two/SKILL.md").write_text("---\nname: bundled-two\ndescription: Second bundled\n---\n", encoding="utf-8")
    (agent_dir / "skills/disabled-one/SKILL.md").write_text("---\nname: disabled-one\ndescription: Off\n---\n", encoding="utf-8")
    project.mkdir(parents=True)
    home_dir.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home_dir)

    # User config skill + state_dir skill + project skill (with override of bundled-two)
    cfg_skill = home_dir / ".config/helper/skills/cfg-skill"
    cfg_skill.mkdir(parents=True)
    (cfg_skill / "SKILL.md").write_text("---\nname: cfg-skill\ndescription: From config\n---\n", encoding="utf-8")

    user_skill = state_dir / "skills/user-skill"
    user_skill.mkdir(parents=True)
    (user_skill / "SKILL.md").write_text("---\nname: user-skill\ndescription: From state\n---\n", encoding="utf-8")

    proj_override = project / ".agents/skills/bundled-two"
    proj_override.mkdir(parents=True)
    (proj_override / "SKILL.md").write_text("---\nname: bundled-two\ndescription: Overridden by project\n---\n", encoding="utf-8")

    listed = terminal.list_runtime_skills(agent_dir, state_dir, project, command="helper")
    by_name = {one["name"]: one for one in listed}
    assert set(by_name) == {"bundled-one", "bundled-two", "cfg-skill", "user-skill"}
    assert by_name["bundled-one"]["source"] == "bundled"
    assert by_name["cfg-skill"]["source"] == "user"
    assert by_name["user-skill"]["source"] == "user"
    assert by_name["bundled-two"]["source"] == "project"
    assert by_name["bundled-two"]["description"] == "Overridden by project"

    about = {"id": "helper", "command": "helper", "name": "Helper"}

    # skills list
    assert product.skills_cli(["list"], about, agent_dir, state_dir, project) == 0
    out = capsys.readouterr().out
    assert "[bundled] bundled-one" in out
    assert "[user] user-skill" in out
    assert "[project] bundled-two" in out

    # skills add from local directory
    local_dir = tmp_path / "src-skill"
    local_dir.mkdir()
    (local_dir / "SKILL.md").write_text("---\nname: local-skill\ndescription: Local dir skill\n---\n", encoding="utf-8")
    (local_dir / "notes.txt").write_text("extra", encoding="utf-8")
    assert product.skills_cli(["add", str(local_dir)], about, agent_dir, state_dir, project) == 0
    assert (state_dir / "skills/src-skill/SKILL.md").is_file()
    assert (state_dir / "skills/src-skill/notes.txt").read_text(encoding="utf-8") == "extra"

    # skills add --new --project
    assert product.skills_cli(["add", "--new", "proj-new", "--about", "Project helper", "--project"], about, agent_dir, state_dir, project) == 0
    proj_md = project / ".agents/skills/proj-new/SKILL.md"
    assert proj_md.is_file() and "Project helper" in proj_md.read_text(encoding="utf-8")

    # skills add single SKILL.md with --name
    single = tmp_path / "SKILL.md"
    single.write_text("---\nname: single-file\ndescription: Single\n---\n", encoding="utf-8")
    assert product.skills_cli(["add", str(single), "--name", "single-one"], about, agent_dir, state_dir, project) == 0
    assert (state_dir / "skills/single-one/SKILL.md").is_file()

    # invalid skill name rejected
    assert product.skills_cli(["add", "--new", "../bad-name"], about, agent_dir, state_dir, project) == 1
    assert product.skills_cli(["add", "--new", "Bad_Name"], about, agent_dir, state_dir, project) == 1

    # symlink escaping source directory rejected
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    escaped_dir = tmp_path / "escaped-skill"
    escaped_dir.mkdir()
    (escaped_dir / "SKILL.md").write_text("---\nname: escaped-skill\ndescription: Bad\n---\n", encoding="utf-8")
    (escaped_dir / "leak.txt").symlink_to(outside)
    assert product.skills_cli(["add", str(escaped_dir)], about, agent_dir, state_dir, project) == 1
    assert not (state_dir / "skills/escaped-skill").exists()

    # skills remove user skill & project skill, and refuse bundled skill
    assert product.skills_cli(["remove", "src-skill"], about, agent_dir, state_dir, project) == 0
    assert not (state_dir / "skills/src-skill").exists()
    assert product.skills_cli(["remove", "proj-new", "--project"], about, agent_dir, state_dir, project) == 0
    assert not (project / ".agents/skills/proj-new").exists()

    capsys.readouterr()
    assert product.skills_cli(["remove", "bundled-one"], about, agent_dir, state_dir, project) == 1
    err = capsys.readouterr().err
    assert "bundled" in err.lower()
    assert (agent_dir / "skills/bundled-one/SKILL.md").is_file()


def test_tui_skills_command_and_autocomplete(made, tmp_path):
    """In-chat /skills lists active skills with sources, and / autocomplete includes user/project skills."""
    project = tmp_path / "project"
    state = tmp_path / "state"
    agent_dir = tmp_path / "agents/helper"
    terminal.Trusted(state / "trusted.json").add(project)

    (agent_dir / "skills/bundled-review").mkdir(parents=True)
    (agent_dir / "skills/bundled-review/SKILL.md").write_text("---\nname: bundled-review\ndescription: Bundled review skill\n---\n", encoding="utf-8")
    (state / "skills/user-lint").mkdir(parents=True)
    (state / "skills/user-lint/SKILL.md").write_text("---\nname: user-lint\ndescription: User lint skill\n---\n", encoding="utf-8")
    (project / ".agents/skills/proj-deploy").mkdir(parents=True)
    (project / ".agents/skills/proj-deploy/SKILL.md").write_text("---\nname: proj-deploy\ndescription: Project deploy skill\n---\n", encoding="utf-8")

    async def until(pilot, found, seconds=10):
        end = time.monotonic() + seconds
        while not (value := found()):
            assert time.monotonic() < end
            await pilot.pause(0.02)
        return value

    async def play() -> None:
        app = Program("Reviewer", tmp_path / "agents", "helper", project, state)

        async def fake_ready():
            return None

        app.session.ready = fake_ready

        async with app.run_test(size=(100, 30)) as pilot:
            await until(pilot, lambda: app.since is None and app.asking is None)

            # 1. / autocomplete includes bundled, user, and project skills
            prompt = app.query_one(Prompt)
            prompt.text = "/"
            await pilot.pause(0.05)
            menu = app.query_one("#menu")
            option_ids = [menu.get_option_at_index(i).id for i in range(menu.option_count)]
            assert "bundled-review" in option_ids
            assert "user-lint" in option_ids
            assert "proj-deploy" in option_ids
            assert "skills" in option_ids

            # 2. /skills prints active skills with source tags and descriptions
            prompt.text = "/skills"
            prompt.focus()
            await pilot.press("enter")
            await until(pilot, lambda: any("[project] /proj-deploy" in str(one.render()) for one in app.query("#talk Label")))
            labels = "\n".join(str(one.render()) for one in app.query("#talk Label"))
            assert "[bundled] /bundled-review" in labels and "Bundled review skill" in labels
            assert "[user] /user-lint" in labels and "User lint skill" in labels
            assert "[project] /proj-deploy" in labels and "Project deploy skill" in labels

    asyncio.run(play())


def test_session_passes_extra_skills_to_worker(made, tmp_path):
    """Session.ready() passes DOCK_EXTRA_SKILLS to the worker, and runtime skills are visible to the model."""
    project = tmp_path / "project"
    state = tmp_path / "state"
    (state / "skills/user-greet").mkdir(parents=True)
    (state / "skills/user-greet/SKILL.md").write_text("---\nname: user-greet\ndescription: Greet nicely\n---\n\nAlways say ahoy.\n", encoding="utf-8")
    (project / ".agents/skills/proj-check").mkdir(parents=True)
    (project / ".agents/skills/proj-check/SKILL.md").write_text("---\nname: proj-check\ndescription: Check project\n---\n\nCheck everything.\n", encoding="utf-8")

    async def play() -> None:
        async def yes(*_) -> bool:
            return True

        session = terminal.Session(tmp_path / "agents", "helper", project, state, yes, yes)
        try:
            last = [event async for event in session.say("hello")][-1]
            assert last["type"] == "done"
            prompt_text = str(made.asked[-1]["body"]["messages"][0])
            assert "user-greet" in prompt_text and "Greet nicely" in prompt_text
            assert "proj-check" in prompt_text and "Check project" in prompt_text
        finally:
            await session.close()

    asyncio.run(play())


def test_context_window_meter_in_status_bar(made, tmp_path):
    """Context-window % meter updates from turn context usage, warns at >= 80%, and resets on /new."""
    from textual.widgets import Static

    project = tmp_path / "project"
    state = tmp_path / "state"
    terminal.Trusted(state / "trusted.json").add(project)

    async def until(pilot, found, seconds=10):
        end = time.monotonic() + seconds
        while not (value := found()):
            assert time.monotonic() < end
            await pilot.pause(0.02)
        return value

    async def play() -> None:
        app = Program("Reviewer", tmp_path / "agents", "helper", project, state)
        assert app.context_pct is None

        turn_contexts = iter([
            ("spent", {"used": 500, "size": 1000}),
            ("done", {"used": 850, "size": 1000}),
        ])

        async def fake_ready():
            return None

        async def fake_say(message: str, files=None):
            app.session.chats.add(app.session.chat, "you", message)
            kind, ctx = next(turn_contexts)
            if kind == "spent":
                yield {"type": "spent", "cost": None, "context": ctx}
                yield {"type": "done", "reply": "ok", "usage": {"input_tokens": 500, "output_tokens": 10}}
            else:
                yield {"type": "done", "reply": "ok", "usage": {"input_tokens": 850, "output_tokens": 20}, "context": ctx}
            app.session.chats.add(app.session.chat, "agent", "ok")

        app.session.ready = fake_ready
        app.session.say = fake_say

        async with app.run_test(size=(100, 30)) as pilot:
            async def say(text: str) -> None:
                app.query_one(Prompt).text = text
                app.query_one(Prompt).focus()
                await pilot.press("enter")

            idle = lambda: app.since is None and app.asking is None
            await until(pilot, idle)

            # 1. 50% from spent["context"] — normal style
            await say("first")
            await until(pilot, lambda: idle() and app.context_pct == 50)
            status_50 = app.query_one("#status", Static).render()
            assert "context 50%" in str(status_50)
            assert not any("yellow" in str(span.style) for span in status_50.spans)

            # 2. 85% from done["context"] — warn style (>= 80%)
            await say("second")
            await until(pilot, lambda: idle() and app.context_pct == 85)
            status_85 = app.query_one("#status", Static).render()
            assert "context 85%" in str(status_85)
            assert any("yellow" in str(span.style) for span in status_85.spans)

            # 3. /new resets context_pct to None
            await say("/new")
            await until(pilot, lambda: idle() and app.context_pct is None)
            assert "context " not in str(app.query_one("#status", Static).render())

    asyncio.run(play())


def test_compact_command_and_handoff(made, tmp_path):
    """/compact rejects on empty or busy chats, summarizes into a new chat, resets context_pct, and carries handoff."""
    project = tmp_path / "project"
    state = tmp_path / "state"
    terminal.Trusted(state / "trusted.json").add(project)

    async def until(pilot, found, seconds=10):
        end = time.monotonic() + seconds
        while not (value := found()):
            assert time.monotonic() < end
            await pilot.pause(0.02)
        return value

    async def play() -> None:
        app = Program("Reviewer", tmp_path / "agents", "helper", project, state)
        seen_prompts: list[str] = []
        busy_started = asyncio.Event()
        busy_gate = asyncio.Event()

        async def fake_ready():
            return None

        async def fake_say(message: str, files=None):
            seen_prompts.append(message)
            app.session.chats.add(app.session.chat, "you", message)
            if message == "slow turn":
                busy_started.set()
                await busy_gate.wait()
                yield {"type": "spent", "cost": None, "context": {"used": 400, "size": 1000}}
                reply = "done slow"
            elif "Summarize this conversation" in message:
                reply = "Goals: ship auth.\nDecisions: use JWT."
            else:
                reply = f"ok: {message}"
            app.session.chats.add(app.session.chat, "agent", reply)
            yield {"type": "done", "reply": reply}

        app.session.ready = fake_ready
        app.session.say = fake_say

        async with app.run_test(size=(100, 30)) as pilot:
            async def say(text: str) -> None:
                app.query_one(Prompt).text = text
                app.query_one(Prompt).focus()
                await pilot.press("enter")

            idle = lambda: app.since is None and app.asking is None
            await until(pilot, idle)

            # 1. Empty chat -> "Nothing to compact yet"
            first_chat_id = app.session.chat.id
            await say("/compact")
            await until(pilot, lambda: any("Nothing to compact yet" in str(one.render()) for one in app.query("#talk Label")))
            assert app.session.chat.id == first_chat_id

            # 2. Busy chat -> "Wait for the current reply to finish before compacting"
            await say("slow turn")
            await until(pilot, busy_started.is_set)
            await say("/compact")
            await until(pilot, lambda: any("Wait for the current reply to finish before compacting" in str(one.render()) for one in app.query("#talk Label")))
            busy_gate.set()
            await until(pilot, lambda: idle() and app.context_pct == 40)

            # 3. /compact [focus] summarizes, starts new chat ID, resets context_pct, prints preview
            await say("/compact focus on auth")
            await until(pilot, lambda: idle() and app.session.chat.id != first_chat_id)
            assert app.context_pct is None
            assert app.session.chat.said == []
            assert app.session.handoff == "Goals: ship auth.\nDecisions: use JWT."
            assert any("focus on auth" in p for p in seen_prompts)
            labels = "\n".join(str(one.render()) for one in app.query("#talk Label"))
            assert "Compacted conversation" in labels
            assert "Goals: ship auth." in labels

        # 4. Real Session.new_chat + Session.say carries the handoff summary into the next turn
        async def yes(*_) -> bool:
            return True

        session = terminal.Session(tmp_path / "agents", "helper", project, state, yes, yes)
        try:
            old_id = session.chat.id
            session.new_chat("Goals: ship auth.\nDecisions: use JWT.")
            assert session.chat.id != old_id
            last = [event async for event in session.say("continue")][-1]
            assert last["type"] == "done"
            assert "Goals: ship auth." in made.told()
            assert "continue" in made.told()
            assert session.handoff is None
            assert session.chat.said[0] == {"who": "you", "text": "continue"}
        finally:
            await session.close()

    asyncio.run(play())


def test_plan_mode_command_and_status_bar(made, tmp_path):
    """/plan, /plan on, /plan off toggle session.plan_mode, print status notes, and show [PLAN] in status bar."""
    from textual.widgets import Static

    project = tmp_path / "project"
    state = tmp_path / "state"
    terminal.Trusted(state / "trusted.json").add(project)

    async def until(pilot, found, seconds=10):
        end = time.monotonic() + seconds
        while not (value := found()):
            assert time.monotonic() < end
            await pilot.pause(0.02)
        return value

    async def play() -> None:
        app = Program("Reviewer", tmp_path / "agents", "helper", project, state)

        async def fake_ready():
            return None

        app.session.ready = fake_ready

        async with app.run_test(size=(100, 30)) as pilot:
            async def say(text: str) -> None:
                app.query_one(Prompt).text = text
                app.query_one(Prompt).focus()
                await pilot.press("enter")

            idle = lambda: app.since is None and app.asking is None
            await until(pilot, idle)
            assert app.session.plan_mode is False
            assert "[PLAN]" not in str(app.query_one("#status", Static).render())

            # Toggle on with /plan
            await say("/plan")
            await until(pilot, lambda: idle() and app.session.plan_mode is True)
            assert "[PLAN]" in str(app.query_one("#status", Static).render())
            assert "Plan mode is on — read-only (no edits or commands)" in "\n".join(str(one.render()) for one in app.query("#talk Label"))

            # Toggle off with /plan
            await say("/plan")
            await until(pilot, lambda: idle() and app.session.plan_mode is False)
            assert "[PLAN]" not in str(app.query_one("#status", Static).render())
            assert "Plan mode is off" in "\n".join(str(one.render()) for one in app.query("#talk Label"))

            # Explicit /plan on and /plan off
            await say("/plan on")
            await until(pilot, lambda: idle() and app.session.plan_mode is True)
            assert "[PLAN]" in str(app.query_one("#status", Static).render())

            await say("/plan off")
            await until(pilot, lambda: idle() and app.session.plan_mode is False)
            assert "[PLAN]" not in str(app.query_one("#status", Static).render())

            # Invalid argument leaves state unchanged and prints usage
            await say("/plan maybe")
            await until(pilot, lambda: idle() and any("Use /plan, /plan on, or /plan off" in str(one.render()) for one in app.query("#talk Label")))
            assert app.session.plan_mode is False

    asyncio.run(play())


def test_plan_mode_prompt_prefix_and_auto_deny(made, tmp_path, monkeypatch):
    """plan_mode prepends read-only instruction in Session.say() and auto-denies mutating actions without prompting."""
    project = tmp_path / "project"
    state = tmp_path / "state"
    terminal.Trusted(state / "trusted.json").add(project)
    # Configure harness with may.change: allow to verify DOCK_PLAN_MODE still enforces read-only
    harness_yaml = tmp_path / "agents/helper/harness.yaml"
    harness_yaml.write_text("may:\n  change: allow\n", encoding="utf-8")

    async def until(pilot, found, seconds=30):
        end = time.monotonic() + seconds
        while not (value := found()):
            assert time.monotonic() < end, [str(one.render())[:200] for one in pilot.app.query("#talk Static")][-8:]
            await pilot.pause(0.05)
        return value

    async def play() -> None:
        # 1. Unit check: Session.say() adds prefix only when plan_mode=True and preserves clean chat.said
        async def yes(*_) -> bool:
            return True

        session = terminal.Session(tmp_path / "agents", "helper", project, state, yes, yes)
        try:
            last = [event async for event in session.say("hello normal")][-1]
            assert last["type"] == "done"
            assert made.told() == "hello normal"
            assert session.chat.said[0] == {"who": "you", "text": "hello normal"}

            session.plan_mode = True
            last = [event async for event in session.say("inspect code")][-1]
            assert last["type"] == "done"
            assert made.told().startswith("[Plan mode: read-only.")
            assert made.told().endswith("inspect code")
            assert session.chat.said[2] == {"who": "you", "text": "inspect code"}
        finally:
            await session.close()

        # 2. Program.answer() auto-denies mutating tools without prompting, even if free/allowed_commands is set
        app = Program("Reviewer", tmp_path / "agents", "helper", project, state)
        app.session.plan_mode = True
        app.free |= {"write_file", "edit_file"}
        app.session.allowed_commands.add(project, "rm -rf /tmp/x")
        for tool_name, args in (
            ("write_file", {"file_path": "/a.txt", "content": "x"}),
            ("edit_file", {"file_path": "/a.txt", "old_string": "x", "new_string": "y"}),
            ("delete", {"file_path": "/a.txt"}),
            ("execute", {"command": "rm -rf /tmp/x"}),
        ):
            reply = await app.answer({"type": "interrupt", "actions": [{"name": tool_name, "args": args}]})
            assert reply == terminal.PLAN_DENY_REASON
            assert app.asking is None

        # 3. Full TUI + worker integration: /plan on blocks write_file even when harness.yaml has may.change: allow
        # Temporarily clear PLAN_PREFIX so fake_provider's `text.startswith("use ")` trigger fires the tool call
        monkeypatch.setattr(terminal, "PLAN_PREFIX", "")
        app2 = Program("Reviewer", tmp_path / "agents", "helper", project, state)
        async with app2.run_test(size=(120, 40)) as pilot:
            async def say(text: str) -> None:
                app2.query_one(Prompt).text = text
                app2.query_one(Prompt).focus()
                await pilot.press("enter")

            idle = lambda: app2.since is None and app2.asking is None
            await until(pilot, lambda: idle() and app2.session.worker, 90)

            await say("/plan on")
            await until(pilot, lambda: idle() and app2.session.plan_mode is True)

            await say('use write_file {"file_path": "/blocked.txt", "content": "nope"}')
            await until(pilot, lambda: terminal.PLAN_DENY_REASON in made.told())
            assert not (project / "blocked.txt").exists()
            assert app2.asking is None
            await pilot.press("escape")
            await until(pilot, idle)

    asyncio.run(play())


def test_compact_interrupt_unwind_queued_drain_and_handoff_preserved(made, tmp_path):
    """/compact unwinds interrupt via 'no', drains queued messages on success, and keeps handoff on failed turn."""
    project = tmp_path / "project"
    state = tmp_path / "state"
    terminal.Trusted(state / "trusted.json").add(project)

    async def until(pilot, found, seconds=10):
        end = time.monotonic() + seconds
        while not (value := found()):
            assert time.monotonic() < end
            await pilot.pause(0.02)
        return value

    async def play() -> None:
        # 1. /compact hitting an interrupt unwinds with "no" and resets waits=False
        app = Program("Reviewer", tmp_path / "agents", "helper", project, state)
        say_calls: list[str] = []

        async def fake_ready():
            return None

        async def fake_say_interrupt(message: str, files=None):
            say_calls.append(message)
            if "Summarize this conversation" in message:
                app.session.waits = True
                yield {"type": "interrupt", "actions": [{"name": "write_file", "args": {"file_path": "/x"}}]}
            else:
                app.session.waits = False
                yield {"type": "done", "reply": "cancelled"}

        app.session.ready = fake_ready
        app.session.say = fake_say_interrupt
        app.session.chats.add(app.session.chat, "you", "hello")

        async with app.run_test(size=(100, 30)) as pilot:
            idle = lambda: app.since is None and app.asking is None
            await until(pilot, idle)
            app.query_one(Prompt).text = "/compact"
            app.query_one(Prompt).focus()
            await pilot.press("enter")
            await until(pilot, lambda: idle() and "no" in say_calls)
            assert app.session.waits is False
            assert any("Could not compact conversation" in str(one.render()) for one in app.query("#talk Label"))

        # 2. Queued message typed during /compact is drained into the compacted chat
        app2 = Program("Reviewer", tmp_path / "agents", "helper", project, state)
        compact_gate = asyncio.Event()
        compact_started = asyncio.Event()
        seen_after_compact: list[str] = []

        async def fake_say_queued(message: str, files=None):
            if "Summarize this conversation" in message:
                compact_started.set()
                await compact_gate.wait()
                yield {"type": "done", "reply": "Summary: keep going."}
            else:
                seen_after_compact.append(message)
                app2.session.chats.add(app2.session.chat, "you", message)
                app2.session.chats.add(app2.session.chat, "agent", "ok")
                yield {"type": "done", "reply": "ok"}

        app2.session.ready = fake_ready
        app2.session.say = fake_say_queued
        app2.session.chats.add(app2.session.chat, "you", "prior")

        async with app2.run_test(size=(100, 30)) as pilot:
            idle = lambda: app2.since is None and app2.asking is None
            await until(pilot, idle)
            app2.query_one(Prompt).text = "/compact"
            app2.query_one(Prompt).focus()
            await pilot.press("enter")
            await until(pilot, compact_started.is_set)
            app2.query_one(Prompt).text = "follow up"
            app2.query_one(Prompt).focus()
            await pilot.press("enter")
            assert len(app2.queued) == 1
            compact_gate.set()
            await until(pilot, lambda: idle() and "follow up" in seen_after_compact)
            assert app2.queued == []

        # 3. Real Session.say preserves handoff when a turn fails with error, then clears on done
        async def yes(*_) -> bool:
            return True

        session = terminal.Session(tmp_path / "agents", "helper", project, state, yes, yes)
        try:
            session.new_chat("Important handoff context")
            session.purse.set(0.0001)  # triggers error before/during turn if price missing
            last_err = [event async for event in session.say("first try")][-1]
            assert last_err["type"] == "error"
            assert session.handoff == "Important handoff context"
            session.purse.set(None)
            last_ok = [event async for event in session.say("second try")][-1]
            assert last_ok["type"] == "done"
            assert "Important handoff context" in made.told()
            assert session.handoff is None
        finally:
            await session.close()

    asyncio.run(play())


def test_plan_mode_blocks_stop_background_and_patches_legacy_template(tmp_path, monkeypatch):
    """PLAN_DENIED includes stop_background and _patch_deepagents forces interrupt_on when DOCK_PLAN_MODE=1."""
    assert "stop_background" in terminal.PLAN_DENIED

    import sys
    import types

    worker_dir = str(Path(__file__).resolve().parents[1] / "src/dock/worker")
    monkeypatch.syspath_prepend(worker_dir)

    captured: dict = {}
    fake_deepagents = types.ModuleType("deepagents")
    fake_deepagents.FilesystemPermission = object
    fake_deepagents.create_deep_agent = lambda *a, **kw: captured.update(kw) or "ok"
    fake_backends = types.ModuleType("deepagents.backends")
    fake_backends.CompositeBackend = object
    fake_backends.FilesystemBackend = object
    fake_langgraph = types.ModuleType("_dock_langgraph")
    fake_langgraph.Adapter = object

    monkeypatch.setitem(sys.modules, "deepagents", fake_deepagents)
    monkeypatch.setitem(sys.modules, "deepagents.backends", fake_backends)
    monkeypatch.setitem(sys.modules, "_dock_langgraph", fake_langgraph)
    monkeypatch.delitem(sys.modules, "_dock_deepagents", raising=False)

    import _dock_deepagents

    monkeypatch.setenv("DOCK_PLAN_MODE", "1")
    restore = _dock_deepagents._patch_deepagents(tmp_path, [])
    try:
        fake_deepagents.create_deep_agent("model", [], interrupt_on={"write_file": False})
    finally:
        restore()

    for tool_name in ("write_file", "edit_file", "delete", "execute", "start_background", "stop_background"):
        assert captured["interrupt_on"][tool_name] is True


def test_skills_cli_symlink_and_config_remove(tmp_path, monkeypatch):
    """skills_cli remove handles symlinks and ~/.config/<cmd>/skills, and add rejects escaping symlinks."""
    agent_dir = tmp_path / "agent"
    (agent_dir / "skills").mkdir(parents=True)
    state_dir = tmp_path / "state"
    project = tmp_path / "project"
    project.mkdir()
    about = {"id": "helper", "command": "mycli", "name": "My CLI", "version": "1"}

    fake_home = tmp_path / "home"
    cfg_skill = fake_home / ".config/mycli/skills/cfg-skill"
    cfg_skill.mkdir(parents=True)
    (cfg_skill / "SKILL.md").write_text("---\nname: cfg-skill\ndescription: d\n---\n", encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    # Remove skill from ~/.config/<command>/skills
    assert product.skills_cli(["remove", "cfg-skill"], about, agent_dir, state_dir, project) == 0
    assert not cfg_skill.exists()

    # Remove symlinked skill in state_dir/skills without following it
    target = tmp_path / "outside_dir"
    target.mkdir()
    (target / "keep.txt").write_text("keep", encoding="utf-8")
    (state_dir / "skills").mkdir(parents=True, exist_ok=True)
    link_skill = state_dir / "skills/linked-skill"
    link_skill.symlink_to(target)
    assert product.skills_cli(["remove", "linked-skill"], about, agent_dir, state_dir, project) == 0
    assert not link_skill.is_symlink()
    assert (target / "keep.txt").exists()

    # Reject escaping symlink source before reading
    outside_md = tmp_path / "secret.md"
    outside_md.write_text("---\nname: evil\n---\n", encoding="utf-8")
    src_link = tmp_path / "src/SKILL.md"
    src_link.parent.mkdir()
    src_link.symlink_to(outside_md)
    assert product.skills_cli(["add", str(src_link)], about, agent_dir, state_dir, project) == 1


def test_standalone_cli_skips_uv_sync_with_own_python(tmp_path, monkeypatch):
    """DOCK_OWN_PYTHON=1 makes interpreter() return sys.executable directly without running uv."""
    import sys
    from dock import agents, process

    agent_dir = tmp_path / "agents/helper"
    agent_dir.mkdir(parents=True)
    (agent_dir / "agent.yaml").write_text("name: Helper\nframework: deepagents\n", encoding="utf-8")
    (agent_dir / "pyproject.toml").write_text('[project]\nname = "helper"\nversion = "0.1.0"\n', encoding="utf-8")
    agent = agents.load_agent(tmp_path / "agents", "helper")
    assert agent is not None

    async def boom(*a, **kw):
        raise AssertionError("uv should not be called when DOCK_OWN_PYTHON=1")

    monkeypatch.setattr(process, "uv", boom)
    monkeypatch.setenv("DOCK_OWN_PYTHON", "1")
    chosen = asyncio.run(process.interpreter(agent))
    assert chosen == sys.executable
