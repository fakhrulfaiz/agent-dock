"""Coding agents, with a stand-in program (fake_acp.py): permissions, conversations, and what is refused."""

import contextlib
import os
import shutil
import time
from pathlib import Path

import psutil
import pytest

import dock

from helpers import reply_of, running, said, state_of, wait_until
from samples import fake_programs, write_coding

QUESTION = "OpenCode asks for permission:\nRun a command\nrm -r build\n\n1. Allow once\n2. Always allow\n3. Reject"


def test_nothing_happens_without_a_clear_yes(coding):
    start, directory, ran = coding
    dock = start()
    asked = dock.send("repo", "c", "ask twice")
    assert state_of(asked) == "INPUT_REQUIRED" and said(asked) == QUESTION
    for unclear in ("yes please", "ok", "4", "0", "allow", ""):
        again = dock.send("repo", "c", unclear)
        assert state_of(again) == "INPUT_REQUIRED" and said(again).endswith(QUESTION), unclear
    assert ran() == [] and dock.context("repo", "c")["waiting"]
    second = dock.send("repo", "c", "Yes.")
    assert state_of(second) == "INPUT_REQUIRED" and "\nmake\n" in said(second) and ran() == ["rm -r build"]
    done = dock.send("repo", "c", "reject")
    assert (state_of(done), reply_of(done)) == ("COMPLETED", "a") and ran() == ["rm -r build"]
    latest = dock.http.get("/agents/repo/runs").json()["runs"][0]["id"]
    assert "refused" in [s["state"] for s in dock.http.get(f"/agents/repo/runs/{latest}").json()["steps"]]
    assert done["status"].get("message") is None and not dock.context("repo", "c")["waiting"]

    dock.send("repo", "c", "ask")
    assert reply_of(dock.send("repo", "c", "no")) == "c"
    dock.send("repo", "c", "ask")
    assert reply_of(dock.send("repo", "c", "2")) == "b" and ran() == ["rm -r build"] * 2

    # While a question is open the agent takes no other conversation. Stopping it frees the agent and refuses the request.
    open_question = dock.send("repo", "c", "ask")
    processes = dock.agent_processes()  # two on Windows: Python and its launcher
    waiting = dock.stream("repo", "other", "hi")
    next(waiting)
    wait_until(lambda: [r["state"] for r in dock.http.get("/runs").json()["runs"]] == ["waiting"])
    assert state_of(dock.rpc("repo", "CancelTask", {"id": open_question["id"]})["result"]) == "CANCELED"
    assert state_of(list(waiting)[-1]["statusUpdate"]) == "COMPLETED"
    assert not any(map(running, processes)) and len(ran()) == 2


def test_stopping_an_old_question_frees_the_agent(coding):
    start, _, ran = coding
    dock = start(DOCK_ANSWER_MINUTES="0.2")
    asked = dock.send("repo", "c", "ask")
    processes = dock.agent_processes()
    time.sleep(8)  # longer than the SDK keeps the task, shorter than the question waits
    assert dock.context("repo", "c")["waiting"]
    assert state_of(dock.rpc("repo", "CancelTask", {"id": asked["id"]})["result"]) == "CANCELED"
    wait_until(lambda: not any(map(running, processes)), 2)
    assert dock.http.get("/runs").json()["questions"] == [] and ran() == []
    assert dock.http.get("/agents/repo/runs").json()["runs"][0]["status"] == "cancelled"


def test_a_question_nobody_answers(coding):
    start, _, ran = coding
    dock = start(DOCK_ANSWER_MINUTES="0.02")
    asked = dock.send("repo", "c", "ask")
    wait_until(lambda: not dock.context("repo", "c")["waiting"])
    task = wait_until(lambda: (t := dock.rpc("repo", "GetTask", {"id": asked["id"]})["result"]) and state_of(t) == "FAILED" and t)
    assert said(task) == "Nobody answered" and ran() == []
    assert dock.http.get("/agents/repo/runs").json()["runs"][0]["status"] == "failed"
    dock.stop()

    dock = start()
    asked = dock.send("repo", "c", "ask")
    dock.stop()
    dock = start()
    assert dock.context("repo", "c") == {"known": True, "waiting": False}
    assert said(dock.rpc("repo", "GetTask", {"id": asked["id"]})["result"]) == "agent-dock stopped before anybody answered"
    assert ran() == []

    # The program is gone while it waits: the answer goes nowhere, and says so.
    dock.send("repo", "c", "ask")
    processes = dock.agent_processes()  # two on Windows: Python and its launcher
    for process in processes:
        with contextlib.suppress(psutil.NoSuchProcess):  # the launcher ends with the other
            psutil.Process(process).kill()
    wait_until(lambda: not any(map(running, processes)))
    failed = dock.send("repo", "c", "yes")
    assert state_of(failed) == "FAILED" and "ended while it waited" in said(failed)
    assert reply_of(dock.send("repo", "c", "hi")) == "got hi" and ran() == []


