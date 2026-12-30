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


NODES = """
from typing import Literal
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.types import Command, interrupt

def only(state) -> Command[Literal["saves", "asks"]]:
    def inner():
        return 1
    if inner():
        return Command(goto="saves")
    return Command(goto="asks") if state else Command(goto="saves")

def saves(state) -> Command[Literal["asks"]]:
    if not state:
        return Command(goto="asks")
    return Command(goto="asks", update={"messages": []})

def asks(state) -> Command[Literal["__end__"]]:
    interrupt("Go on?")
    return Command(goto="__end__")

builder = StateGraph(MessagesState)
for one in (only, saves, asks):
    builder.add_node(one.__name__, one)
builder.add_edge(START, "only")
"""


def test_a_node_that_only_chooses_is_told_from_one_that_works(server, tmp_path):
    write_agent(tmp_path / "agents", "talk", NODES)
    nodes = server().http.get("/agents/talk/inside").json()["graph"]["nodes"]
    assert [n["id"] for n in nodes if n.get("chooses")] == ["only"] and [n["id"] for n in nodes if n.get("decides")] == ["only", "saves", "asks"]


APPROVED = '''
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.types import interrupt

# As HumanInTheLoopMiddleware of LangChain asks, which Deep Agents uses too.
def tools(state):
    wanted = [{"name": "write_file", "args": {"path": "a.txt"}}, {"name": "ls", "args": {}}]
    said = interrupt({"action_requests": wanted, "review_configs": [{"action_name": w["name"], "allowed_decisions": ["approve", "edit", "reject"]} for w in wanted]})
    one = interrupt({"type": "tool_approval", "tool_call_id": "c", "name": "execute", "args": {"command": "ls"}, "description": ""})
    return {"messages": [("ai", str([said["decisions"], one]))]}

builder = StateGraph(MessagesState)
builder.add_node(tools)
builder.add_edge(START, "tools")
'''


def test_the_approval_of_langchain_is_a_yes_or_a_no(server, tmp_path):
    write_agent(tmp_path / "agents", "talk", APPROVED)
    http = server().http
    say = lambda text, **more: http.post("/agents/talk/invoke", json={"input": text, **more}).json()
    first = say("go")
    assert first["question"] == "Allow write_file (path: a.txt) and ls?"
    assert [one if isinstance(one, str) else one["name"] for one in first["choices"]] == ["Allow", "Do not allow"]
    second = say("Allow", conversation=first["conversation"])
    assert second["question"] == "Allow execute (command: ls)?"
    end = say("use the other folder", conversation=first["conversation"])
    assert end["output"] == str([[{"type": "approve"}, {"type": "approve"}], {"type": "reject", "message": "use the other folder"}])
