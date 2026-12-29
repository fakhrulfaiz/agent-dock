"""Ways in for apps: tokens that open only talking, the plain JSON call, and AG-UI."""

import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from helpers import state_of, wait_until
from samples import write_python

CODE = """
import time

def run(message, context):
    context.step("Look")
    if message == "slow":
        time.sleep(2)
        return "slow one done"
    if message == "hang":
        time.sleep(60)
    if message == "boom":
        raise ValueError("it broke")
    if message == "order":
        return "ordered " + context.use("shop_order", what="tea")
    context.step("Write")
    yield "you "
    yield "said " + message + f" after {len(context.history)}"
"""
CODE = CODE.replace('return "slow one done"', 'yield "slow one done"\n        return').replace('return "ordered " + context.use("shop_order", what="tea")', 'yield "ordered " + context.use("shop_order", what="tea")\n        return')


@pytest.fixture
def make(server, tmp_path):
    from test_tools import MCP

    for name in ("sample", "other"):
        folder = write_python(tmp_path / "agents") if name == "sample" else tmp_path / "agents/other"
        folder.mkdir(exist_ok=True)
        (folder / "agent.yaml").write_text("framework: python\nentry: agent:run\n" + MCP, encoding="utf-8")
        (folder / "agent.py").write_text(CODE, encoding="utf-8")
    return lambda **env: server({"DOCK_EDIT": "1", "SHOP_KEY": "k", **env})


def events(dock, messages=(), thread="t", run="r", agent="sample", headers=None, stop_after=None, **more) -> list[dict]:
    body = {"threadId": thread, "runId": run, "messages": list(messages), "tools": [], "context": [], "state": {}, "forwardedProps": {}, **more}
    found = []
    with dock.http.stream("POST", f"/agents/{agent}/ag-ui", json=body, headers=headers or {}) as answer:
        assert answer.status_code == 200, answer.read()
        for line in answer.iter_lines():
            if line.startswith("data: "):
                found.append(json.loads(line[6:]))
                if stop_after == found[-1]["type"]:
                    break
    return found


def user(text: str, identity: str = "m1") -> dict:
    return {"id": identity, "role": "user", "content": text}


def reply(found: list[dict]) -> str:
    return "".join(e["delta"] for e in found if e["type"] == "TEXT_MESSAGE_CONTENT")