def test_conversations_models_and_words_of_the_program(coding):
    start, directory, _ = coding
    lines = lambda: (directory / "lines").read_text().splitlines()
    write_coding(directory.parent, "free")
    dock = start()
    for agent in ("repo", "free"):
        inside = dock.http.get(f"/agents/{agent}/inside").json()
        assert (inside["models"], inside["model"]) == ([{"id": "small", "name": "small"}, {"id": "big", "name": "Big one"}], "small")
    assert not list((directory / "sessions").iterdir())  # asking for the models leaves nothing behind
    assert reply_of(dock.send("free", "c", "hi", model="big")) == "got hi"
    assert said(dock.send("free", "c", "hi", model="huge")) == "OpenCode has no model 'huge'"
    assert "does not offer the model 'huge'" in said(dock.send("repo", "c", "hi", model="huge"))
    first = dock.send("repo", "c", "one", history="We spoke before")
    assert reply_of(first).endswith("New message:\none") and "SECRET" not in str(first)
    dock.send("repo", "other", "elsewhere")
    usage = list(dock.stream("repo", "c", "two", model="big"))[-1]["statusUpdate"]["metadata"]["usage"]
    assert usage == {"input_tokens": 3, "output_tokens": 4, "cached_tokens": 1}
    assert lines().count("model big") == 1 and "model small" not in lines()
    for message, more, problem in (
        ("x", {"model": "unknown"}, "OpenCode has no model 'unknown'"), ("refuse", {}, "OpenCode refused this message"),
        ("signed out", {}, "Sign in to OpenCode first: run opencode auth login in a terminal"),
    ):
        assert said(dock.send("repo", "c", message, **more)) == problem
    dock.stop()

    dock = start()
    told = reply_of(dock.send("repo", "c", "remember"))
    assert "|two|" in told and "elsewhere" not in told and "REPLAYED" not in told
    dock.stop()
    shutil.rmtree(directory / "sessions")
    dock = start()
    assert said(dock.send("repo", "c", "remember")) == "OpenCode cannot continue this conversation. Start a new one"


def test_what_a_step_changes_is_shown_before_it_happens(coding):
    start, _, ran = coding
    dock = start()
    metadata = [e["statusUpdate"].get("metadata") or {} for e in dock.stream("repo", "c", "edit") if "statusUpdate" in e]
    assert [m["plan"] for m in metadata if "plan" in m] == [[{"text": "Change it", "state": "running"}, {"text": "Test it", "state": "pending"}]]
    ask = metadata[-1]["ask"]
    assert [c["name"] for c in ask["choices"]] == ["Allow once", "Always allow", "Reject"] and "1." not in ask["text"]
    assert ask["title"] == "notes.txt" and ask["command"] == "" and len(ask["paths"]) == 1
    change = {"path": "notes.txt", "new": False, "text": "@@ -1,2 +1,3 @@\n one\n-two\n+TWO\n+three", "added": 2, "removed": 1, "cut": 0}
    step = [m["node"] for m in metadata if m.get("node", {}).get("id") == ask["step"]][-1]
    assert step["work"]["changes"] == [change] and ran() == []

    done = dock.send("repo", "c", ask["choices"][0]["name"])
    assert reply_of(done) == "ok" and len(ran()) == 1
    latest = dock.http.get("/agents/repo/runs").json()["runs"][0]["id"]
    [kept] = [s for s in dock.http.get(f"/agents/repo/runs/{latest}").json()["steps"] if s["path"] == "tool"]
    assert kept["state"] == "done" and kept["work"]["changes"] == [change] and kept["work"]["output"] == "it worked"


