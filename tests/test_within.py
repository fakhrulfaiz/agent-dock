"""A graph that the function of a node makes and runs itself is on the picture, and its steps are in a run."""

import pytest
from helpers import reply_of, write_agent

HEAD = """
import operator
from typing import Annotated, Literal, TypedDict
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph

class State(TypedDict):
    text: str

class Talk(TypedDict):
    messages: Annotated[list, operator.add]

@tool
def look(word: str) -> str:
    "Looks a word up."
    return word + "!"

def make_model(tools):
    def think(state):
        if len(state["messages"]) > 1:
            return {"messages": [AIMessage("done " + state["messages"][-1].content)]}
        return {"messages": [AIMessage("", tool_calls=[{"name": "look", "args": {"word": state["messages"][0].content}, "id": "1"}])]}
    return think

def use_tools(state):
    return {"messages": [ToolMessage(look.invoke(c["args"]), tool_call_id=c["id"]) for c in state["messages"][-1].tool_calls]}

def goes_on(state) -> Literal["tools", "__end__"]:
    return "tools" if state["messages"][-1].tool_calls else END

def choose(state):
    return {"text": state["text"]}
"""
LOOP = """
async def work(text):
    builder = StateGraph(Talk)
    builder.add_node("model", make_model([look]))
    builder.add_node("tools", use_tools)
    builder.add_edge(START, "model")
    builder.add_conditional_edges("model", goes_on)
    builder.add_edge("tools", "model")
    agent = builder.compile()
    return (await agent.ainvoke({"messages": [AIMessage(text)]}))["messages"][-1].content

async def executor(state):
    return {"text": await work(state["text"])}
"""
TAIL = """
builder = StateGraph(State)
builder.add_node("choose", choose)
builder.add_node("executor", executor)
builder.add_edge(START, "choose")
builder.add_edge("choose", "executor")
builder.add_edge("executor", END)
"""


def picture(dock):
    inside = dock.http.get("/agents/one/inside").json()
    assert inside["ok"], inside["problem"]
    return {n["id"]: n for n in inside["graph"]["nodes"]}


def test_an_agent_made_in_a_function(server, tmp_path):
    write_agent(tmp_path / "agents", "one", HEAD + LOOP + TAIL, "input: text\noutput: text\n")
    dock = server({"DOCK_EDIT": "1"})
    nodes = picture(dock)
    assert nodes["choose"]["kind"] == "function" and nodes["executor"]["kind"] == "agent" and nodes["executor"]["file"] == "graph.py"
    inner = {n["id"]: n for n in nodes["executor"]["graph"]["nodes"]}
    assert set(inner) == {"__start__", "model", "tools", "__end__"} and [t["name"] for t in inner["tools"]["tools"]] == ["look"]
    lines = {(e["from"], e["to"], e["conditional"]) for e in nodes["executor"]["graph"]["edges"]}
    assert lines == {("__start__", "model", False), ("model", "tools", True), ("model", "__end__", True), ("tools", "model", False)}
    # It is still a node like any other to change.
    assert "lines" in [a["id"] for a in dock.http.get("/agents/one/edits").json()["nodes"]["executor"]]

    task = dock.send("one", "a", "tea")
    assert reply_of(task) == "done tea!"
    [run] = dock.http.get("/agents/one/runs").json()["runs"]
    paths = [s.get("path") for s in dock.http.get(f"/agents/one/runs/{run['id']}").json()["steps"]]
    assert paths.count("executor:model") == 2 and paths.count("executor:tools") == 1


@pytest.mark.parametrize("work, kind", [
    ("inner = StateGraph(Talk).add_node('model', make_model([])).add_edge(START, 'model').compile()\ndef executor(state):\n    return {'text': inner.invoke({'messages': []})['messages'][-1].content}\n", "graph"),  # made already
    ("def executor(state):\n    from langgraph.prebuilt import create_react_agent\n    create_react_agent(None, [look])\n    return {}\n", "agent"),
    ("def executor(state):\n    b = StateGraph(Talk)\n    for name in ('a', 'b'):\n        b.add_node(name, use_tools)\n    return {}\n", "function"),  # cannot be read, so nothing is said
    ("def executor(state):\n    make_model([]).with_structured_output(State)\n    return {}\n", "function"),  # only a call of a model
])
def test_what_else_a_function_can_run(server, tmp_path, work, kind):
    write_agent(tmp_path / "agents", "one", HEAD + work + TAIL, "input: text\noutput: text\n")
    assert picture(server({}))["executor"]["kind"] == kind


TWO = """
def research(text):
    builder = StateGraph(Talk)
    builder.add_node("model", make_model([look]))
    builder.add_node("tools", use_tools)
    builder.add_edge(START, "model")
    builder.add_conditional_edges("model", goes_on)
    builder.add_edge("tools", "model")
    return builder.compile().invoke({"messages": [AIMessage(text)]})["messages"][-1].content

class Desk:
    def __init__(self):
        self.graph = StateGraph(State).add_node("polish", choose).add_edge(START, "polish").add_edge("polish", END).compile()

    def run(self, text):
        return self.graph.invoke({"text": text})["text"]

desk = Desk()

def executor(state):
    return {"text": desk.run(research(state["text"]))}
"""


def test_a_function_that_runs_several_graphs(server, tmp_path):
    write_agent(tmp_path / "agents", "one", HEAD + TWO + TAIL, "input: text\noutput: text\n")
    dock = server({"DOCK_EDIT": "1"})
    node = picture(dock)["executor"]
    inner = {n["id"]: n for n in node["graph"]["nodes"]}
    assert node["kind"] == "graph" and node["graph"]["several"] and node["graph"]["edges"] == []
    assert {name: n["kind"] for name, n in inner.items()} == {"research": "agent", "graph": "graph"}
    assert "polish" in [n["id"] for n in inner["graph"]["graph"]["nodes"]]
    assert reply_of(dock.send("one", "a", "tea")) == "done tea!"
    assert "lines" in [a["id"] for a in dock.http.get("/agents/one/edits").json()["nodes"]["executor"]]  # the graphs inside do not stand in its way
    # LangGraph counts the graphs that one node runs; the steps of the second one have a place like any other.
    [run] = dock.http.get("/agents/one/runs").json()["runs"]
    paths = [s["path"] for s in dock.http.get(f"/agents/one/runs/{run['id']}").json()["steps"]]
    assert paths.count("executor:model") == 2 and "executor:polish" in paths
