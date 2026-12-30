"""What a graph chose at a fork is told as a step, with the words of the model that chose."""

import pytest

from helpers import write_agent

ROUTED = """
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langgraph.graph import END, START, MessagesState, StateGraph

model = FakeListChatModel(responses=['{"source": "papers"}'])
tries = []

def route(state):
    return "vectors" if "papers" in model.invoke("Where?").content else "web"

def search(state): return {}
def web(state): return {}
def answer(state):
    tries.append(1)
    return {"messages": [("ai", "done")]}

def good(state):
    return "again" if len(tries) % 2 else "good"

builder = StateGraph(MessagesState)
for one in (search, web, answer):
    builder.add_node(one.__name__, one)
builder.add_conditional_edges(START, route, {"vectors": "search", "web": "web"})
builder.add_edge("search", "answer")
builder.add_edge("web", "answer")
builder.add_conditional_edges("answer", good, {"again": "answer", "good": END})
"""


@pytest.mark.parametrize("compiled", ["", "\nbuilder = builder.compile()\n"])
def test_a_choice_is_a_step(server, tmp_path, compiled):
    write_agent(tmp_path / "agents", "talk", ROUTED + compiled)
    dock = server()
    dock.send("talk", "c", "tea")
    run = dock.http.get("/agents/talk/runs").json()["runs"][0]["id"]
    steps = dock.http.get(f"/agents/talk/runs/{run}").json()["steps"]
    assert [(s["name"], s.get("about"), s["state"]) for s in steps] == [
        ("Chose search", "vectors", "done"), ("search", None, "done"), ("answer", None, "done"),
        ("Chose answer", "again", "done"), ("answer", None, "done"),
    ]
    assert steps[0]["work"]["output"] == '{"source": "papers"}' and steps[0]["again"] is False


def test_a_router_is_on_the_picture(server, tmp_path):
    write_agent(tmp_path / "agents", "talk", ROUTED)
    graph = server().http.get("/agents/talk/inside").json()["graph"]
    assert [(r["id"], r["title"], r["of"]) for r in graph["routers"]] == [("__start__ →", "route", "__start__"), ("answer →", "good", "answer")]
    assert '"papers" in model' in graph["routers"][0]["source"]
    assert {(e["by"], e["to"], e["label"]) for e in graph["edges"] if e.get("by")} == {
        ("__start__ →", "search", "vectors"), ("__start__ →", "web", ""), ("answer →", "answer", "again"), ("answer →", "__end__", "good"),
    }
