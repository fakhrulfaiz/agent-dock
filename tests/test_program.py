"""Agents in other languages: the helper files we give, a build, and programs that say wrong things."""

import json
import shutil
import sys
from pathlib import Path

import pytest

from dock.agents import load_agent
from dock.kinds import files_for
from dock.messages import explained
from helpers import reply_of, said, state_of

JAVASCRIPT = """
import { readFileSync, writeFileSync } from "node:fs"
import { serve } from "./dock.mjs"

serve(async (message, run) => {
  console.log("for the log")
  if (message === "boom") throw new Error(`no ${process.env.SHOP_KEY}`)
  if (message === "show") {
    run.show("plan", ["one"])
    run.show("secret", "s3cret")
    run.used("find", { what: "tea" }, "found tea")
    run.used("private", {}, "hidden")
    return "shown"
  }
  if (message === "earlier") return JSON.stringify(run.history)
  run.step("Look")
  run.say("Hello ")
  if (message === "ask") {
    const answer = await run.ask("Send it?", ["Yes", "No"])
    run.step("Send")
    return `sent: ${answer}`
  }
  if (message === "tool") return await run.use("shop_order", { what: "tea", count: 2 })
  if (message === "file") {
    writeFileSync("made.txt", readFileSync(run.files[0].path))
    await run.file("made.txt", "yours.txt")
    await run.file("nothing.txt").catch((error) => run.say(error.message))
    return ""
  }
  if (message === "mate") return await run.askAgent("mate", "tea")
  run.usage(10, 5)
  run.spent(0.25, "USD")
  return `${run.model}`
})
"""
GO = """
package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
)

func main() {
	Serve(func(message string, run *Run) (string, error) {
		fmt.Println("for the log")
		if message == "boom" {
			return "", errors.New("no " + os.Getenv("SHOP_KEY"))
		}
		if message == "show" {
			run.Show("plan", []string{"one"})
			run.Show("secret", "s3cret")
			run.Used("find", map[string]any{"what": "tea"}, "found tea")
			run.Used("private", nil, "hidden")
			return "shown", nil
		}
		if message == "earlier" {
			text, err := json.Marshal(run.History)
			return string(text), err
		}
		run.Step("Look")
		run.Say("Hello ")
		if message == "ask" {
			answer := run.Ask("Send it?", "Yes", "No")
			run.Step("Send")
			return "sent: " + answer, nil
		}
		if message == "tool" {
			return run.Use("shop_order", map[string]any{"what": "tea", "count": 2})
		}
		if message == "file" {
			data, _ := os.ReadFile(run.Files[0].Path)
			os.WriteFile("made.txt", data, 0o600)
			if err := run.File("made.txt", "yours.txt"); err != nil {
				return "", err
			}
			return run.File("nothing.txt").Error(), nil
		}
		if message == "mate" {
			return run.AskAgent("mate", "tea")
		}
		run.Usage(10, 5, 0)
		run.Spent(0.25, "USD")
		return run.Model, nil
	})
}
"""
LANGUAGES = {"javascript": ("node", "agent.mjs", JAVASCRIPT), "go": ("go", "main.go", GO)}
SECRET = "sesame-street"


