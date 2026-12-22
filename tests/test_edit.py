"""Changes on the picture: the code they write has to load and run, and what is not clear is left alone."""

import json
import shutil
import sys
from pathlib import Path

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


MODEL = """
import sys
from langchain_core.language_models import FakeListChatModel

class ChatFake(FakeListChatModel):
    model: str = ""
    responses: list = ["Money."]

    async def _astream(self, messages, *args, **kwargs):
        print(messages[0].text, file=sys.stderr, flush=True)
        async for piece in super()._astream(messages, *args, **kwargs):
            yield piece
"""
CHAT = """
from langchain_core.messages import AIMessage
from langchain_fake import ChatFake
from langgraph.graph import END, START, MessagesState, StateGraph

MODEL = ChatFake(model="fake")

def talk(state):
    return {"messages": [AIMessage(f"said {len(state['messages'])}")]}

builder = StateGraph(MessagesState)
builder.add_node("talk", talk)
builder.add_edge(START, "talk")
builder.add_edge("talk", END)
"""

CALLER = """
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

class ChatFake(BaseChatModel):
    _llm_type = "fake"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        last = messages[-1]
        answer = AIMessage(last.content) if last.type == "tool" else AIMessage("", tool_calls=[{"name": "shop_look", "args": {"word": "tea"}, "id": "1"}])
        return ChatResult(generations=[ChatGeneration(message=answer)])
"""
CALLS = """
from langchain_fake import ChatFake
from langgraph.graph import END, START, MessagesState, StateGraph

async def talk(state):
    return {"messages": [await ChatFake().ainvoke(state["messages"])]}

builder = StateGraph(MessagesState)
builder.add_node("talk", talk)
builder.add_edge(START, "talk")
builder.add_edge("talk", END)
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


def test_code_of_your_own_and_a_router(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", GRAPH, "input: text\noutput: text\n")
    dock = server({"DOCK_EDIT": "1"})
    bench = Bench(dock, "one")
    # Into a new file, with its import. State is made in graph.py, so that file cannot import it.
    code = 'import re\n\ndef my_step(state: State) -> dict:\n    return {"text": re.sub("A", "4", state["text"])}\n'
    changes = bench.do("between", "shout → end", name="digits", what="function", code=code, file="steps/more.py")
    assert {c["path"] for c in changes} == {"graph.py", "steps/more.py"}
    assert reply_of(dock.send("one", "a", "banana")) == "B4N4N4!"
    bench.do("code", "digits", code='def digits(state):\n    return {"text": state["text"] + "?"}')
    assert reply_of(dock.send("one", "b", "a")) == "A?!"
    (folder / "helpers.py").write_text('def quiet(state):\n    return {"text": state["text"].lower()}\n', encoding="utf-8")
    bench.do("add", name="hush", what="found", function="helpers.py:quiet", after="end")
    assert reply_of(dock.send("one", "c", "a")) == "a?!"

    # Back to `digits` until there are three question marks, but not more often than twice in a row.
    ways = [{"name": "enough", "to": "end", "test": "contains", "text": "???"}, {"name": "again", "to": "digits", "test": "contains", "text": "A"}]
    bench.do("router_between", "digits → end", name="choose", how="rule", reads="text", ways=ways, otherwise="end", rounds="2")
    nodes, lines = bench.graph()
    assert "choose" in nodes and {"digits → choose", "choose → digits", "choose → end"} <= lines
    assert reply_of(dock.send("one", "d", "a")) == "a???!" and reply_of(dock.send("one", "e", "b")) == "b?!"
    bench.do("ways", "choose", ways=[{"name": "again", "to": "digits", "test": "contains", "text": "a"}], rounds="4")
    assert reply_of(dock.send("one", "f", "a")) == "a?????!"
    for action, at, values, words in (
        ("ways", "choose", {"otherwise": "digits"}, "round for ever"),
        ("ways", "choose", {"ways": []}, "at least one way"),
        ("between", "end → hush", {"name": "x", "what": "function", "code": "def x(state):\n    return nothing"}, "nothing, which is not made"),
        ("between", "end → hush", {"name": "x", "what": "function", "code": "def x(state)"}, "not correct Python"),
        ("between", "end → hush", {"name": "x", "what": "function", "file": "../x.py"}, "cannot be opened"),
    ):
        refused = bench.ask(action, at, **values)
        assert refused.status_code in (400, 403, 422) and words in refused.json()["error"], refused.text
    bench.do("remove", "digits", instead="hush")
    assert "choose → hush" in bench.graph()[1]
    bench.do("remove", "choose")
    assert bench.graph()[0] == {"shout", "end", "hush"} and "choose" not in (folder / "graph.py").read_text(encoding="utf-8").lower()
    assert reply_of(dock.send("one", "g", "a")) == "a!"


def test_a_router_with_code_or_a_model(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", CHAT)
    (folder / "langchain_fake.py").write_text(MODEL, encoding="utf-8")  # as if it came from a package
    dock = server({"DOCK_EDIT": "1"})
    bench = Bench(dock, "one")
    code = 'def pick(state):\n    return "back" if len(state["messages"]) < 4 else "on"'
    ways = [{"name": "back", "to": "talk"}, {"name": "on", "to": "__end__"}]
    bench.do("router", name="more", how="code", ways=ways, code=code, otherwise="__end__", after="talk")  # MessagesState gets a counter
    assert {"more → talk", "more → __end__"} <= bench.graph()[1]
    assert reply_of(dock.send("one", "a", "hi")) == "said 3"
    ways = [{"name": "Money", "to": "talk", "text": "about paying"}]
    bench.do("router_between", "__start__ → talk", name="topic", how="model", reads="messages", ways=ways, otherwise="__end__")
    assert reply_of(dock.send("one", "b", "money")) == "said 3"
    assert "Money: about paying" in dock.log()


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
    bench.do("tool", code='def rhyme(word: str) -> str:\n    """Finds a rhyme."""\n    return word', file="words.py", owner="poet")
    tools = next(n for n in bench.picture()["graph"]["nodes"] if n["id"] == "poet tools")["tools"]
    assert [t["name"] for t in tools] == ["current_time", "rhyme"] and (tmp_path / "agents/language-desk/words.py").exists()
    bench.do("remove", "poet")
    assert bench.graph()[0] == {"front_desk", "translator", "proofreader"}


def test_the_agent_of_pydantic_ai(pydantic_ai_environment, server, tmp_path):
    copy(tmp_path / "agents", "reminders")
    bench = Bench(server({"DOCK_EDIT": "1", "DEEPSEEK_API_KEY": "k"}), "reminders")
    bench.do("change", "keeper", instructions="Be brief", tools=["current_time"])
    nodes = {n["id"]: n for n in bench.picture()["graph"]["nodes"]}
    assert nodes["keeper"]["prompts"][0]["text"] == "Be brief"
    assert [t["name"] for t in nodes["keeper tools"]["tools"]] == ["list_reminders", "add_reminder", "delete_reminder", "current_time"]


def test_a_model_gets_the_tools_of_an_mcp_server(server, tmp_path):
    shop = json.dumps([sys.executable, str(Path(__file__).with_name("mcp_server.py")), "stdio"])
    directory = write_agent(tmp_path / "agents", "pair", CALLS, f"mcp:\n  shop: {{command: {shop}, tools: [look]}}\n  bare: {{url: 'https://example.com'}}\n")
    (directory / "langchain_fake.py").write_text(CALLER, encoding="utf-8")
    dock = server({"DOCK_EDIT": "1", "SHOP_KEY": "k"})
    bench = Bench(dock, "pair")
    add = next(a for a in dock.http.get(bench.url).json()["board"] if a["id"] == "add")
    [servers] = [f for f in add["fields"] if f["name"] == "servers"]
    assert servers["choices"] == [["shop", "shop"]]  # a server without a tool that is on has nothing to give
    assert "at least one" in bench.ask("add", name="helpers", what="tools", tools=[], after="talk").json()["error"]
    bench.do("add", name="helpers", what="tools", tools=["calculator"], servers=["shop"], after="talk")
    nodes = {n["id"]: n for n in bench.picture()["graph"]["nodes"]}
    assert [t["name"] for t in nodes["helpers"]["tools"]] == ["calculator", "shop_look"]
    done = dock.send("pair", "c", "hi")
    assert reply_of(done) == "found tea", done["status"]
    bench.do("change", "helpers", tools=[], servers=["shop"])
    assert 'HELPERS = [*mcp_tools("shop")]' in (directory / "graph.py").read_text()
    bench.do("change", "helpers", tools=["calculator"], servers=[])
    assert "HELPERS = [calculator]" in (directory / "graph.py").read_text()