def test_what_is_refused(server, tmp_path):
    agents, home = tmp_path / "agents", tmp_path / "code"
    home.mkdir()
    programs = fake_programs(tmp_path / "bin", "opencode", "pi")
    cases = {
        "nofolder": ("folder: /not/there\n", "opencode", "There is no folder"),
        "agents": (f"folder: '{agents}'\n", "opencode", "holds agents or saved conversations"),
        "above": (f"folder: '{tmp_path}'\n", "opencode", "holds agents or saved conversations"),
        "neighbour": ("folder: ../above\n", "opencode", "holds agents or saved conversations"),
        "own": ("folder: .\n", "opencode", "holds agents or saved conversations"),
        "state": (f"folder: '{tmp_path / 'state'}'\n", "opencode", "holds agents or saved conversations"),
        "silent": ("", "pi", "Pi changes files and runs commands without asking. To accept that, write asks: never"),
        "halfpi": ("asks: never\n", "pi", "pi-acp is not installed. Install it with: npm install -g pi-acp"),
        "loud": ("asks: never\n", "opencode", "OpenCode always asks before it runs commands"),
        "strange": ("", "bash", "program in agent.yaml must be one of"),
        "nomode": ("", "opencode", None),
        "good": (f"folder: '{home}'\n", "opencode", None),
        "twin": (f"folder: '{home}'\n", "opencode", None),
    }
    for name, (extra, program, _) in cases.items():
        write_coding(agents, name, extra, program)
    dock = server(programs | {"DOCK_EDIT": "1"})
    listed = {a["id"]: a for a in dock.http.get("/agents").json()["agents"]}
    for name, (_, _, problem) in cases.items():
        assert (problem is None and listed[name]["state"] == "ready") or problem in listed[name]["problem"], listed[name]
    inside = dock.http.get("/agents/good/inside").json()
    assert (inside["program"], inside["folder"], inside["asks"]) == ("opencode", str(home), None)
    assert "no sandbox" in inside["warnings"][0] and inside["warnings"][1].startswith("Twin works in the same folder")

    fake_programs(tmp_path / "bin", "pi-acp")
    form = {"kind": "coding", "id": "mypi", "name": "My Pi", "program": "pi", "folder": str(home)}
    assert "acts without asking" in dock.http.post("/agents", json=form).json()["error"]
    assert dock.http.post("/agents", json=form | {"accept": True}).status_code == 200
    assert dock.http.get("/agents/mypi/inside").json()["warnings"][0].startswith("Does not ask before it acts")
    assert reply_of(dock.send("mypi", "c", "hi")) == "got hi"
    assert "could not be set to ask" in said(dock.send("nomode", "c", "hi"))
    dock.send("good", "c", "ask")
    assert dock.http.request("DELETE", "/agents/good", json={"confirm": "Good"}).status_code == 200
    assert not [p for p in agents.iterdir() if p.name == "good"] and home.exists()


def test_installing_one_on_the_page(server, tmp_path):
    fake_programs(tmp_path / "bin", "npm", script="fake_npm.py")
    without = [d for d in os.environ["PATH"].split(os.pathsep) if not shutil.which("claude-agent-acp", path=d)]
    dock = server({"DOCK_EDIT": "1", "PATH": os.pathsep.join([str(tmp_path / "bin"), *without])})
    claude = lambda found: next(p for p in found.json()["programs"] if p["id"] == "claude")
    assert claude(dock.http.get("/programs"))["missing"] == ["claude-agent-acp"]

    (tmp_path / "broken").touch()
    refused = dock.http.post("/programs/claude/install", json={})
    assert refused.status_code == 502 and refused.json()["error"] == "Claude Agent could not be installed: 404 Not Found - no such package"
    assert list((tmp_path / "state" / "programs").iterdir()) == []
    (tmp_path / "broken").unlink()
    assert claude(dock.http.post("/programs/claude/install", json={}))["missing"] == []
    assert "@agentclientprotocol/claude-agent-acp@" in (tmp_path / "npm.txt").read_text()
    assert dock.http.post("/programs/bash/install", json={}).status_code == 404

    form = {"kind": "coding", "id": "helper", "name": "Helper", "program": "claude", "with_key": True, "key_name": "ANTHROPIC_API_KEY_WORK"}
    assert dock.http.post("/agents", json=form).status_code == 200
    assert dock.http.get("/agents/helper/inside").json()["missing"] == ["ANTHROPIC_API_KEY_WORK"]
    dock.http.put("/keys/ANTHROPIC_API_KEY_WORK", json={"value": "made-up"})
    assert state_of(dock.send("helper", "c", "hi")) == "COMPLETED"


def test_each_agent_can_have_an_account_of_its_own(server, tmp_path):
    home = tmp_path / "home"
    (home / ".claude-odd").mkdir(parents=True)  # nobody signed in there
    fakes = fake_programs(tmp_path / "bin", "claude-agent-acp")
    dock = server(fakes | {"DOCK_EDIT": "1", "HOME": str(home), "USERPROFILE": str(home)})
    form = {"kind": "coding", "name": "Helper", "program": "claude"}
    for name, account in (("usual", ""), ("office", "work")):
        assert dock.http.post("/agents", json={**form, "id": name, "account": account}).status_code == 200
    assert "small letters" in dock.http.post("/agents", json={**form, "id": "bad", "account": "../x"}).json()["error"]
    claude = lambda: next(p for p in dock.http.get("/programs").json()["programs"] if p["id"] == "claude")
    listed = lambda: next(a for a in dock.http.get("/agents").json()["agents"] if a["id"] == "office")
    assert (claude()["signed_in"], claude()["accounts"]) == (False, []) and "ACCOUNT" in claude()["sign_in_as"]
    assert "Nobody is signed in to Claude Code as work yet: press Sign in on the page" in listed()["problem"] and ".claude-work" in listed()["problem"]

    (home / ".claude-work").mkdir()
    (home / ".claude-work" / ".credentials.json").write_text("{}")  # as the program does when a person signs in
    assert claude()["accounts"] == ["work"] and listed()["state"] == "ready"
    assert reply_of(dock.send("office", "c", "account")) == str(home / ".claude-work")
    assert reply_of(dock.send("usual", "c", "account")) == "the usual one"


