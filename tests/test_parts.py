"""Code with several agents: which one answers, and choosing another one."""

import ast

from dock import bring, overview, parts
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
    for name, text in {"agents/__init__.py": "", "agents/one.py": WORKER.replace("SAID", "1"), "agents/two.py": WORKER.replace("SAID", "2"), "team.py": LEAD, "app.py": "import gradio\nfrom team import lead\n"}.items():
        (code / name).write_text(text, encoding="utf-8")
    dock = server({"DOCK_EDIT": "1"})
    assert dock.http.post("/bring", json={"id": "team", "name": "Team", "path": str(code)}).status_code == 200
    seen = dock.http.get("/agents/team/parts").json()
    assert (seen["now"], seen["alone"]) == ("team:lead", False)
    assert [(one["entry"], len(one["uses"])) for one in seen["agents"]] == [("team:lead", 2), ("agents.one:builder", 0), ("agents.two:builder", 0)]
    assert [one["runs_in"] for one in seen["agents"]] == [["app.py"], [], []]
    settings = tmp_path / "agents/team/agent.yaml"
    (tmp_path / "agents/team/pyproject.toml").unlink()  # with the packages of the service, so no network is needed
    settings.write_text(settings.read_text(encoding="utf-8") + "input: text\noutput: text\n", encoding="utf-8")
    dock.http.post("/agents/team/set-up", json={})
    wait_until(lambda: dock.http.get("/agents/team/set-up").json()["job"]["end"], 60)
    assert reply_of(dock.send("team", "a", "hi")) == "hi 1 2"
    assert dock.http.put("/agents/team/parts", json={"entry": "os:system"}).status_code == 400
    assert dock.http.put("/agents/team/parts", json={"entry": "agents.two:builder"}).status_code == 200
    seen = dock.http.get("/agents/team/parts").json()
    assert (seen["now"], seen["alone"]) == ("agents.two:builder", True) and "input: text" in settings.read_text(encoding="utf-8")
    assert reply_of(dock.send("team", "b", "hi")) == "hi 2"


def test_the_one_of_the_web_app_goes_before_one_with_more_others(tmp_path):
    code = {"agents/one": WORKER, "agents/two": WORKER, "old": LEAD, "new": LG + "from agents.one import State, graph\nlead = StateGraph(State)\nlead.add_node('one', graph)\n",
            "service": "def start():\n    from new import lead\n    return lead, open('data/shop.db')\n", "server": "from fastapi import FastAPI\nimport service\napp = FastAPI()\n", "demo": "import gradio\nfrom old import lead\n"}
    (tmp_path / "agents").mkdir()
    for name, text in code.items():
        (tmp_path / f"{name}.py").write_text(text, encoding="utf-8")
    (tmp_path / "Dockerfile").write_text('FROM python\nCMD ["uvicorn", "server:app"]\n', encoding="utf-8")
    found, uses = bring.agents_in({name.replace("/", "."): ast.parse(text) for name, text in code.items()})
    best = parts.leader(found, uses)
    assert (best.entry, best.web, best.runs_in) == ("new:lead", 2, ["server.py", "service.py"])
    assert next(one for one in found if one.entry == "old:lead").web == 1
    said = overview.of(tmp_path, "old:lead", chosen=False)
    assert "new:lead (has 1 others work for it; the web app server.py" in said and 'CMD ["uvicorn", "server:app"]' in said and "not there: shop.db" in said and "guessed" in said
