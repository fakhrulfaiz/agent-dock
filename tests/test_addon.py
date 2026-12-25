"""agent-dock as an add-on of Agentry: every agent is a step for workflows."""

import threading

import pytest

from helpers import wait_until, write_agent
from samples import write_python

CODE = """
import time
from pathlib import Path

def run(message, context):
    if isinstance(context.data, dict):
        yield f"{context.data['item']} x {context.data['count'] + 1}"
        return
    if message == "long":
        time.sleep(60)
    if message == "slow":
        time.sleep(1.5)
    if message == "boom" and not Path("again").exists():
        Path("again").write_text("")
        raise ValueError("it broke")
    yield f"did {message} after {len(context.history)}"
"""


ASKS = """
from typing import TypedDict
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

class State(TypedDict):
    text: str

def ask(state):
    return {"text": "you said " + interrupt("Which one?")}

builder = StateGraph(State)
builder.add_node("ask", ask)
builder.add_edge(START, "ask")
builder.add_edge("ask", END)
"""


@pytest.fixture
def dock(server, tmp_path):
    for name, more in (("sample", ""), ("order", "takes:\n  item: text\n  count: whole number\n  gift: optional yes or no\n")):
        folder = write_python(tmp_path / "agents") if name == "sample" else tmp_path / "agents/order"
        folder.mkdir(exist_ok=True)
        (folder / "agent.yaml").write_text("framework: python\nentry: agent:run\n" + more, encoding="utf-8")
        (folder / "agent.py").write_text(CODE, encoding="utf-8")
    write_agent(tmp_path / "agents", "asks", ASKS)
    return server({"DOCK_EDIT": "1"})


def test_every_agent_is_a_step(dock):
    def run(step: str, request: str, headers=None, **fields) -> dict:
        found = dock.http.post(f"/api/addon/nodes/{step}", json={"fields": fields, "request_id": request}, headers=headers).json()
        while found.get("status") == "working":
            found = dock.http.get(f"/api/addon/jobs/{found['job']}", params={"wait": 5}, headers=headers).json()
        return found

    about = dock.http.get("/api/addon").json()
    steps = {node["name"]: node for node in about["nodes"]}
    assert about["contract"] == 1 and [server["path"] for server in about["servers"]] == ["/mcp"] and set(steps) == {"run-sample", "run-order", "run-asks", "answer"}
    assert [(f["name"], f["type"], f.get("required", False)) for f in steps["run-order"]["fields"]][:3] == [("item", "long_text", True), ("count", "number", True), ("gift", "yes_no", False)]

    first = run("run-sample", "ws_1", message="tea")
    assert first["way"] == "answered" and first["output"]["reply"] == "did tea after 0"
    assert run("run-sample", "ws_1", message="tea") == first  # it is asked for again, not done again
    assert run("run-order", "ws_2", item="cup", count="2")["output"]["reply"] == "cup x 3"
    assert "count" in run("run-order", "ws_3", item="cup", count="many")["error"]

    # One that failed may be tried again, under the same request.
    assert run("run-sample", "ws_4", message="boom")["status"] == "failed"
    assert run("run-sample", "ws_4", message="boom")["output"]["reply"].startswith("did boom")

    asks = run("run-asks", "ws_5", message="shoes")
    assert asks["way"] == "asks" and asks["output"]["question"] == "Which one?"
    assert run("answer", "ws_6", conversation=asks["output"]["conversation"], message="blue")["output"]["reply"] == "you said blue"


def test_the_token_of_an_app_has_only_its_agents_as_steps(dock):
    token = {"Authorization": f"Bearer {dock.http.post('/apps', json={'name': 'Agentry', 'agents': ['sample']}).json()['token']}"}
    about = dock.http.get("/api/addon", headers=token).json()
    assert about["servers"] == [] and [node["name"] for node in about["nodes"]] == ["run-sample", "answer"]
    ask = lambda step, **fields: dock.http.post(f"/api/addon/nodes/{step}", json={"fields": fields, "request_id": "ws_1"}, headers=token)  # noqa: E731
    assert ask("run-order", item="cup", count=1).status_code == 404
    dock.http.post("/api/addon/nodes/run-sample", json={"fields": {"message": "secret"}, "request_id": "mine"})
    assert ask("answer", conversation="sample/step-mine", message="hi").status_code == 404
    assert dock.http.get("/api/addon/jobs/sample/step-mine/mine", headers=token).status_code == 404
    assert ask("run-sample", message="tea").json()["output"]["reply"] == "did tea after 0"


def test_stopping_the_workflow_stops_the_agent(dock, tmp_path):
    token = {"Authorization": f"Bearer {dock.http.post('/apps', json={'name': 'Other', 'agents': ['order']}).json()['token']}"}
    begun = []

    def ask() -> None:
        begun.append(dock.http.post("/api/addon/nodes/run-sample", json={"fields": {"message": "long"}, "request_id": "ws_1"}).json())

    waiting = threading.Thread(target=ask)
    waiting.start()
    wait_until(lambda: any(run["status"] == "running" for run in dock.http.get("/agents/sample/runs").json()["runs"]))
    assert dock.http.delete("/api/addon/requests/ws_1", headers=token).status_code == 404  # another app cannot
    assert dock.http.delete("/api/addon/requests/ws_1").json() == {"status": "stopped"}
    waiting.join(20)
    assert begun[0]["status"] == "failed"
    assert dock.http.get("/agents/sample/runs").json()["runs"][0]["status"] == "cancelled"
    assert dock.http.delete("/api/addon/requests/ws_1").status_code == 404  # nothing is left to stop
