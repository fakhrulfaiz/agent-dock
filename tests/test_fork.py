"""As in LangGraph Studio: change the state after a step and go on from there, and wait before or after a step."""

import json

from helpers import reply_of, said, state_of, write_agent
from test_again import runs, step

CODE = """
    import operator
    from dataclasses import dataclass
    from typing import Annotated, Literal, TypedDict
    from langchain_core.documents import Document
    from langchain_core.messages import AIMessage
    from langgraph.graph import END, START, StateGraph, add_messages
    from langgraph.types import Command

    @dataclass
    class Grade:
        good: bool
        why: str = ""

    class State(TypedDict, total=False):
        messages: Annotated[list, add_messages]
        notes: Annotated[list[str], operator.add]
        found: list[Document]
        grade: Grade
        tries: int

    def look(state):
        return {"found": [Document("one", metadata={"n": 1}), Document("two")], "notes": ["looked"], "tries": 1}

    def beside(state):
        return {"notes": ["beside"]}

    def grade(state):
        return {"grade": Grade(False, "too short"), "notes": ["graded"]}

    def route(state) -> Literal["write", "refuse"]:
        return "write" if state["grade"].good else "refuse"

    def write(state):
        words = " ".join(d.page_content for d in state["found"])
        return {"messages": [AIMessage(f"wrote {words} {state['tries'] + 1} {state['notes']}")]}

    def refuse(state) -> Command[Literal["last"]]:
        return Command(goto="last", update={"notes": ["refused"]})

    def last(state):
        return {"messages": [AIMessage(f"no: {state['grade'].why} {state['notes'][-1]}")]}

    builder = StateGraph(State)
    for node in (look, beside, grade, write, refuse, last):
        builder.add_node(node.__name__, node)
    builder.add_edge(START, "look")
    builder.add_edge(START, "beside")
    builder.add_edge(["look", "beside"], "grade")
    builder.add_conditional_edges("grade", route)
    builder.add_edge("write", END)
    builder.add_edge("last", END)
"""


def after(dock, run, name):
    return dock.http.get(f"/agents/one/runs/{run['id']}/trace/{step(run, name)}").json()["state_after"]["values"]


def test_the_state_is_changed_and_the_run_goes_on(server, tmp_path):
    write_agent(tmp_path / "agents", "one", CODE)
    dock = server()
    assert reply_of(dock.send("one", "c", "hi")) == "no: too short refused"
    [first] = runs(dock)
    fork = lambda context, name, state: dock.send("one", context, "", again={"run": first["id"], "step": step(first, name), "state": json.dumps(state)})  # noqa: E731

    # What comes next is chosen again, and what was not touched is still the object it was.
    was = after(dock, first, "grade")
    assert reply_of(fork("d", "grade", {"grade": {**was["grade"], "good": True}})) == "wrote one two 2 ['beside', 'looked', 'graded']"
    [latest, *_] = runs(dock)
    assert latest["origin"] == {"run": first["id"], "context": "c", "step": "grade", "changed": ["grade"]} and [s["name"] for s in latest["steps"]] == ["write"]
    # Inside a list: one taken out, one changed. A field that collects gets the new value, not more of it.
    found = [{**was["found"][1], "page_content": "zwei"}, {"page_content": "three", "metadata": {}}]
    task = fork("e", "grade", {"grade": {"good": True, "why": ""}, "found": found, "notes": ["mine"], "tries": 4})
    assert reply_of(task) == "wrote zwei three 5 ['mine']"
    # Steps that ran side by side, and one that says itself where to go.
    assert reply_of(fork("f", "look", {"notes": ["new"]})) == "no: too short refused"
    assert reply_of(fork("g", "refuse", {"grade": {"good": False, "why": "because"}, "notes": ["x"]})) == "no: because x"
    # Messages.
    messages = after(dock, first, "last")["messages"]
    assert reply_of(fork("h", "last", {"messages": [messages[0], {**messages[1], "content": "changed"}]})) == "changed"
    assert reply_of(dock.send("one", "c", "again")).startswith("no:")  # the first one knows nothing of it

    assert "no field" in said(fork("i", "grade", {"nothing": 1}))
    assert "does not fit" in said(fork("j", "grade", {"tries": "many"}))
    assert state_of(dock.send("one", "k", "", again={"run": first["id"], "step": step(first, "grade"), "state": "{"})) == "FAILED"


def test_a_run_waits_at_a_step(server, tmp_path):
    write_agent(tmp_path / "agents", "one", CODE)
    dock = server()
    pause = {"before": ["write", "refuse", "gone"], "after": ["look"]}
    task = dock.send("one", "c", "hi", pause=pause)
    assert state_of(task) == "INPUT_REQUIRED" and said(task) == "Paused before grade"
    [run] = runs(dock)
    assert run["ask"]["paused"] and [one["name"] for one in run["ask"]["choices"]] == ["Continue"]
    assert after(dock, run, "look")["tries"] == 1
    task = dock.send("one", "c", "Continue", task=task["id"], pause=pause)
    assert said(task) == "Paused before refuse"
    # Changed from there, in a conversation of its own.
    [run, *_] = runs(dock)
    task2 = dock.send("one", "d", "", again={"run": run["id"], "step": step(run, "grade"), "state": {"grade": {"good": True}}})
    assert reply_of(task2).startswith("wrote one two")
    assert reply_of(dock.send("one", "c", "Continue", task=task["id"])) == "no: too short refused"
    # Other words than Continue are a new message.
    assert said(dock.send("one", "e", "hi", pause={"before": ["grade"]})) == "Paused before grade"
    assert reply_of(dock.send("one", "e", "something else")) == "no: too short refused"
    assert len([s for s in runs(dock)[0]["steps"] if s["name"] == "look"]) == 1
    assert state_of(dock.send("one", "f", "hi", pause={"when": []})) == "FAILED"


def test_a_run_begins_with_more_than_the_message(server, tmp_path):
    write_agent(tmp_path / "agents", "one", CODE)
    dock = server()
    inside = dock.http.get("/agents/one/inside").json()
    assert {"name": "tries", "type": "int"} in inside["more"] and {"name": "found", "type": "list[Document]"} in inside["more"]
    task = dock.send("one", "c", "hi", more=json.dumps({"notes": ["given"], "tries": 7}), pause={"before": ["look"]})
    assert said(task) == "Paused before look, beside" or said(task) == "Paused before beside, look"
    assert reply_of(dock.send("one", "c", "Continue", task=task["id"])) == "no: too short refused"
    [run, *_] = runs(dock)
    assert after(dock, run, "refuse")["notes"][0] == "given"
    assert "does not fit" in said(dock.send("one", "d", "hi", more={"tries": "many"}))
    assert "no other field" in said(dock.send("one", "e", "hi", more={"messages": []}))