def write(agents: Path, language: str, code: str | None = None, extra: str = "") -> Path:
    needs, file, _ = LANGUAGES[language]
    if shutil.which(needs) is None:
        pytest.skip(f"{needs} is not installed")
    directory = agents / "sample"
    directory.mkdir(parents=True)
    for name, text in files_for(language, "sample", {"name": "Sample"}).items():
        (directory / name).write_text(text, encoding="utf-8")
    if code:
        (directory / file).write_text(code, encoding="utf-8")
    with (directory / "agent.yaml").open("a", encoding="utf-8") as about:
        about.write(extra)
    return directory


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_helper_file_can_do_everything(server, tmp_path, language):
    shop = json.dumps([sys.executable, str(Path(__file__).with_name("mcp_server.py")), "stdio"])
    write(tmp_path / "agents", language, LANGUAGES[language][2],
          f"model: small\nenv: [SHOP_KEY]\nmcp:\n  shop: {{command: {shop}, env: [SHOP_KEY], ask: [order]}}\nagents: [mate]\nshows: {{state: [plan], tools: [find]}}\n")
    mate = tmp_path / "agents/mate"
    mate.mkdir()
    (mate / "agent.yaml").write_text("framework: python\nentry: agent:run\n", encoding="utf-8")
    (mate / "agent.py").write_text("def run(message, context):\n    return f'the mate had {message}'\n", encoding="utf-8")
    dock = server({"SHOP_KEY": SECRET})

    events = list(dock.stream("sample", "c", "hi"))
    pieces = [p["text"] for e in events if "artifactUpdate" in e for p in e["artifactUpdate"]["artifact"]["parts"]]
    done = events[-1]["statusUpdate"]
    assert state_of(done) == "COMPLETED" and pieces[0] == "Hello " and pieces[-1] == "Hello small", done
    assert done["metadata"]["usage"]["input_tokens"] == 10 and done["metadata"]["spent"]["cost"] == {"amount": 0.25, "currency": "USD"}

    asked = list(dock.stream("sample", "c", "ask"))[-1]["statusUpdate"]
    assert state_of(asked) == "INPUT_REQUIRED" and said(asked) == "Send it?"
    assert [c["name"] for c in asked["metadata"]["ask"]["choices"]] == ["Yes", "No"]
    assert reply_of(dock.send("sample", "c", "Yes")) == "sent: Yes"

    assert reply_of(dock.send("sample", "c", "mate")) == "Hello the mate had tea"
    assert state_of(dock.send("sample", "c", "tool")) == "INPUT_REQUIRED"
    assert reply_of(dock.send("sample", "c", "yes")).startswith("ordered 2 tea")

    task = dock.send("sample", "f", "file", files={"a.txt": b"one"})
    parts = [artifact["parts"][0] for artifact in task["artifacts"]]
    assert "There is no file nothing.txt" in reply_of(task)
    [url] = [p["url"] for p in parts if p.get("filename") == "yours.txt"]
    assert dock.http.get(url).content == b"one"

    told = [e["statusUpdate"].get("metadata", {}) for e in dock.stream("sample", "s", "show") if "statusUpdate" in e]
    assert [m["state"] for m in told if "state" in m] == [{"plan": ["one"]}] and "s3cret" not in str(told) and "private" not in str(told)
    [tool] = [m["tool"] for m in told if "tool" in m]
    assert (tool["name"], tool["arguments"], tool["result"]) == ("find", {"what": "tea"}, "found tea")

    failed = dock.send("sample", "c", "boom")
    assert state_of(failed) == "FAILED" and said(failed) == "no ***"
    earlier = json.loads(reply_of(dock.send("sample", "c", "earlier")))
    assert [one["content"] for one in earlier[:6]] == ["hi", "Hello small", "ask", "Send it?", "Yes", "sent: Yes"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_starter_works_and_a_mistake_names_its_line(server, tmp_path, language):
    directory = write(tmp_path / "agents", language)
    dock = server()
    dock.http.timeout = 120  # the first build of Go on a computer is slow
    assert reply_of(dock.send("sample", "c", "hi")) == "You said: hi"
    file = LANGUAGES[language][1]
    code = (directory / file).read_text(encoding="utf-8")
    (directory / file).write_text(code.replace("You said: ", "I heard: "), encoding="utf-8")
    assert reply_of(dock.send("sample", "c", "hi")) == "I heard: hi"  # built and started again
    (directory / file).write_text(code.replace("return", "return )"), encoding="utf-8")
    inside = dock.http.get("/agents/sample/inside").json()
    line = next(i for i, text in enumerate(code.splitlines(), 1) if "return" in text)
    assert not inside["ok"] and inside["where"] == {"file": file, "line": line}, inside
    assert dock.http.get("/agents").json()["agents"][0]["state"] == "failed"


ECHO = """
import json, sys
for line in sys.stdin:
    asked = json.loads(line)
    if asked["op"] == "load":
        print(json.dumps({"type": "loaded", "ok": True, "protocol": 1}), flush=True)
    elif asked["op"] == "run":
        print(json.dumps({"type": "done", "run": asked["run"], "reply": "first"}), flush=True)
"""


def test_a_look_after_a_change_does_not_wait_for_an_idle_process(server, tmp_path):
    """On Windows a build waits for the processes of the agent, as it cannot replace a program that runs."""
    directory = tmp_path / "agents/sample"
    directory.mkdir(parents=True)
    (directory / "agent.yaml").write_text(f"name: Sample\nframework: program\ncommand: '\"{sys.executable}\" agent.py'\nbuild: '\"{sys.executable}\" -c pass'\n", encoding="utf-8")
    (directory / "agent.py").write_text(ECHO, encoding="utf-8")
    dock = server()
    dock.http.timeout = 90
    assert reply_of(dock.send("sample", "c", "hi")) == "first"
    (directory / "agent.py").write_text(ECHO.replace("first", "second"), encoding="utf-8")
    inside = dock.http.get("/agents/sample/inside").json()
    assert inside["ok"], inside
    assert reply_of(dock.send("sample", "c", "hi")) == "second"


WRONG = """
import json, sys
for line in sys.stdin:
    asked = json.loads(line)
    if asked["op"] == "load":
        print(json.dumps({"type": "loaded", "ok": True, "protocol": 1, "abilities": ["picture"]}), flush=True)
    elif asked["op"] == "describe":
        print(json.dumps({"type": "described", "view": {"graph": {"nodes": [{"id": "a", "kind": "start"}, {"id": "b"}], "edges": [{"from": "a", "to": "b"}]}}}), flush=True)
    elif asked["op"] == "run":
        print(json.dumps({"type": "done", "run": asked["run"], "reply": 5}), flush=True)
"""


def test_a_wrong_message_is_explained_and_a_program_can_send_a_picture(server, tmp_path):
    directory = tmp_path / "agents/sample"
    directory.mkdir(parents=True)
    (directory / "agent.yaml").write_text(f"name: Sample\nframework: program\ncommand: '\"{sys.executable}\" agent.py'\n", encoding="utf-8")
    (directory / "agent.py").write_text(WRONG, encoding="utf-8")
    dock = server()
    inside = dock.http.get("/agents/sample/inside").json()
    assert inside["ok"] and [n["id"] for n in inside["graph"]["nodes"]] == ["a", "b"], inside
    failed = dock.send("sample", "c", "hi")
    assert said(failed) == "Sample sent a message that is not right: done needs reply as text"


def test_what_is_wrong_is_said_before_it_starts(tmp_path):
    directory = tmp_path / "sample"
    directory.mkdir()
    for text, problem in (("", "command in agent.yaml is missing"), ("command: no-such-program x\n", "no-such-program is not installed"), ("command: ./here\n", "There is no program ./here"),
                          ("command: ./here\nbuild: no-such-builder\n", "no-such-builder is not installed"), ("command: ./here\nentry: a:b\n", "does not use entry")):
        (directory / "agent.yaml").write_text(f"framework: program\n{text}", encoding="utf-8")
        assert problem in (load_agent(tmp_path, "sample").problem or ""), text


def test_what_compilers_say(tmp_path):
    (tmp_path / "src").mkdir()
    for name in ("main.go", "src/main.rs", "agent.mjs", "src/agent.ts"):
        (tmp_path / name).write_text("", encoding="utf-8")
    for text, problem, where in (
        ("# agent\n./main.go:5:3: undefined: foo\n", "undefined: foo", ("main.go", 5)),
        ("error[E0425]: cannot find value `x` in this scope\n --> src/main.rs:4:5\n", "error[E0425]: cannot find value `x` in this scope", ("src/main.rs", 4)),
        (f"file://{tmp_path.as_posix()}/agent.mjs:7\n  foo(\n\nSyntaxError: Unexpected token\n    at node:internal/x:1:2\n", "SyntaxError: Unexpected token", ("agent.mjs", 7)),
        ("src/agent.ts(3,7): error TS2322: Type 'x'\n", "error TS2322: Type 'x'", ("src/agent.ts", 3)),
        ("nothing useful\n", None, None),
    ):
        assert explained(text, tmp_path) == (problem, where and {"file": where[0], "line": where[1]}), text