def test_an_app_token_opens_only_talking_to_its_agents(make):
    dock = make()
    made = dock.http.post("/apps", json={"name": "Shop page", "agents": ["sample"]}).json()
    token = {"Authorization": f"Bearer {made['token']}"}
    assert made["token"] not in dock.http.get("/apps").text and dock.http.get("/apps").json()["apps"][0]["name"] == "Shop page"
    ask = lambda method, path, **more: dock.http.request(method, path, headers=token, **more).status_code

    assert ask("POST", "/agents/sample/invoke", json={"input": "hi", "conversation": "mine"}) == 200
    assert ask("GET", "/agents/sample/conversations/mine/result") == 200 and ask("GET", "/agents/sample/.well-known/agent-card.json") == 200
    for method, path in (("GET", "/agents"), ("GET", "/runs"), ("GET", "/agents/sample/files"), ("GET", "/agents/sample/runs"), ("PUT", "/agents/sample/files/agent.py"), ("GET", "/apps"),
                         ("POST", "/apps"), ("POST", "/mcp"), ("POST", "/agents/other/invoke"), ("POST", "/agents/sample/ask/a2a"), ("POST", "/agents/sample/trial")):
        assert ask(method, path, **({} if method == "GET" else {"json": {}})) == 403, path

    # The conversations of others are not there for it, in any way in.
    dock.send("sample", "yours", "secret")
    assert ask("GET", "/agents/sample/conversations/yours/result") == 404
    assert ask("POST", "/agents/sample/invoke", json={"input": "hi", "conversation": "yours"}) == 403
    assert ask("POST", "/agents/sample/ag-ui", json={"threadId": "yours", "runId": "r", "messages": [user("hi")]}) == 403
    a2a = lambda method, params: dock.http.post("/agents/sample/a2a", json=dock.body(method, params), headers=token)
    assert a2a("SendMessage", dock.params("yours", "hi")).status_code == 403 and a2a("ListTasks", {}).status_code == 403
    assert a2a("SendMessage", dock.params("mine-too", "hi", again={"run": "a", "step": "b"})).status_code == 403
    assert a2a("SendMessage", dock.params("mine-too", "hi", only={"node": "a"})).status_code == 403
    both = dock.params("mine", "hi")  # A2A takes either spelling, so two at once must not get past the check
    for other in ({"context_id": "yours"}, {"task_id": dock.send("sample", "yours", "older")["id"]}):
        before = len(dock.http.get("/agents/sample/conversations/yours").json()["runs"])
        assert a2a("SendMessage", {**both, "message": {**both["message"], **other}}).status_code in (400, 403, 404), other
        assert len(dock.http.get("/agents/sample/conversations/yours").json()["runs"]) == before
    own = a2a("SendMessage", dock.params("mine", "again")).json()["result"]["task"]
    theirs = dock.send("sample", "yours", "more")
    assert state_of(own) == "COMPLETED" and state_of(a2a("GetTask", {"id": own["id"]}).json()["result"]) == "COMPLETED"
    assert a2a("GetTask", {"id": theirs["id"]}).status_code == 404 and a2a("CancelTask", {"id": theirs["id"]}).status_code == 404

    assert dock.http.request("DELETE", f"/apps/{made['id']}", json={}).status_code == 200
    assert ask("POST", "/agents/sample/invoke", json={"input": "hi"}) == 401