def test_a_person_signs_in_from_the_page(server, tmp_path):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    fakes = fake_programs(tmp_path / "bin", "claude-agent-acp") | fake_programs(tmp_path / "bin", "claude", script="fake_login.py")
    dock = server(fakes | {"DOCK_EDIT": "1", "HOME": str(home), "USERPROFILE": str(home)})
    assert dock.http.post("/agents", json={"kind": "coding", "name": "Office", "program": "claude", "id": "office", "account": "work"}).status_code == 200
    needs = lambda: next(a for a in dock.http.get("/agents").json()["agents"] if a["id"] == "office")["account"]
    claude = lambda: next(p for p in dock.http.get("/programs").json()["programs"] if p["id"] == "claude")
    sign_in = lambda account, rest="", program="claude": dock.http.post(f"/programs/{program}/sign-in{rest}", json={"account": account})
    assert needs() == {"program": "claude", "account": "work", "signed_in": False}
    assert sign_in("../x").status_code == 422 and sign_in("", program="pi").status_code == 422

    answer = sign_in("work")
    assert answer.status_code == 200, answer.text
    # On Windows the program opens the browser itself.
    assert answer.json()["link"] == (None if os.name == "nt" else "https://example.test/sign-in?a=1&b=it's")
    assert claude()["signing_in"] == "work" and claude()["accounts"] == []
    (home / ".claude-work" / "finished").touch()
    wait_until(lambda: claude()["signing_in"] is None)
    assert claude()["accounts"] == ["work"] and needs()["signed_in"] and claude()["finished"] and claude()["signed_in"] is False

    assert sign_in("").status_code == 200 and claude()["signing_in"] == ""
    pid = int((home / ".claude" / "pid").read_text())
    assert sign_in("", "/cancel").status_code == 200
    assert claude()["signing_in"] is None and claude()["signed_in"] is False and not claude()["finished"]
    wait_until(lambda: not running(pid))

    (home / ".claude" / "broken").touch()
    assert "did not start" in sign_in("").json()["error"]


def test_a_long_command_is_asked_about_once(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(dock.__file__).parent / "worker"))
    from _dock_acp import described

    command = "cat > try.py <<'EOF'\nimport os\nprint(1)\nEOF\npython try.py"
    ask = lambda title: described({"title": title, "rawInput": {"command": command}})
    assert ask(command) == ask("cat > try.py <<'EOF' import os pri…") == command
    assert ask("Try it") == f"Try it\n{command}"


def test_a_coding_agent_that_asks_only_before_commands(server, tmp_path):
    dock = server(fake_programs(tmp_path / "bin", "agy") | {"DOCK_EDIT": "1"})
    form = {"kind": "coding", "name": "Helper", "program": "antigravity"}
    for name, edits in (("careful", False), ("quick", True)):
        assert dock.http.post("/agents", json={**form, "id": name, "edits": edits}).status_code == 200
    assert '"mode": "default"' in reply_of(dock.send("careful", "c", "started"))
    assert '"mode": "accept-edits"' in reply_of(dock.send("quick", "c", "started"))
    program = next(one for one in dock.http.get("/programs").json()["programs"] if one["id"] == "antigravity")
    assert program["can_install"] is False and "antigravity.google/cli/install.sh" in program["install"]
    assert dock.http.post("/programs/antigravity/install", json={}).status_code == 422


def test_it_gives_files_of_its_folder(coding):
    start, directory, _ = coding
    dock = start()
    (directory / "work").mkdir(exist_ok=True)
    (directory / "work/report.xlsx").write_bytes(b"PK a table")
    (directory / "work/.env").write_text("KEY=1", encoding="utf-8")
    task = dock.send("repo", "c", 'give_file {"path": "report.xlsx", "name": "March.xlsx"}')
    file, text = task["artifacts"]
    assert text["parts"][0]["text"] == "The person has March.xlsx now"
    assert file["parts"][0]["filename"] == "March.xlsx" and dock.http.get(file["parts"][0]["url"]).content == b"PK a table"
    assert "can hold secrets" in reply_of(dock.send("repo", "c", 'give_file {"path": ".env"}'))
    assert "path must be" in reply_of(dock.send("repo", "c", 'give_file {}'))
