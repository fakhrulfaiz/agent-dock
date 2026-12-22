"""Changes on the picture: the code they write has to load and run, and what is not clear is left alone."""

import shutil

from helpers import EXAMPLES, link, reply_of, write_agent

GRAPH = """
from typing import TypedDict
from langgraph.graph import END, START, StateGraph

class State(TypedDict):
    text: str

def shout(state):
    return {"text": state["text"].upper()}

def end(state):
    return {"text": state["text"] + "!"}

builder = StateGraph(State)
builder.add_node("shout", shout)
builder.add_node("end", end)
builder.add_edge(START, "shout")
builder.add_edge("shout", "end")
builder.add_edge("end", END)
"""


class Bench:
    def __init__(self, dock, agent):
        self.http, self.agent, self.url = dock.http, agent, f"/agents/{agent}/edits"

    def ask(self, action, at="", versions=None, **values):
        return self.http.post(self.url, json={"action": action, "at": at, "values": values, **({"versions": versions} if versions else {})})

    def do(self, action, at="", **values):
        seen = self.ask(action, at, **values)
        assert seen.status_code == 200, seen.text
        saved = self.ask(action, at, {c["path"]: c["version"] for c in seen.json()["changes"]}, **values)
        assert saved.status_code == 200, saved.text
        return saved.json()["changes"]

    def picture(self):
        inside = self.http.get(f"/agents/{self.agent}/inside").json()
        assert inside["ok"], inside
        return inside

    def graph(self):
        graph = self.picture()["graph"]
        return {n["id"] for n in graph["nodes"]} - {"__start__", "__end__"}, {f'{e["from"]} → {e["to"]}' for e in graph["edges"]}


def copy(agents, name):
    shutil.copytree(EXAMPLES / name, agents / name, ignore=shutil.ignore_patterns(".venv", "__pycache__"))
    link(agents / name / ".venv", EXAMPLES / name / ".venv")


def test_nodes_and_lines_of_a_graph(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", GRAPH, "input: text\noutput: text\n")
    dock = server({"DOCK_EDIT": "1"})
    bench = Bench(dock, "one")
    offers = dock.http.get(bench.url).json()
    assert set(offers["lines"]) == {"__start__ → shout", "shout → end", "end → __end__"}

    before = (folder / "graph.py").read_text(encoding="utf-8")
    preview = bench.ask("between", "shout → end", name="check", what="function")
    assert preview.status_code == 200 and (folder / "graph.py").read_text(encoding="utf-8") == before  # only shown
    [change] = bench.do("between", "shout → end", name="check", what="function")
    nodes, lines = bench.graph()
    assert nodes == {"shout", "check", "end"} and {"shout → check", "check → end"} <= lines and "shout → end" not in lines
    assert reply_of(dock.send("one", "c", "hi")) == "HI!"

    # Saved over what somebody else wrote: no. Taken back with the version it was saved as: yes.
    assert bench.ask("remove", "check", {"graph.py": change["version"]}).status_code == 409
    back = dock.http.put("/agents/one/files/graph.py", json={"text": change["before"], "version": change["saved"]})
    assert back.status_code == 200 and (folder / "graph.py").read_text(encoding="utf-8") == before

    bench.do("remove", "shout")
    assert bench.graph() == ({"end"}, {"__start__ → end", "end → __end__"})
    assert reply_of(dock.send("one", "c", "hi")) == "hi!"
    for action, at, values, words in (
        ("add", "", {"name": "end", "what": "function", "after": "end"}, "end"),
        ("disconnect", "__start__ → end", {}, "Nothing would come after Start"),
        ("remove", "nobody", {}, "cannot be changed here"),
    ):
        refused = bench.ask(action, at, **values)
        assert refused.status_code in (400, 409, 422) and words in refused.json()["error"], refused.text


def test_a_graph_that_is_built_in_another_way_is_left_to_the_code(server, tmp_path):
    write_agent(tmp_path / "agents", "one", GRAPH.replace('builder.add_node("end", end)', 'for name in ["end"]:\n    builder.add_node(name, end)'))
    dock = server({"DOCK_EDIT": "1"})
    refused = dock.http.get("/agents/one/edits")
    assert refused.status_code == 422 and "only be changed in the code" in refused.json()["error"]


def test_nothing_is_changed_when_editing_is_off(server, tmp_path):
    write_agent(tmp_path / "agents", "one", GRAPH)
    dock = server({"DOCK_EDIT": ""})
    assert Bench(dock, "one").ask("remove", "end").status_code == 403


def test_members_and_tasks_of_a_crew(crew_environment, server, tmp_path):
    copy(tmp_path / "agents", "research-crew")
    bench = Bench(server({"DOCK_EDIT": "1", "DEEPSEEK_API_KEY": "k"}), "research-crew")
    crew = bench.picture()["crew"]
    count = len(crew["members"]), len(crew["tasks"])
    bench.do("add_member", role="Editor", goal="Short texts", backstory='Says "no" often', tools=["calculator"])
    offered = bench.http.get(bench.url).json()["board"][0]["fields"]
    editor = next(value for f in offered if f["name"] == "member" for value, label in f["choices"] if label == "Editor")
    last = next(f for f in offered if f["name"] == "place")["choices"][-1][0]
    bench.do("add_task", description="Shorten {topic}", expected_output="Half as long", member=editor, place=last)
    crew = bench.picture()["crew"]
    assert (len(crew["members"]), len(crew["tasks"])) == (count[0] + 1, count[1] + 1)
    assert crew["members"][-1]["backstory"] == 'Says "no" often' and crew["members"][-1]["tools"][0]["name"]
    assert crew["tasks"][-1]["description"] == "Shorten {topic}" and crew["tasks"][-1]["agent"] == len(crew["members"]) - 1
    bench.do("remove_task", f"task-{count[1]}")
    bench.do("remove_member", f"member-{count[0]}")
    assert len(bench.picture()["crew"]["members"]) == count[0]


def test_agents_of_adk(adk_environment, server, tmp_path):
    copy(tmp_path / "agents", "language-desk")
    bench = Bench(server({"DOCK_EDIT": "1", "GOOGLE_API_KEY": "k"}), "language-desk")
    bench.do("add", name="poet", instruction="Write a poem", description="Writes poems", tools=["current_time"], under="front_desk")
    nodes, lines = bench.graph()
    assert {"poet", "poet tools"} <= nodes and "front_desk → poet" in lines
    bench.do("change", "translator", instruction="Translate\nit", description="Translates", tools=[])
    texts = {n["id"]: n.get("prompts") for n in bench.picture()["graph"]["nodes"]}
    assert texts["translator"][0]["text"] == "Translate\nit"
    bench.do("remove", "poet")
    assert bench.graph()[0] == {"front_desk", "translator", "proofreader"}


def test_the_agent_of_pydantic_ai(pydantic_ai_environment, server, tmp_path):
    copy(tmp_path / "agents", "reminders")
    bench = Bench(server({"DOCK_EDIT": "1", "DEEPSEEK_API_KEY": "k"}), "reminders")
    bench.do("change", "keeper", instructions="Be brief", tools=["current_time"])
    nodes = {n["id"]: n for n in bench.picture()["graph"]["nodes"]}
    assert nodes["keeper"]["prompts"][0]["text"] == "Be brief"
    assert [t["name"] for t in nodes["keeper tools"]["tools"]] == ["list_reminders", "add_reminder", "delete_reminder", "current_time"]
