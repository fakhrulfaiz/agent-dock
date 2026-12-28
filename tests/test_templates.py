"""Templates: an agent made from one plans, does each step, changes the plan and stops at its limit."""

import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from dock import kinds, templates
from dock.files import FileProblem
from dock.process import uv_path
from helpers import EXAMPLES, link, reply_of


class Planner(BaseHTTPRequestHandler):
    """A model that answers by what it is asked to do. `plan` is its plan, `looks` what it says at each look at it."""

    plan = "1. add\n2. guess"
    looks: list[str] = []
    asked: list[dict] = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.asked.append(asked)
        system, last = asked["messages"][0]["content"], asked["messages"][-1]
        message = {"role": "assistant"}
        if "Write the plan" in system:
            message["content"] = f"Here is the plan:\n{self.plan}"
        elif "Look at what is done" in system:
            message["content"] = self.looks.pop(0) if self.looks else "KEEP"
        elif "Do the step you are given" not in system:
            message["content"] = system  # the answer: what it was told is what the test looks at
        elif asked.get("tools") and last["role"] != "tool" and last["content"].endswith("add"):
            message["tool_calls"] = [{"index": 0, "id": "1", "type": "function", "function": {"name": "calculator", "arguments": '{"expression": "6*7"}'}}]
        else:
            step = asked["messages"][1]["content"].rsplit("\n", 1)[1]
            message["content"] = f"result of {step}" + (f": {last['content']}" if last["role"] == "tool" else "")
        body = {"id": "1", "object": "chat.completion.chunk", "created": 1, "model": asked["model"], "choices": [{"index": 0, "delta": message, "finish_reason": "stop"}]}
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        self.wfile.write(f"data: {json.dumps(body)}\n\ndata: [DONE]\n\n".encode())


@pytest.fixture
def model():
    Planner.plan, Planner.looks, Planner.asked = "1. add\n2. guess", [], []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Planner)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield {"DEEPSEEK_API_BASE": f"http://127.0.0.1:{server.server_port}"}
    server.shutdown()


def installed(folder):
    """The packages of the chat example are the template's too, so nothing is fetched twice."""
    subprocess.run([uv_path(), "sync", "--quiet", "--project", EXAMPLES / "chat"], check=True)
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copy(EXAMPLES / "chat" / name, folder)
    link(folder / ".venv", EXAMPLES / "chat/.venv")


def steps_of(service, agent):
    run = service.http.get(f"/agents/{agent}/runs").json()["runs"][0]
    return [s["name"] for s in service.http.get(f"/agents/{agent}/runs/{run['id']}").json()["steps"]]


def test_an_agent_from_the_page_plans_does_each_step_changes_the_plan_and_stops_at_the_limit(server, tmp_path, model):
    service = server({"DOCK_EDIT": "1", "MY_KEY": "k", **model})
    offered = {s["id"]: s for s in service.http.get("/agents").json()["starters"]}["plan-execute-langgraph"]
    assert offered["architecture"] == "Plan-and-execute" and offered["group"] == "LangGraph"
    form = {"kind": offered["id"], "id": "planner", "name": "Planner", "model": "m", "key": "MY_KEY", "tools": ["calculator"],
            "prompt": 'Be "exact".\nAlways.', "fields": {"MOST_STEPS": 3}}
    assert service.http.post("/agents", json={**form, "fields": {"MOST_STEPS": 99}}).status_code == 400
    assert service.http.post("/agents", json=form).json() == {"id": "planner"}
    installed(tmp_path / "agents/planner")
    about = tmp_path / "agents/planner/agent.yaml"
    about.write_text(about.read_text().replace("env: [MY_KEY]", "env: [MY_KEY, DEEPSEEK_API_BASE]"))

    inside = service.http.get("/agents/planner/inside").json()
    assert inside["ok"], inside
    assert [n["id"] for n in inside["graph"]["nodes"]][1:-1] == ["plan", "execute", "tools", "replan", "answer"]

    # The picture on its card is the graph of the code, and the calls without tools know what the steps can do.
    named = lambda end: {"__start__": "start", "__end__": "end"}.get(end, end)  # noqa: E731
    assert {(named(e["from"]), named(e["to"])) for e in inside["graph"]["edges"]} == {tuple(pair) for pair in offered["picture"]}

    # The second look takes "guess" away and puts another step there; then it says that this is enough.
    Planner.looks = ["1. check", "DONE"]
    answer = reply_of(service.send("planner", "c", "What is it?"))
    assert "result of add: 42" in answer and "result of check" in answer and "guess" not in answer and 'Be "exact".\nAlways.' in answer
    assert steps_of(service, "planner") == ["plan", "execute", "tools", "execute", "replan", "execute", "replan", "answer"]
    assert "- calculator:" in Planner.asked[0]["messages"][0]["content"]

    # Five steps are planned and three may be done: the answer is told what was left.
    Planner.plan = "1. one\n2. two\n3. three\n4. four\n5. five"
    answer = reply_of(service.send("planner", "c", "And all of it?"))
    assert "result of three" in answer and "result of four" not in answer and "no more steps:\n- four\n- five" in answer
    assert steps_of(service, "planner").count("execute") == 3


def test_dock_new_makes_it_without_a_form(tmp_path):
    env = {**os.environ, "DOCK_AGENTS_DIR": str(tmp_path / "agents"), "DOCK_STATE_DIR": str(tmp_path / "state"), "DEEPSEEK_API_KEY": "none"}
    dock = lambda *args: subprocess.run([sys.executable, "-m", "dock", *args], env=env, capture_output=True, text=True)  # noqa: E731
    made = dock("new", "plan-execute-langgraph", "mine", "--name", "Mine")
    assert made.returncode == 0, made.stderr
    folder = tmp_path / "agents/mine"
    assert sorted(p.name for p in folder.iterdir()) == ["agent.yaml", "graph.py", "pyproject.toml", "tests.yaml", "tools.py"]
    installed(folder)
    checked = dock("check", "mine")
    assert checked.returncode == 0, checked.stdout + checked.stderr


def test_every_template_takes_the_same_prompt_model_and_tools():
    for one in templates.every():
        starter = next(s for s, _ in kinds.STARTERS if s.id == one.id)
        files = starter.make("x", {"name": "X", "provider": "compatible", "model": "m", "address": "http://127.0.0.1:1/v1", "tools": ["calculator"], "prompt": "Only this."})
        for name, text in files.items():
            if name.endswith(".py"):
                compile(text, name, "exec")
        assert 'PROMPT = "Only this."' in "".join(files.values()) and "def calculator" in files["tools.py"]
        assert "DEEPSEEK" not in "".join(files.values()) and "langchain-deepseek" not in files["pyproject.toml"]
        with pytest.raises(FileProblem):
            starter.make("x", {"name": "X", "fields": {"NOT_A_FIELD": 1}})
