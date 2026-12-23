"""Agents that use other agents: the answer, questions passed on, circles, Stop, and who asked."""

from pathlib import Path

import pytest

from dock.team import read
from helpers import reply_of, said, state_of, wait_until, write_agent
from samples import fake_programs
from test_tools import LANGGRAPH, write

# It uses the tool that the message names, see test_tools.py.
WRITER = """
import time

def run(message, context):
    with open("lines", "a") as f:
        f.write(message + "\\n")
    if message == "boom":
        raise ValueError("no ink")
    if message == "slow":
        time.sleep(60)
    context.step("Write")
    return f"a poem about {message}, in {context.conversation_id[:5]} after {len(context.history)}"
"""
ASKS = """
from typing import TypedDict
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

class State(TypedDict):
    text: str

def work(state):
    return {"text": f"{state['text']} for {interrupt('For whom?')}"}

builder = StateGraph(State)
builder.add_node("Work", work)
builder.add_edge(START, "Work")
builder.add_edge("Work", END)
"""
NODE = """
from typing import TypedDict
from langgraph.graph import END, START, StateGraph
from dock_tools import ask_agent

class State(TypedDict):
    text: str

async def ask(state):
    return {"text": "It wrote " + await ask_agent("writer", state["text"])}

builder = StateGraph(State)
builder.add_node("Ask", ask)
builder.add_edge(START, "Ask")
builder.add_edge("Ask", END)
"""


def function(agents: Path, name: str, code: str, extra: str = "") -> Path:
    folder = agents / name
    folder.mkdir(parents=True)
    (folder / "agent.yaml").write_text(f"name: {name.title()}\nframework: python\nentry: agent:run\n{extra}", encoding="utf-8")
    (folder / "agent.py").write_text(code, encoding="utf-8")
    return folder


@pytest.mark.parametrize("kind", ["langgraph", "crewai", "adk", "pydantic-ai", "python", "acp"])
def test_every_kind_can_ask_another_agent(server, tmp_path, request, kind):
    if fixture := {"crewai": "crew_environment", "adk": "adk_environment", "pydantic-ai": "pydantic_ai_environment"}.get(kind):
        request.getfixturevalue(fixture)
    agents = tmp_path / "agents"
    function(agents, "writer", WRITER, "description: Writes poems\n")
    code = LANGGRAPH.replace('mcp_tools("shop")', 'mcp_tools("agents")')
    folder = write(kind, agents, code if kind == "langgraph" else None)
    settings = (folder / "agent.yaml").read_text(encoding="utf-8")
    (folder / "agent.yaml").write_text(settings.split("mcp:")[0] + "agents: [writer]\n", encoding="utf-8")
    dock = server(fake_programs(tmp_path / "bin", "opencode") if kind == "acp" else {})
    task = dock.send("sample", "c1", 'ask_writer {"message": "rain"}')
    assert state_of(task) == "COMPLETED", dock.log()
    assert "a poem about rain, in asked after 0" in reply_of(task)
    [run] = dock.http.get("/agents/writer/runs").json()["runs"]
    assert run["caller"]["agent"] == "sample" and run["caller"]["context"] == "c1"


def test_a_node_asks_and_what_goes_wrong_is_said(server, tmp_path):
    agents, dock = tmp_path / "agents", server()
    function(agents, "writer", WRITER)
    write_agent(agents, "desk", NODE, "agents:\n  writer: {about: Only poems}\n")
    assert "It wrote a poem about rain" in reply_of(dock.send("desk", "c1", "rain"))
    task = dock.send("desk", "c2", "boom")
    assert state_of(task) == "FAILED" and "Writer could not answer: no ink" in said(task)
    (agents / "writer" / "agent.yaml").unlink()
    task = dock.send("desk", "c3", "rain")
    assert state_of(task) == "FAILED" and "There is no agent writer" in said(task)