def test_tokens_are_made_in_a_terminal_too(make):
    dock = make()
    command = lambda *words: subprocess.run([sys.executable, "-m", "dock", "app", *words], env=dock.environment, capture_output=True, text=True, timeout=60)
    made = command("add", "Night job", "sample")
    token = made.stdout.split()[-1]
    assert dock.http.post("/agents/sample/invoke", json={"input": "hi"}, headers={"Authorization": f"Bearer {token}"}).status_code == 200
    identity = command("list").stdout.split()[0]
    assert command("remove", identity).returncode == 0
    assert dock.http.post("/agents/sample/invoke", json={"input": "hi"}, headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert command("add", "x", "nobody").returncode == 1


def test_plain_json(make):
    dock = make()
    invoke = lambda **body: dock.http.post("/agents/sample/invoke", json=body)
    first = invoke(input="hi", conversation="c", id="m1").json()
    assert first == {"conversation": "c", "id": "m1", "state": "completed", "output": "you said hi after 0"}
    assert invoke(input="hi", conversation="c", id="m1").json() == first  # it did not run again
    assert invoke(input="more", conversation="c").json()["output"] == "you said more after 2"

    broken = invoke(input="boom")
    assert broken.status_code == 502 and broken.json()["problem"] == "it broke"
    for body, words in (({}, "input must be a text or an object"), ({"input": {"a": 1}}, "takes a text"), ({"input": "x", "inptu": 1}, "There is no field inptu"), ({"input": "x", "wait": "1"}, "wait must be")):
        answer = invoke(**body)
        assert answer.status_code == 422 and words in answer.json()["error"]

    asked = invoke(input="order", conversation="o").json()
    assert asked["state"] == "input_required" and "wants to use" in asked["question"] and asked["choices"][0] == "Allow once"
    assert invoke(input="no", conversation="o").json()["state"] == "completed"


def test_a_long_one_is_fetched_later_or_stopped(make):
    dock = make()
    result = lambda talk: dock.http.get(f"/agents/sample/conversations/{talk}/result").json()
    began = dock.http.post("/agents/sample/invoke", json={"input": "slow", "conversation": "c", "id": "m", "wait": 0})
    assert began.status_code == 202 and began.json()["state"] == "running" and result("c")["state"] == "running"
    joined = dock.http.post("/agents/sample/invoke", json={"input": "slow", "conversation": "c", "id": "m"}).json()
    assert joined["output"] == "slow one done" == result("c")["output"] and result("c")["steps"] == [{"name": "Look", "state": "done"}]

    dock.http.post("/agents/sample/invoke", json={"input": "hang", "conversation": "h", "wait": 0})
    wait_until(lambda: result("h").get("steps"))
    assert dock.http.post("/agents/sample/stop", json={"conversation": "h"}).json() == {"state": "cancelled"}
    wait_until(lambda: result("h")["state"] == "cancelled")
    assert dock.http.post("/agents/sample/stop", json={"conversation": "h"}).status_code == 409

    for talk in "123456":  # more than can run at once: each is really stopped, although it has only just begun
        assert dock.http.post("/agents/sample/invoke", json={"input": "hang", "conversation": talk, "wait": 0}).status_code == 202
        assert dock.http.post("/agents/sample/stop", json={"conversation": talk}).json() == {"state": "cancelled"}
        assert result(talk).get("state") != "running"


def test_an_app_is_told_only_at_a_named_host_and_nothing_of_the_reply(make):
    told = []

    class Hook(BaseHTTPRequestHandler):
        def do_POST(self):
            told.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_):
            pass

    hook = HTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=hook.serve_forever, daemon=True).start()
    with hook:
        dock = make(DOCK_TELL_HOSTS="127.0.0.1")
        address = f"http://127.0.0.1:{hook.server_port}/done"
        assert dock.http.post("/agents/sample/invoke", json={"input": "hi", "conversation": "c", "id": "m", "tell": address}).status_code == 200
        wait_until(lambda: told)
        assert told == [{"agent": "sample", "conversation": "c", "id": "m", "state": "completed"}]
        refused = dock.http.post("/agents/sample/invoke", json={"input": "hi", "tell": "http://169.254.169.254/x"})
        assert refused.status_code == 403 and "DOCK_TELL_HOSTS" in refused.json()["error"]
        hook.shutdown()


def test_an_app_is_told_also_when_agent_dock_was_stopped_meanwhile(make):
    told, deaf = [], True

    class Hook(BaseHTTPRequestHandler):
        def do_POST(self):
            note = json.loads(self.rfile.read(int(self.headers["content-length"])))
            if not deaf:
                told.append(note)
            self.send_response(503 if deaf else 204)
            self.end_headers()

        def log_message(self, *_):
            pass

    hook = HTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=hook.serve_forever, daemon=True).start()
    with hook:
        dock = make(DOCK_TELL_HOSTS="127.0.0.1")
        ask = lambda text, **more: dock.http.post("/agents/sample/invoke", json={"input": text, "conversation": text, "id": "m", "tell": f"http://127.0.0.1:{hook.server_port}/", **more})  # noqa: E731
        assert ask("hi").status_code == 200  # the app does not listen
        assert ask("hang", wait=0).status_code == 202  # and this one never ends
        wait_until(lambda: dock.http.get("/agents/sample/conversations/hang/result").json().get("steps"))
        dock.stop()
        deaf = False
        dock = make(DOCK_TELL_HOSTS="127.0.0.1")
        wait_until(lambda: len(told) == 2)
        assert {(one["conversation"], one["state"]) for one in told} == {("hi", "completed"), ("hang", "failed")}
        dock.stop()
        dock = make(DOCK_TELL_HOSTS="127.0.0.1")
        assert ask("ho").status_code == 200
        wait_until(lambda: len(told) == 3)  # the others were not told again
        hook.shutdown()


