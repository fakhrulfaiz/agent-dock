"""Templates: each architecture does what makes it that one, and its limits stop it."""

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


class Model(BaseHTTPRequestHandler):
    """A model that says what the test's `say` gives for a request: text, the name of a tool to call, or nothing for a refusal."""

    say = None
    asked: list[dict] = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.asked.append(asked)
        said = type(self).say(asked)
        if said is None:
            self.send_response(400)
            self.send_header("content-length", "0")
            return self.end_headers()
        message = {"role": "assistant", "content": said}
        if isinstance(said, tuple):
            name = said[0]
            arguments = '{"expression": "6*7"}' if name == "calculator" else "{}"
            message = {"role": "assistant", "tool_calls": [{"index": 0, "id": f"c{len(self.asked)}", "type": "function", "function": {"name": name, "arguments": arguments}}]}
        body = {"id": "1", "object": "chat.completion.chunk", "created": 1, "model": asked["model"], "choices": [{"index": 0, "delta": message, "finish_reason": "stop"}]}
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        self.wfile.write(f"data: {json.dumps(body)}\n\ndata: [DONE]\n\n".encode())


def system(asked):
    return asked["messages"][0]["content"]


def last(asked):
    return asked["messages"][-1]["content"]


def offered(asked):
    return [one["function"]["name"] for one in asked.get("tools") or []]


@pytest.fixture
def agent(server, tmp_path):
    """Makes an agent from a template on the page's route, with a model that says what `say` gives."""
    web = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    Model.asked = []

    def make(kind, say, **form):
        Model.say = staticmethod(say)
        service = server({"DOCK_EDIT": "1", "MY_KEY": "k", "DEEPSEEK_API_BASE": f"http://127.0.0.1:{web.server_port}"})
        sent = {"kind": kind, "id": "one", "name": "One", "model": "m", "key": "MY_KEY", "tools": ["calculator"], **form}
        assert service.http.post("/agents", json=sent).json() == {"id": "one"}
        folder = tmp_path / "agents/one"
        installed(folder)
        about = folder / "agent.yaml"
        about.write_text(about.read_text(encoding="utf-8").replace("env: [MY_KEY]", "env: [MY_KEY, DEEPSEEK_API_BASE]"), encoding="utf-8")
        # The picture on its card is the graph of the code. A node drawn several times has a number after a dot.
        inside = service.http.get("/agents/one/inside").json()
        assert inside["ok"], inside
        picture = {s["id"]: s for s in service.http.get("/agents").json()["starters"]}[kind]["picture"]
        named = lambda end: {"__start__": "start", "__end__": "end"}.get(end, end.split(".")[0])  # noqa: E731
        real, drawn = {(named(e["from"]), named(e["to"])) for e in inside["graph"]["edges"]}, {(named(a), named(b)) for a, b in picture}
        assert {end for line in real for end in line} == {end for line in drawn for end in line}
        # Of Hand-off the card leaves out lines, as all of them together cannot be told apart at its size.
        assert drawn <= real if kind == "handoff-langgraph" else drawn == real
        return service

    yield make
    web.shutdown()


def installed(folder):
    """The packages of the chat example are the templates' too, so nothing is fetched twice."""
    subprocess.run([uv_path(), "sync", "--quiet", "--project", EXAMPLES / "chat"], check=True)
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copy(EXAMPLES / "chat" / name, folder)
    link(folder / ".venv", EXAMPLES / "chat/.venv")


def steps_of(service):
    """The nodes that ran, without what was chosen between them."""
    run = service.http.get("/agents/one/runs").json()["runs"][0]
    return [s["name"] for s in service.http.get(f"/agents/one/runs/{run['id']}").json()["steps"] if not s["path"].endswith(" →")]


def test_reflection_writes_again_with_the_faults_until_the_most_drafts(agent):
    reviews = []

    def say(asked):
        if "You review an answer" in system(asked):
            return reviews.pop(0) if reviews else "Too long.\nNo sum."
        if offered(asked):
            return ("calculator",)  # as long as it may
        return f"draft {sum('This is not right yet' in str(m.get('content')) for m in asked['messages'])}"

    service = agent("reflection-langgraph", say, fields={"MOST_DRAFTS": 2, "MOST_TOOL_ROUNDS": 1, "CRITERIA": "Short."})
    assert reply_of(service.send("one", "c", "What is it?")) == "draft 1"
    assert steps_of(service) == ["write", "tools", "write", "review", "write", "tools", "write", "review"]
    [again] = [a for a in Model.asked if "This is not right yet" in str(a["messages"]) and a["messages"][-1]["role"] == "user"][:1]
    assert "No sum." in last(again) and again["messages"][-2]["content"] == "draft 0" and "Short." in system(again)
    reviews.append("PASS")
    assert reply_of(service.send("one", "c", "And now?")) == "draft 0"
    assert steps_of(service) == ["write", "tools", "write", "review"]
    # Only the answers are in the conversation.
    assert "No sum." not in str(Model.asked[-1]["messages"]) and "draft 1" in str(Model.asked[-1]["messages"])


def test_router_sends_each_message_to_one_specialist(agent):
    ways = ["facts", "Writing.", "no idea"]

    def say(asked):
        if "Which specialist" in system(asked):
            return ways.pop(0)
        if offered(asked):
            return ("calculator",)
        return system(asked)

    service = agent("router-langgraph", say, fields={"MOST_TOOL_ROUNDS": 1})
    assert "work out sums" in reply_of(service.send("one", "c", "6 times 7?"))
    assert steps_of(service) == ["route", "facts", "tools", "facts"]
    assert "write and improve" in reply_of(service.send("one", "c", "A note, please"))
    assert steps_of(service) == ["route", "writing"]
    assert "warm and short" in reply_of(service.send("one", "c", "Hmm"))
    assert steps_of(service) == ["route", "talk"]