def test_a_question_goes_to_the_person_and_the_answer_back(server, tmp_path):
    agents, dock = tmp_path / "agents", server()
    write_agent(agents, "writer", ASKS)
    write_agent(agents, "desk", NODE, "agents:\n  writer: {ask: true}\n")
    task = dock.send("desk", "c1", "rain")
    assert state_of(task) == "INPUT_REQUIRED" and "Desk wants to ask **Writer**" in said(task)
    task = dock.send("desk", "c1", "yes", task_id=task["id"])
    assert state_of(task) == "INPUT_REQUIRED" and "For whom?" in said(task) and "Writer" in said(task)
    task = dock.send("desk", "c1", "Ana", task_id=task["id"])
    assert state_of(task) == "COMPLETED" and reply_of(task) == "It wrote rain for Ana"
    # Stop while the question of the other one is open: that is closed too.
    task = dock.send("desk", "c2", "rain")
    task = dock.send("desk", "c2", "yes", task_id=task["id"])
    dock.rpc("desk", "CancelTask", {"id": task["id"]})
    asked = dock.http.get("/agents/writer/runs").json()["runs"][0]["context"]
    wait_until(lambda: not dock.context("writer", asked)["waiting"])


def test_stop_ends_the_other_agent_too(server, tmp_path):
    agents, dock = tmp_path / "agents", server()
    writer = function(agents, "writer", WRITER)
    write_agent(agents, "desk", NODE, "agents: [writer]\n")
    events = dock.stream("desk", "c1", "slow")
    task = next(events)["task"]["id"]
    wait_until(lambda: (writer / "lines").exists())
    dock.rpc("desk", "CancelTask", {"id": task})
    list(events)
    [run] = dock.http.get("/agents/writer/runs").json()["runs"]
    assert run["status"] == "cancelled"
    assert dock.http.get("/runs").json()["runs"] == []


def test_no_circles_and_objects(server, tmp_path):
    agents, dock = tmp_path / "agents", server()
    function(agents, "one", "def run(message, context):\n    return context.ask_agent('two', message)\n", "agents: [two]\n")
    function(agents, "two", "def run(message, context):\n    return context.ask_agent('one', message)\n", "agents: [one]\n")
    task = dock.send("one", "c1", "hi")
    assert state_of(task) == "FAILED" and "cannot ask each other" in said(task)
    function(agents, "sum", "def run(message, context):\n    return {'sum': context.data['a'] + context.data['b']}\n", "takes: {a: number, b: number}\nreturns: {sum: number}\n")
    function(agents, "uses", "import json\ndef run(message, context):\n    return str(json.loads(context.ask_agent('sum', {'a': 1, 'b': 2}))['sum'])\n", "agents: [sum]\n")
    assert reply_of(dock.send("uses", "c1", "go")) == "3"
    function(agents, "wrong", "def run(message, context):\n    return context.ask_agent('sum', {'a': 1})\n", "agents: [sum]\n")
    task = dock.send("wrong", "c1", "go")
    assert state_of(task) == "FAILED" and "b is missing" in said(task)


@pytest.mark.parametrize("value, problem", [
    ("writer", "must be a list"), (["Writer!"], "is no id"), (["me"], "cannot ask itself"), ({"w": {"asks": True}}, "unknown setting"), ({"w": {"ask": "yes"}}, "true or false"),
])
def test_wrong_settings_are_explained(value, problem):
    with pytest.raises(ValueError, match=problem):
        read(value, "me")


def test_a_try_asks_a_copy_and_leaves_no_run(server, tmp_path):
    agents = tmp_path / "agents"
    function(agents, "writer", WRITER)
    desk = write_agent(agents, "desk", NODE, "agents: [writer]\n")
    (desk / "tests.yaml").write_text("- message: rain\n  has: [It wrote a poem about rain]\n- message: boom\n", encoding="utf-8")
    dock = server({"DOCK_EDIT": "1"})
    assert dock.http.post("/agents/desk/trial", json={"tests": True}).status_code == 200
    job = wait_until(lambda: (found := dock.http.get("/agents/desk/trial").json()["trial"]) and not found["running"] and found, 40)
    assert [one["passed"] for one in job["results"]] == [True, False]
    assert "Writer could not answer: no ink" in job["results"][1]["output"]
    assert dock.http.get("/agents/writer/runs").json()["runs"] == [] and not (agents / "writer/lines").exists()