def test_ag_ui_text_steps_and_an_error(make):
    dock = make()
    found = events(dock, [user("hi")])
    assert [e["type"] for e in found] == ["RUN_STARTED", "STEP_STARTED", "STEP_FINISHED", "STEP_STARTED", "TEXT_MESSAGE_START", "TEXT_MESSAGE_CONTENT", "TEXT_MESSAGE_CONTENT",
                                          "STEP_FINISHED", "TEXT_MESSAGE_END", "RUN_FINISHED"]
    assert reply(found) == "you said hi after 0" and found[-1]["outcome"] == {"type": "success"} and (found[-1]["threadId"], found[-1]["runId"]) == ("t", "r")
    assert reply(events(dock, [user("hi")], run="r2")) == "you said hi after 0"  # repeated, not run again
    assert reply(events(dock, [user("hi"), {"id": "a", "role": "assistant", "content": "x"}, user("more", "m2")])) == "you said more after 2"  # only the new one
    failed = events(dock, [user("boom")], thread="b")
    assert failed[-1]["type"] == "RUN_ERROR" and failed[-1]["message"] == "it broke" and "where" not in json.dumps(failed)
    assert dock.http.post("/agents/sample/ag-ui", json={"threadId": "t", "runId": "r", "messages": []}).status_code == 400


def test_ag_ui_question_and_its_answer(make, tmp_path):
    dock = make()
    asked = events(dock, [user("order")])
    [question] = asked[-1]["outcome"]["interrupts"]
    assert question["reason"] == "input_required" and question["responseSchema"]["enum"][0] == "Allow once" and "wants to use" in question["message"]
    assert events(dock, [user("order"), user("hm", "m2")])[-1] | {"timestamp": 0} == {"type": "RUN_ERROR", "timestamp": 0, "message": "Answer the open question first, with resume"}
    assert not (tmp_path / "agents/sample/used").exists()
    assert dock.http.get("/agents/sample/conversations/t/result").json()["question_id"] == question["id"]
    resume = [{"interruptId": question["id"], "status": "resolved", "payload": "Allow once"}]
    done = events(dock, [user("order")], run="r2", resume=resume)
    assert reply(done).startswith("ordered ") and done[-1]["outcome"] == {"type": "success"}
    used = (tmp_path / "agents/sample/used").read_text()
    assert reply(events(dock, [user("order")], run="r3", resume=resume)) == reply(done) and (tmp_path / "agents/sample/used").read_text() == used  # the same answer again changes nothing
    assert events(dock, resume=[{"interruptId": "other", "status": "resolved", "payload": "yes"}])[-1]["type"] == "RUN_ERROR"

    [again] = events(dock, [user("order")], thread="u")[-1]["outcome"]["interrupts"]
    assert events(dock, thread="u", resume=[{"interruptId": again["id"], "status": "cancelled"}])[-1]["outcome"] == {"type": "cancelled"}
    assert reply(events(dock, [user("order"), user("hi", "m9")], thread="u")).startswith("you said hi")


def test_ag_ui_goes_on_when_the_page_is_closed(make):
    dock = make()
    events(dock, [user("slow")], stop_after="STEP_STARTED")
    whole = events(dock, [user("slow")], run="r2")  # sent again: what was missed, then the rest
    assert [e["type"] for e in whole][:2] == ["RUN_STARTED", "STEP_STARTED"] and reply(whole) == "slow one done"
    assert len(dock.http.get("/agents/sample/runs").json()["runs"]) == 1

    events(dock, [user("hang")], thread="h", stop_after="STEP_STARTED")
    late = []
    reader = threading.Thread(target=lambda: late.extend(events(dock, [user("hang")], thread="h", run="r2")))
    reader.start()
    wait_until(lambda: dock.http.get("/agents/sample/conversations/h/result").json()["state"] == "running")
    assert dock.http.post("/agents/sample/stop", json={"conversation": "h"}).status_code == 200
    reader.join(20)
    assert late[-1]["outcome"] == {"type": "cancelled"}
