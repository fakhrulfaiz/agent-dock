"""Run again from a step: the rest of a run once more, in a conversation of its own, from the state that was saved before the step."""

import pytest

from helpers import reply_of, said, state_of, write_agent

CODE = """
    from pathlib import Path
    from threading import Lock
    from typing import TypedDict
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt

    class State(TypedDict, total=False):
        text: str
        seen: list

    one_at_a_time = Lock()  # on Windows, two that add to a file at once can lose a line

    def note(name):
        with one_at_a_time, open("lines", "a") as f:
            f.write(name + "\\n")

    def look(state):
        note("look")
        return {"seen": [*state.get("seen", []), state["text"]]}

    def count(state):
        note("count")
        return {}

    def tell(state):
        note("tell")
        if Path("broken").exists():
            raise ValueError("it broke")
        if state["text"] == "ask":
            return {"text": "you said " + interrupt("Which one?")}
        return {"text": "saw " + ", ".join(state["seen"])}

    builder = StateGraph(State)
    for node in (look, count, tell):
        builder.add_node(node.__name__, node)
    builder.add_edge(START, "look")
    builder.add_edge(START, "count")
    builder.add_edge("look", "tell")
    builder.add_edge("count", "tell")
    builder.add_edge("tell", END)
"""


def runs(dock):
    found = dock.http.get("/agents/one/runs").json()["runs"]
    return [dock.http.get(f"/agents/one/runs/{run['id']}").json() for run in found]


def step(run, name):
    return next(s["id"] for s in run["steps"] if s["name"] == name)


def test_the_rest_of_a_run_runs_again_in_a_conversation_of_its_own(server, tmp_path):
    directory = write_agent(tmp_path / "agents", "one", CODE, "input: text\noutput: text\n")
    lines = lambda: (directory / "lines").read_text().split()  # noqa: E731
    dock = server()
    assert reply_of(dock.send("one", "c", "a")) == "saw a"
    (directory / "broken").touch()
    assert state_of(dock.send("one", "c", "b")) == "FAILED"
    (directory / "broken").unlink()
    [failed, _] = runs(dock)

    before = len(lines())
    task = dock.send("one", "d", "anything", again={"run": failed["id"], "step": step(failed, "tell")})
    assert reply_of(task) == "saw a, b"
    assert lines()[before:] == ["tell"]
    [latest, *_] = runs(dock)
    assert latest["message"] == "b" and latest["context"] == "d"
    assert latest["origin"] == {"run": failed["id"], "context": "c", "step": "tell"}
    assert [s["name"] for s in latest["steps"]] == ["tell"]

    # Steps that ran side by side run again together, and the new conversation goes on by itself.
    before = len(lines())
    assert reply_of(dock.send("one", "e", "", again={"run": failed["id"], "step": step(failed, "look")})) == "saw a, b"
    assert sorted(lines()[before:]) == ["count", "look", "tell"]
    assert reply_of(dock.send("one", "e", "z")) == "saw a, b, z"
    assert reply_of(dock.send("one", "c", "y")) == "saw a, b, y"  # the first one knows nothing of it


def test_a_question_is_asked_again(server, tmp_path):
    write_agent(tmp_path / "agents", "one", CODE, "input: text\noutput: text\n")
    dock = server()
    task = dock.send("one", "c", "ask")
    assert reply_of(dock.send("one", "c", "red", task_id=task["id"])) == "you said red"
    [answered, _] = runs(dock)
    task = dock.send("one", "d", "", again={"run": answered["id"], "step": step(answered, "tell")})
    assert state_of(task) == "INPUT_REQUIRED" and said(task) == "Which one?"
    assert reply_of(dock.send("one", "d", "blue", task_id=task["id"])) == "you said blue"


def test_what_cannot_run_again_says_why(server, tmp_path):
    directory = write_agent(tmp_path / "agents", "one", CODE, "input: text\noutput: text\n")
    dock = server({"DOCK_EDIT": "1"})
    dock.send("one", "c", "a")
    [run] = runs(dock)
    told = step(run, "tell")

    def problem(context="d", **again):
        return said(dock.send("one", context, "", again={"run": run["id"], "step": told} | again))

    assert problem(run="nothing") == "This run is no longer kept"
    assert problem(step="nothing") == "This run has no such step"
    assert problem(context="c") == "Running again from a step needs a new conversation"
    code = directory / "graph.py"
    code.write_text(code.read_text(encoding="utf-8").replace("tell", "say"), encoding="utf-8")
    assert problem() == "The state before this step is no longer there, or the graph has changed too much"


@pytest.mark.parametrize("again", ["x", {"run": 1}, {"run": "a"}])
def test_it_must_name_a_run_and_a_step(server, tmp_path, again):
    write_agent(tmp_path / "agents", "one", CODE, "input: text\noutput: text\n")
    assert said(server().send("one", "d", "", again=again)) == "metadata.again must be {run, step}"
