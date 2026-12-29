"""Code with several agents: which one answers, and choosing another one."""

from helpers import reply_of, wait_until
from test_bring import LG

WORKER = LG + """from typing import TypedDict

class State(TypedDict):
    text: str

def work(state):
    return {"text": state["text"] + " SAID"}

builder = StateGraph(State)
builder.add_node("work", work)
builder.add_edge("__start__", "work")
graph = builder.compile()
"""
LEAD = LG + """from agents.one import State, graph as one
from agents.two import graph as two

def ask(state):
    return two.invoke(state)

lead = StateGraph(State)
lead.add_node("one", one)
lead.add_node("ask", ask)
lead.add_edge("__start__", "one")
lead.add_edge("one", "ask")
"""


def test_the_one_that_leads_answers_and_another_can_be_chosen(server, tmp_path):
    code = tmp_path / "code"
    (code / "agents").mkdir(parents=True)
    for name, text in {"agents/__init__.py": "", "agents/one.py": WORKER.replace("SAID", "1"), "agents/two.py": WORKER.replace("SAID", "2"), "team.py": LEAD}.items():
        (code / name).write_text(text, encoding="utf-8")
    dock = server({"DOCK_EDIT": "1"})
    assert dock.http.post("/bring", json={"id": "team", "name": "Team", "path": str(code)}).status_code == 200
    parts = dock.http.get("/agents/team/parts").json()
    assert (parts["now"], parts["alone"]) == ("team:lead", False)
    assert [(one["entry"], len(one["uses"])) for one in parts["agents"]] == [("team:lead", 2), ("agents.one:builder", 0), ("agents.two:builder", 0)]
    settings = tmp_path / "agents/team/agent.yaml"
    (tmp_path / "agents/team/pyproject.toml").unlink()  # with the packages of the service, so no network is needed
    settings.write_text(settings.read_text(encoding="utf-8") + "input: text\noutput: text\n", encoding="utf-8")
    dock.http.post("/agents/team/set-up", json={})
    wait_until(lambda: dock.http.get("/agents/team/set-up").json()["job"]["end"], 60)
    assert reply_of(dock.send("team", "a", "hi")) == "hi 1 2"
    assert dock.http.put("/agents/team/parts", json={"entry": "os:system"}).status_code == 400
    assert dock.http.put("/agents/team/parts", json={"entry": "agents.two:builder"}).status_code == 200
    parts = dock.http.get("/agents/team/parts").json()
    assert (parts["now"], parts["alone"]) == ("agents.two:builder", True) and "input: text" in settings.read_text(encoding="utf-8")
    assert reply_of(dock.send("team", "b", "hi")) == "hi 2"
