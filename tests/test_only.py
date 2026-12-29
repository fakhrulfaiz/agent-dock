"""One node of a graph by itself, with the state that a person gives it."""

import json

from helpers import reply_of, said, state_of, write_agent
from test_again import runs, step
from test_fork import CODE

MORE = """
    from pathlib import Path
    from langgraph.types import Send, interrupt

    class One(TypedDict):
        item: str

    def ask(state):
        return {"notes": [interrupt("Really?")]}

    def each(state: One):
        return {"notes": [state["item"].upper()]}

    def fan(state) -> list[Send]:
        return [Send("each", {"item": word}) for word in ("a", "b")]

    def broken(state):
        raise ValueError("no " + state["nothing"])

    for node in (ask, each, broken):
        builder.add_node(node.__name__, node)
    builder.add_node("ask_way", lambda state: {"tries": 9})
    builder.add_conditional_edges("ask_way", route)
    builder.add_node("late", lambda state: {"tries": state["tries"] + 1}, defer=True)
    builder.add_conditional_edges("last", fan, ["each"])
    builder.add_edge("ask", "broken")
    
"""


def test_one_node_runs_alone(server, tmp_path):
    write_agent(tmp_path / "agents", "one", CODE.replace('    builder.add_edge("last", END)\n', "") + MORE)
    dock = server()
    names = iter(range(100))

    def only(node, state=None, **more):
        return dock.send("one", f"only-{next(names)}", "", only={"node": node, **({"state": json.dumps(state)} if state else {}), **more})

    inside = dock.http.get("/agents/one/inside").json()
    takes = {node["id"]: node.get("takes") for node in inside["graph"]["nodes"]}
    assert {"name": "messages", "type": "messages"} in takes["write"] and takes["each"] == [{"name": "item", "type": "str"}] and takes["__start__"] is None

    # Typed values become what the code uses, and nothing runs before or after the node.
    given = {"found": [{"page_content": "one", "metadata": {}}], "tries": 2, "notes": ["mine"], "messages": [{"type": "human", "content": "hi"}]}
    task = only("write", given)
    answer = json.loads(reply_of(task))
    assert answer["next"] == [] and answer["wrote"]["messages"][0]["content"] == "wrote one 3 ['mine']"
    [run] = runs(dock)
    assert [s["name"] for s in run["steps"]] == ["write"] and run["origin"] == {"only": "write"} and run["message"] == "Only write"
    # Where it would go: by a router, by its own Command, and to several.
    assert json.loads(reply_of(only("grade")))["next"] == ["refuse"]
    assert json.loads(reply_of(only("refuse", {"notes": ["x"]}))) == {"wrote": {"notes": ["refused"]}, "next": ["last"]}
    assert json.loads(reply_of(only("last", {"grade": {"good": False, "why": "bad"}, "notes": ["x"]})))["next"] == ["each"]
    assert json.loads(reply_of(only("each", {"item": "z"})))["wrote"] == {"notes": ["Z"]}
    assert json.loads(reply_of(only("late", {"tries": 1})))["wrote"] == {"tries": 2}

    # The node is done, and its router lacks a value.
    answer = json.loads(reply_of(only("ask_way")))
    assert answer == {"wrote": {"tries": 9}, "next": [], "unclear": "KeyError: 'grade'"}

    # A question, and still only this node after the answer.
    task = only("ask")
    assert state_of(task) == "INPUT_REQUIRED" and said(task) == "Really?"
    answer = json.loads(reply_of(dock.send("one", task["contextId"], "yes", task=task["id"])))
    assert answer == {"wrote": {"notes": ["yes"]}, "next": ["broken"]}

    assert "nothing" in said(only("broken"))
    assert "no node" in said(only("gone"))
    assert "no field" in said(only("write", {"gone": 1}))
    assert "does not fit" in said(only("write", {"tries": "many"}))
    assert state_of(only("write", [1])) == "FAILED"


def test_one_node_begins_as_in_an_earlier_run(server, tmp_path):
    write_agent(tmp_path / "agents", "one", CODE)
    dock = server()
    assert reply_of(dock.send("one", "c", "hi")) == "no: too short refused"
    [first] = runs(dock)
    begun = {"run": first["id"], "step": step(first, "last")}
    before = dock.http.get(f"/agents/one/runs/{first['id']}/trace/{begun['step']}").json()["state_before"]
    assert before["tries"] == 1 and before["notes"][-1] == "refused" and len(before["messages"]) == 1

    task = dock.send("one", "d", "", only={"node": "last", "from": begun, "state": json.dumps({**before, "grade": {"good": False, "why": "mine"}})})
    [message] = json.loads(reply_of(task))["wrote"]["messages"]
    assert message["content"] == "no: mine refused"
    [latest, *_] = runs(dock)
    assert latest["origin"]["only"] == "last" and latest["origin"]["run"] == first["id"]
    # Without a value, a field is as it was. The conversation goes on as any other.
    assert json.loads(reply_of(dock.send("one", "e", "", only={"node": "last", "from": begun})))["wrote"]["messages"][0]["content"] == "no: too short refused"
    assert "new conversation" in said(dock.send("one", "e", "", only={"node": "last"}))
    assert reply_of(dock.send("one", "e", "and now")).startswith("no: too short")


def test_a_graph_with_a_node_for_all_errors(server, tmp_path):
    write_agent(tmp_path / "agents", "one", CODE + """
    builder.set_node_defaults(error_handler=lambda state: {"notes": ["sorry"]})
""")
    dock = server()
    inside = dock.http.get("/agents/one/inside").json()
    assert inside["ok"] and "write" in [node["id"] for node in inside["graph"]["nodes"]]
    assert json.loads(reply_of(dock.send("one", "c", "", only={"node": "look"})))["wrote"]["tries"] == 1