def test_parallel_workers_each_do_a_part_and_one_that_fails_does_not_lose_the_others(agent):
    def say(asked):
        if "Split the work" in system(asked):
            return "1. good\n2. bad\n3. extra"
        if "Do the part" in system(asked):
            if last(asked).endswith("bad") and not offered(asked):
                return None  # its model refuses
            if asked["messages"][-1]["role"] == "tool":
                return f"found {last(asked)}"
            return ("calculator",) if last(asked).endswith("good") else None
        return system(asked)

    service = agent("parallel-langgraph", say, fields={"MOST_PARTS": 2, "MOST_TOOL_ROUNDS": 1})
    answer = reply_of(service.send("one", "c", "Both, please"))
    assert "good\n   found 42" in answer and "This part could not be done" in answer and "no more parts:\n- extra" in answer
    assert sorted(steps_of(service)) == ["join", "split", "worker", "worker"]
    # A new message does not carry the results of the one before.
    assert reply_of(service.send("one", "c", "Again")).count("found 42") == 1


def test_supervisor_gives_tasks_to_workers_who_see_only_those_and_stops_at_the_most_tasks(agent):
    def say(asked):
        if "You lead three workers" in system(asked):
            return "research: count the boxes" if "count the boxes" not in system(asked) else "write: a note about it"
        if offered(asked):
            return ("calculator",)
        return "done it"

    service = agent("supervisor-langgraph", say, fields={"MOST_ROUNDS": 2, "MOST_TOOL_ROUNDS": 1})
    answer = reply_of(service.send("one", "c", "SECRET question"))
    assert answer.startswith("I could not finish.") and "research, asked to count the boxes" in answer
    assert steps_of(service) == ["supervisor", "research", "tools", "research", "supervisor", "write", "supervisor"]
    workers = [a for a in Model.asked if "You lead three workers" not in system(a)]
    assert len(workers) == 3 and all("SECRET" not in str(a["messages"]) for a in workers)


def test_hand_off_gives_the_conversation_away_keeps_it_there_and_stops_at_the_most_hand_overs(agent):
    def say(asked):
        other = {"FACTS": "writer", "WRITER": "facts", "FRONT": "writer"}["FACTS" if "You handle questions of fact" in system(asked) else "WRITER" if "You write and improve" in system(asked) else "FRONT"]
        if "For ever" in str(asked["messages"]) and "Hello" != last(asked):
            return (f"hand_to_{other}",) if f"hand_to_{other}" in offered(asked) else f"{other} must answer itself"
        if f"hand_to_writer" in offered(asked) and "You are the first" in system(asked):
            return ("hand_to_writer",)
        return system(asked).split("\n\n")[1]

    service = agent("handoff-langgraph", say, fields={"MOST_HANDOFFS": 2})
    assert reply_of(service.send("one", "c", "A note, please")) == "You write and improve texts."
    assert steps_of(service) == ["front", "writer"]
    assert reply_of(service.send("one", "c", "Shorter")) == "You write and improve texts."
    assert steps_of(service) == ["writer"]
    assert "must answer itself" in reply_of(service.send("one", "c", "For ever"))
    assert steps_of(service) == ["writer", "facts", "writer"]
    # Each call of a tool has its result, or a provider would refuse the conversation.
    sent = Model.asked[-1]["messages"]
    assert [c["id"] for m in sent for c in m.get("tool_calls") or []] == [m["tool_call_id"] for m in sent if m["role"] == "tool"]


def test_plan_and_execute_plans_changes_the_plan_and_stops_at_its_limits(agent):
    plan, looks = ["1. add\n2. guess"], []

    def say(asked):
        if "Write the plan" in system(asked):
            return f"Here is the plan:\n{plan[0]}"
        if "Look at what is done" in system(asked):
            return looks.pop(0) if looks else "KEEP"
        if "Do the step you are given" not in system(asked):
            return system(asked)  # the answer: what it was told is what the test looks at
        if offered(asked) and asked["messages"][1]["content"].endswith("add"):
            return ("calculator",)  # as long as it may
        step = asked["messages"][1]["content"].rsplit("\n", 1)[1]
        return f"result of {step}" + (f": {last(asked)}" if asked["messages"][-1]["role"] == "tool" else "")

    service = agent("plan-execute-langgraph", say, prompt='Be "exact".\nAlways.', fields={"MOST_STEPS": 3, "MOST_REPLANS": 1, "MOST_TOOL_ROUNDS": 2})
    assert service.http.post("/agents", json={"kind": "plan-execute-langgraph", "id": "two", "name": "Two", "model": "m", "key": "MY_KEY", "fields": {"MOST_STEPS": 99}}).status_code == 400
    # The second look takes "guess" away and puts another step there; a second change is one too many.
    looks[:] = ["1. check", "1. more\n2. and more"]
    answer = reply_of(service.send("one", "c", "What is it?"))
    assert "result of add: 42" in answer and "result of check" in answer and "guess" not in answer and "more" not in answer.split("Done so far")[1]
    assert 'Be "exact".\nAlways.' in answer and "- calculator:" in Model.asked[0]["messages"][0]["content"]
    assert steps_of(service) == ["plan", "execute", "tools", "execute", "tools", "execute", "replan", "execute", "replan", "answer"]

    # Five steps are planned and three may be done: the answer is told what was left.
    plan[0] = "1. one\n2. two\n3. three\n4. four\n5. five"
    answer = reply_of(service.send("one", "c", "And all of it?"))
    assert "result of three" in answer and "result of four" not in answer and "no more steps:\n- four\n- five" in answer
    assert steps_of(service).count("execute") == 3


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
