"""Changes on the picture: the code they write has to load and run, and what is not clear is left alone."""

import json
import shutil
import sys
from pathlib import Path

import pytest
from helpers import EXAMPLES, link, reply_of, said, state_of, write_agent, write_crew

from dock import files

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
ASKS = """
from typing import TypedDict
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

class State(TypedDict):
    text: str
    note: str

def first(state):
    return {}

def ask(state):
    return {"text": interrupt("Which one?")}

builder = StateGraph(State)
builder.add_node("first", first)
builder.add_node("ask", ask)
builder.add_edge(START, "first")
builder.add_edge("first", "ask")
builder.add_edge("ask", END)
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
        assert inside["ok"], inside["problem"]
        return inside

    def graph(self):
        graph = self.picture()["graph"]
        return {n["id"] for n in graph["nodes"]} - {"__start__", "__end__"}, {f'{e["from"]} → {e["to"]}' for e in graph["edges"]}


def copy(agents, name):
    shutil.copytree(EXAMPLES / name, agents / name, ignore=shutil.ignore_patterns(".venv", "__pycache__"))
    link(agents / name / ".venv", EXAMPLES / name / ".venv")


def test_a_change_that_leaves_conversations_behind_says_so(server, tmp_path):
    write_agent(tmp_path / "agents", "one", ASKS, "input: text\noutput: text\n")
    dock = server({"DOCK_EDIT": "1"})
    bench, words = Bench(dock, "one"), "2 conversations wait for an answer in this node, and may not go on after this change. Answer them first."
    for conversation in "ab":
        assert state_of(dock.send("one", conversation, "hi")) == "INPUT_REQUIRED"
    assert words in bench.ask("remove", "ask").json()["note"]
    assert "2 conversations wait for an answer, and" in bench.ask("remove_field", "state:note").json()["note"]
    assert "wait" not in bench.ask("remove", "first").json()["note"] and "wait" not in bench.ask("add", name="more", what="function", after="first").json()["note"]
    for conversation in "ab":
        assert reply_of(dock.send("one", conversation, "this")) == "this"
    assert "wait" not in bench.ask("remove", "ask").json()["note"]


def test_a_change_elsewhere_that_leaves_conversations_behind_says_so_too(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", ASKS, "input: text\noutput: text\n")
    dock = server({"DOCK_EDIT": "1"})
    warnings = lambda: " ".join(dock.http.get("/agents/one/inside").json()["warnings"])  # noqa: E731
    assert state_of(dock.send("one", "a", "hi")) == "INPUT_REQUIRED"
    assert warnings() == ""
    code = (folder / "graph.py").read_text(encoding="utf-8")
    other = code.replace('"ask"', '"question"')
    assert other != code
    (folder / "graph.py").write_text(other, encoding="utf-8")
    assert warnings() == "1 conversation waits for an answer in ask, which is gone, so it may not go on. Bring that step back, for example with an earlier version, or start again."
    (folder / "graph.py").write_text(code, encoding="utf-8")
    assert warnings() == ""

    # A coding agent changed it in its copy: this is said before it is saved.
    copy = tmp_path / "state/ask/one/work"
    shutil.copytree(folder, copy, ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "state/ask-state").mkdir()
    assert dock.http.post("/agents/one/ask/check", json={}).json()["warnings"] == []
    (copy / "graph.py").write_text(other, encoding="utf-8")
    assert "1 conversation waits for an answer in ask, which is gone" in dock.http.post("/agents/one/ask/check", json={}).json()["warnings"][0]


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


def test_a_person_decides_or_is_asked(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", GRAPH, "input: text\noutput: text\n")
    write_agent(tmp_path / "agents", "chat", CHAT)
    (tmp_path / "agents/chat/langchain_fake.py").write_text(MODEL, encoding="utf-8")
    dock = server({"DOCK_EDIT": "1"})
    bench = Bench(dock, "one")
    ways = [{"name": "Yes", "to": "end"}, {"name": "Louder", "to": "shout"}]
    bench.do("router_between", "shout → end", name="approve", how="person", question='Send "it"?', shows="text", ways=ways, otherwise="__end__", rounds="2")
    asked = dock.send("one", "a", "hi")
    assert said(asked) == asked["metadata"]["ask"]["text"] == 'Send "it"?\n\nHI' and [c["name"] for c in asked["metadata"]["ask"]["choices"]] == ["Yes", "Louder"], asked
    assert reply_of(dock.send("one", "a", "yes")) == "HI!"
    dock.send("one", "b", "hi")
    assert reply_of(dock.send("one", "b", "maybe")) == "HI"  # what is no clear yes is none
    bench.do("between", "shout → approve", name="which", what="ask", question="Which city?", writes="text")
    assert said(dock.send("one", "c", "hi")) == "Which city?"
    assert dock.send("one", "c", "Oslo")["metadata"]["ask"]["choices"] and reply_of(dock.send("one", "c", "yes")) == "Oslo!"

    bench = Bench(dock, "chat")
    bench.do("between", "__start__ → talk", name="which", what="ask", question="Which city?")
    assert said(dock.send("chat", "a", "hi")) == "Which city?" and reply_of(dock.send("chat", "a", "Oslo")) == "said 2"


CHOICE = GRAPH.replace("def end(", """async def slow(state):
    import asyncio, pathlib
    tries = pathlib.Path("tries")
    tries.write_text(tries.read_text() + "x" if tries.exists() else "x")
    if len(tries.read_text()) < 3:
        raise ConnectionError("lost")
    await asyncio.sleep(5 if "WAIT" in state["text"] else 0)
    return {}

def pick(state):
    return "long" if len(state["text"]) > 3 else "short"

def end(""").replace('builder.add_edge("shout", "end")', """builder.add_node("slow", slow)
builder.add_edge("slow", END)
builder.add_conditional_edges("shout", pick, {
    "long": "slow",  # it takes a while
    "short": "end",
})""")


def test_ways_retries_and_time(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", CHOICE, "input: text\noutput: text\n")
    dock = server({"DOCK_EDIT": "1"})
    bench = Bench(dock, "one")
    assert state_of(dock.send("one", "a", "banana")) == "FAILED"
    (folder / "tries").unlink()
    bench.do("limits", "slow", tries="3", seconds="1")
    assert "RetryPolicy(max_attempts=3), timeout=1" in (folder / "graph.py").read_text(encoding="utf-8")
    assert reply_of(dock.send("one", "b", "banana")) == "BANANA"
    assert state_of(dock.send("one", "c", "wait a bit")) == "FAILED"
    bench.do("limits", "slow", tries="1", seconds="")
    assert "RetryPolicy(" not in (folder / "graph.py").read_text(encoding="utf-8")
    assert "seconds" not in [f["name"] for a in dock.http.get(bench.url).json()["nodes"]["shout"] if a["id"] == "limits" for f in a["fields"]]  # it is not async

    bench.do("map", "shout", to_0="end", to_1="slow")
    assert reply_of(dock.send("one", "d", "banana")) == "BANANA!" and "# it takes a while" in (folder / "graph.py").read_text(encoding="utf-8")
    bench.do("between", "shout → end", name="more", what="function", code='def more(state):\n    return {"text": state["text"] + "?"}')
    assert reply_of(dock.send("one", "e", "banana")) == "BANANA?!"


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


NOTES = """
from typing import TypedDict
from langgraph.graph import END, START, StateGraph

class State(TypedDict):
    text: str
    # What was found.
    notes: str

def look(state: State):
    return {"notes": state["text"].upper()}

def reply(state: State):
    return {"text": f"{state['notes']} {state.get('notes')}"}

builder = StateGraph(State)
builder.add_node("look", look)
builder.add_node("reply", reply)
builder.add_edge(START, "look")
builder.add_edge("look", "reply")
builder.add_edge("reply", END)
"""


def test_the_state_of_a_graph(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", GRAPH)
    dock = server({"DOCK_EDIT": "1"})
    bench = Bench(dock, "one")
    state = lambda: {f["name"]: f for f in dock.http.get(bench.url).json()["state"]["fields"]}
    assert state() == {"text": {"at": "state:text", "name": "text", "type": "Text", "note": "Your message, and the reply",
                                "reads": ["shout", "end"], "writes": ["shout", "end"], "prompt": "{text}", "code": 'state["text"]'}}
    # A second text: what gets the message and what is the reply stays as it was.
    changes = bench.do("add_field", "state:", name="city", kind="text")
    assert {c["path"] for c in changes} == {"graph.py", "agent.yaml"}
    assert reply_of(dock.send("one", "a", "hi")) == "HI!"
    for name, kind in (("tries", "whole"), ("price", "number"), ("sure", "yes"), ("found", "list"), ("log", "grows"), ("more", "data")):
        bench.do("add_field", "state:", name=name, kind=kind)
    assert [f["type"] for f in state().values()] == ["Text", "Text", "Whole number", "Number", "Yes or no", "List", "List that grows", "Data"]
    code = 'def note(state):\n    return {"log": [state.get("city", "no city")], "city": "Ipoh"}'
    bench.do("between", "__start__ → shout", name="note", what="function", code=code)
    bench.do("between", "end → __end__", name="tell", what="function", code='def tell(state):\n    return {"log": ["x"], "text": str(state["log"])}')
    assert reply_of(dock.send("one", "b", "hi")) == "['no city']" and state()["log"]["writes"] == ["note", "tell"]
    assert reply_of(dock.send("one", "b", "hi")) == "['no city', 'x', 'Ipoh']"
    for action, at, values, words in (
        ("add_field", "state:", {"name": "city", "kind": "text"}, "already"),
        ("add_field", "state:", {"name": "shout", "kind": "text"}, "node"),
        ("add_field", "state:", {"name": "messages", "kind": "text"}, "messages"),
        ("add_field", "state:", {"name": "two words", "kind": "text"}, "letters"),
        ("remove_field", "state:city", {}, "note"),
        ("remove_field", "state:text", {}, "cannot be changed here"),
        ("between", "end → tell", {"name": "city", "what": "function"}, "state"),
    ):
        refused = bench.ask(action, at, **values)
        assert refused.status_code in (400, 422) and words in refused.json()["error"], refused.text
    bench.do("remove_field", "state:price")
    bench.do("change_field", "state:tries", name="tries", kind="number")
    assert "price" not in state() and state()["tries"]["type"] == "Number"
    assert "price" not in (folder / "graph.py").read_text(encoding="utf-8") and bench.picture()


def test_a_field_gets_another_name(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", NOTES, "input: text\noutput: text\n")
    dock = server({"DOCK_EDIT": "1"})
    bench = Bench(dock, "one")
    bench.do("change_field", "state:notes", name="facts", kind="text")
    bench.do("change_field", "state:text", name="talk")
    code = (folder / "graph.py").read_text(encoding="utf-8")
    assert """f"{state['facts']} {state.get('facts')}\"""" in code  # older Pythons take no other quotes there
    assert "notes" not in code and "# What was found." in code and "input: talk" in (folder / "agent.yaml").read_text(encoding="utf-8")
    assert reply_of(dock.send("one", "a", "hi")) == "HI HI"
    # Somewhere else in the code the same word stands for who knows what.
    (folder / "graph.py").write_text(code + '\nNAMES = ["facts"]\n', encoding="utf-8")
    refused = bench.ask("change_field", "state:facts", name="found", kind="text")
    assert refused.status_code == 422 and f"Line {len(code.splitlines()) + 2} of graph.py" in refused.json()["error"]


def test_state_that_is_not_a_typed_dict(server, tmp_path):
    agents = tmp_path / "agents"
    (write_agent(agents, "chat", CHAT) / "langchain_fake.py").write_text(MODEL, encoding="utf-8")
    for name, head, base in (("model", "from pydantic import BaseModel", "(BaseModel)"), ("data", "from dataclasses import dataclass", "")):
        own = GRAPH.replace("from typing import TypedDict", head).replace("(TypedDict)", base).replace('state["text"]', "state.text")
        write_agent(agents, name, own.replace("class State", "@dataclass\nclass State") if name == "data" else own)
    write_agent(agents, "plain", GRAPH.replace("StateGraph(State)", "StateGraph(dict)"), "input: text\noutput: text\n")
    dock = server({"DOCK_EDIT": "1"})
    for name, says in (("chat", "said 1"), ("model", "HI!"), ("data", "HI!")):
        bench = Bench(dock, name)
        for kind in ("text", "grows", "data"):
            bench.do("add_field", "state:", name=f"my_{kind}", kind=kind)
        assert reply_of(dock.send(name, "a", "hi")) == says
        if name != "chat":
            assert dock.http.get(bench.url).json()["state"]["fields"][0]["reads"] == ["shout", "end"]
            bench.do("change_field", "state:text", name="words")
            assert reply_of(dock.send(name, "b", "hi")) == says
    assert dock.http.get("/agents/plain/edits").json()["state"] is None


def test_a_state_in_a_file_of_its_own(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", NOTES.replace("class State(TypedDict):\n    text: str\n    # What was found.\n    notes: str\n", "from shared import State, look\n")
                         .replace('def look(state: State):\n    return {"notes": state["text"].upper()}\n', ""), "input: text\noutput: text\n")
    (folder / "shared.py").write_text('from typing import TypedDict\n\n\nclass State(TypedDict):\n    text: str\n    notes: str\n\n\ndef look(state):\n    return {"notes": state["text"].upper()}\n', encoding="utf-8")
    (folder / "langchain_fake.py").write_text(MODEL, encoding="utf-8")
    dock = server({"DOCK_EDIT": "1"})
    bench = Bench(dock, "one")
    bench.do("add_field", "state:", name="city", kind="text")
    assert {c["path"] for c in bench.do("change_field", "state:notes", name="facts", kind="text")} == {"graph.py", "shared.py"}
    assert reply_of(dock.send("one", "a", "hi")) == "HI HI"
    graph = folder / "graph.py"
    text = graph.read_text(encoding="utf-8").replace("builder = StateGraph", 'from langchain_fake import ChatFake\nMODEL = ChatFake(model="fake")\nbuilder = StateGraph')
    graph.write_text(text, encoding="utf-8")
    bench.do("between", "reply → __end__", name="advise", what="model", prompt="Help", reads="city", writes="text")
    assert reply_of(dock.send("one", "b", "hi")) == "Money."  # nobody filled in the city
    bench.do("remove", "advise")
    bench.do("remove_field", "state:city")
    assert "city" not in (folder / "shared.py").read_text(encoding="utf-8")


BUILT = GRAPH.partition("builder =")
BUILT = f"{BUILT[0]}\ndef build(name=None):\n    \"\"\"The graph.\"\"\"\n" + "".join(f"    {line}\n" for line in (BUILT[1] + BUILT[2]).strip().split("\n")) + "\n    # Compiled elsewhere.\n    return builder\n"


def test_a_graph_that_a_function_in_another_file_makes(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", "from parts.made import build\n\nbuilder = build().compile()\n", "input: text\noutput: text\n")
    (folder / "parts").mkdir()
    (folder / "parts/__init__.py").write_text("", encoding="utf-8")
    (folder / "parts/made.py").write_text(BUILT, encoding="utf-8", newline="\n")
    dock = server({"DOCK_EDIT": "1"})
    bench = Bench(dock, "one")
    assert dock.http.get(bench.url).json()["file"] == "parts/made.py"
    [change] = bench.do("between", "shout → end", name="check", what="function")
    assert change["path"] == "parts/made.py" and '    builder.add_node("check", check)\n' in change["after"]
    nodes, lines = bench.graph()
    assert nodes == {"shout", "check", "end"} and {"shout → check", "check → end"} <= lines
    assert reply_of(dock.send("one", "c", "hi")) == "HI!"
    bench.do("rename", "check", name="look")
    bench.do("remove", "look")
    assert (folder / "parts/made.py").read_text(encoding="utf-8").strip() == BUILT.strip()
    bench.do("between", "shout → end", name="check", what="function")
    ways = [{"name": "again", "to": "check", "test": "contains", "text": "nothing"}]
    bench.do("router_between", "check → end", name="choose", how="rule", reads="text", ways=ways, otherwise="end", rounds="2")
    bench.do("ways", "choose", ways=ways, otherwise="end", rounds="4")
    assert "check → choose" in bench.graph()[1] and reply_of(dock.send("one", "d", "hi")) == "HI!"
    bench.do("remove", "choose")
    assert "choose" not in (folder / "parts/made.py").read_text(encoding="utf-8").lower() and bench.graph()[0] == {"shout", "check", "end"}


def test_a_graph_that_is_compiled_under_another_name(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", GRAPH.replace("builder", "made") + "\nbuilder = made.compile()\n", "input: text\noutput: text\n")
    dock = server({"DOCK_EDIT": "1"})
    Bench(dock, "one").do("remove", "shout")
    assert reply_of(dock.send("one", "c", "hi")) == "hi!" and "made.compile()" in (folder / "graph.py").read_text(encoding="utf-8")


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
    # It gets the results of all tasks before it until some are chosen.
    now = fields_of(bench, f"task-{count[1]}", "change_task")["context"]
    assert now["value"] == [one for one, _ in now["choices"]] and len(now["value"]) == count[1]
    bench.do("change_task", f"task-{count[1]}", context=now["value"][:1])
    assert fields_of(bench, f"task-{count[1]}", "change_task")["context"]["value"] == now["value"][:1]
    bench.do("change_task", f"task-{count[1]}", context=[])
    assert fields_of(bench, f"task-{count[1]}", "change_task")["context"]["value"] == []
    assert [f["prompt"] for f in offered_state(bench)] == ["{topic}"]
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
    bench.do("helper", "translator", name="checker", instruction="Check it", description="Checks facts", tools=[])
    tools = next(n for n in bench.picture()["graph"]["nodes"] if n["id"] == "translator tools")["tools"]
    assert "checker" in [t["name"] for t in tools] and bench.ask("helper", "translator", name="checker", instruction="x", description="y").status_code == 400


def offered_state(bench):
    return bench.http.get(bench.url).json()["state"]["fields"]


def fields_of(bench, node, action):
    offered = bench.http.get(bench.url).json()
    return {f["name"]: f for one in (offered["nodes"][node] if node else offered["board"]) if one["id"] == action for f in one["fields"]}


FLOW = """
from google.adk.agents import LlmAgent, SequentialAgent
from google.adk.models import BaseLlm, LlmResponse
from google.genai import types

class Fake(BaseLlm):
    async def generate_content_async(self, request, stream=False):
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=f"<{request.config.system_instruction}>")]))

def build():
    flow = SequentialAgent(name="flow", sub_agents=[writer, checker])
    return flow

writer = LlmAgent(name="writer", model=Fake(model="fake"), instruction="Write")
checker = LlmAgent(name="checker", model=Fake(model="fake"), instruction="Check")
"""


def test_agents_of_adk_keep_answers_and_move(adk_environment, server, tmp_path):
    from samples import write_with
    # In one function, as the page reads them; `helper` is made below the flow that is going to use it.
    code = FLOW.replace("def build():\n", "def build():\n    writer = LlmAgent(name=\"writer\", model=Fake(model=\"fake\"), instruction=\"Write\")\n    checker = LlmAgent(name=\"checker\", model=Fake(model=\"fake\"), instruction=\"Check\")\n").split("\nwriter = ")[0] + "\n"
    write_with(tmp_path / "agents", "one", code, "language-desk", "adk")
    dock = server({"DOCK_EDIT": "1"})
    bench = Bench(dock, "one")
    assert bench.http.get(bench.url).json()["state"] is None
    bench.do("change", "writer", instruction="Write", description="", output_key="draft", include_contents="default", tools=[])
    [kept] = bench.http.get(bench.url).json()["state"]["fields"]
    assert (kept["name"], kept["prompt"], kept["writes"]) == ("draft", "{draft?}", ["writer"])
    bench.do("change", "checker", instruction="Check {draft?}", description="", output_key="", include_contents="none", tools=[])
    said = reply_of(dock.send("one", "a", "hi"))
    assert "Check <" in said and "Write" in said, said  # what the first one answered is in what the second one is told
    # Another name reaches those who use it, and it does not go while they do.
    bench.do("change", "writer", output_key="text")
    assert fields_of(bench, "checker", "change")["instruction"]["value"] == "Check {text?}"
    assert "checker still uses" in bench.ask("change", "writer", output_key="").json()["error"]
    assert "checker still uses" in bench.ask("remove", "writer").json()["error"]

    bench.do("add", name="looker", instruction="Look", description="", output_key="", under="writer → after")
    assert {"writer → looker", "looker → checker"} <= bench.graph()[1]
    assert fields_of(bench, "looker", "lines")["from"]["value"] == "writer → after"
    bench.do("lines", "looker", **{"from": "flow → first"})
    assert {"__start__ → looker", "looker → writer"} <= bench.graph()[1]
    bench.do("lines", "looker", **{"from": "writer"})  # now writer hands over to it
    assert {"writer → looker", "writer → checker", "__start__ → writer"} <= bench.graph()[1]
    assert dock.send("one", "b", "hi")["status"]["state"].endswith("COMPLETED")


def test_the_agent_of_pydantic_ai(pydantic_ai_environment, server, tmp_path):
    copy(tmp_path / "agents", "reminders")
    bench = Bench(server({"DOCK_EDIT": "1", "DEEPSEEK_API_KEY": "k"}), "reminders")
    bench.do("change", "keeper", instructions="Be brief", tools=["current_time"])
    nodes = {n["id"]: n for n in bench.picture()["graph"]["nodes"]}
    assert nodes["keeper"]["prompts"][0]["text"] == "Be brief"
    assert [t["name"] for t in nodes["keeper tools"]["tools"]] == ["list_reminders", "add_reminder", "delete_reminder", "current_time"]


def test_agents_of_openai_agents(openai_agents_environment, server, tmp_path):
    copy(tmp_path / "agents", "help-desk")
    bench = Bench(server({"DOCK_EDIT": "1", "DEEPSEEK_API_KEY": "k"}), "help-desk")
    bench.do("add", name="poet", instructions="Write a poem", handoff_description="Writes poems", tools=["current_time"], under="front_desk")
    nodes, lines = bench.graph()
    assert {"poet", "poet tools"} <= nodes and "front_desk → poet" in lines
    bench.do("change", "orders", instructions="Look\nit up", handoff_description="Orders", tools=["calculator"])
    found = {n["id"]: n for n in bench.picture()["graph"]["nodes"]}
    assert found["orders"]["prompts"][0]["text"] == "Look\nit up" and [t["name"] for t in found["orders tools"]["tools"]] == ["find_order", "calculator"]
    bench.do("tool", code='def rhyme(word: str) -> str:\n    """Finds a rhyme."""\n    return word', file="words.py", owner="poet")
    tools = next(n for n in bench.picture()["graph"]["nodes"] if n["id"] == "poet tools")["tools"]
    assert [t["name"] for t in tools] == ["current_time", "rhyme"]
    # Who hands over to whom, also to one that is made further down in the code.
    assert fields_of(bench, "refunds", "lines")["from"]["value"] == ["front_desk"]
    bench.do("lines", "refunds", **{"from": ["front_desk", "orders"], "to": []})
    assert {"front_desk → refunds", "orders → refunds"} <= bench.graph()[1]
    bench.do("lines", "refunds", **{"from": ["orders"], "to": []})
    assert "Nobody would hand over to refunds" in bench.ask("lines", "orders", **{"from": ["front_desk"], "to": []}).json()["error"]
    bench.do("lines", "refunds", **{"from": ["front_desk"], "to": []})
    assert "orders → refunds" not in bench.graph()[1]
    bench.do("remove", "poet")
    assert bench.graph()[0] == {"front_desk", "orders", "orders tools", "refunds", "refunds tools"}
    bench.do("helper", "refunds", name="checker", instructions="Check it", handoff_description="Checks facts", tools=["calculator"])
    tools = next(n for n in bench.picture()["graph"]["nodes"] if n["id"] == "refunds tools")["tools"]
    assert "checker" in [t["name"] for t in tools]


CHECKED = """
from crewai import Agent, Crew, Task
from crewai.llms.base_llm import BaseLLM

class Fake(BaseLLM):
    def call(self, messages, *args, **kwargs):
        text = str(messages)
        if "guardrail" in text.lower() and "It names tea" in text:
            good = "green tea" in text
            return "Thought: done\\nFinal Answer: " + ('{"valid": true, "feedback": null}' if good else '{"valid": false, "feedback": "Name the drink"}')
        return "Thought: done\\nFinal Answer: " + ("green tea" if "Name the drink" in text else "a drink")

def build():
    worker = Agent(role="Work", goal="g", backstory="b", llm=Fake(model="fake"))
    first = Task(description="Do: {message}", expected_output="text", agent=worker)
    return Crew(agents=[worker], tasks=[first])
"""


def test_a_task_is_checked_and_done_again(crew_environment, server, tmp_path):
    write_crew(tmp_path / "agents", "one", CHECKED)
    dock = server({"DOCK_EDIT": "1"})
    assert reply_of(dock.send("one", "a", "hi")) == "a drink"
    Bench(dock, "one").do("change_task", "task-0", guardrail="It names tea")
    task = dock.send("one", "b", "hi")
    assert reply_of(task) == "green tea", task["status"]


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


def test_a_node_that_asks_another_agent(server, tmp_path):
    agents = tmp_path / "agents"
    folder = write_agent(agents, "one", GRAPH, "input: text\noutput: text\n")
    for name, extra in (("poet", ""), ("back", "agents: [one]\n"), ("sum", "takes: {a: number}\n")):
        (agents / name).mkdir()
        (agents / name / "agent.yaml").write_text(f"name: {name.title()}\nframework: python\nentry: agent:run\n{extra}", encoding="utf-8")
        (agents / name / "agent.py").write_text("def run(message, context):\n    return f'a poem about {message}'\n", encoding="utf-8")
    dock = server({"DOCK_EDIT": "1"})
    bench = Bench(dock, "one")
    [add] = [a for a in dock.http.get(bench.url).json()["board"] if a["id"] == "add"]
    [choice] = [f for f in add["fields"] if f["name"] == "agent"]
    assert choice["choices"] == [["poet", "Poet"]]  # not one that waits for this agent, and not one that takes an object
    changes = bench.do("between", "shout → end", name="rhyme", what="agent", agent="poet", reads="text", writes="text")
    assert {c["path"] for c in changes} == {"agent.yaml", "graph.py"}
    assert "agents: [poet]" in (folder / "agent.yaml").read_text(encoding="utf-8")
    assert reply_of(dock.send("one", "c", "hi")) == "a poem about HI!"


def test_a_picture_is_shown_and_nothing_else_by_that_way(tmp_path):
    root = tmp_path / "agent"
    (root / "ui").mkdir(parents=True)
    (root / "ui/a.png").write_bytes(b"\x89PNG" + b"0" * files.MAX_SIZE)
    (root / "big.txt").write_bytes(b"0" * (files.MAX_SIZE + 1))
    (root / ".env.png").write_text("KEY=1")
    (tmp_path / "out.png").write_text("outside")
    (root / "link.png").symlink_to(tmp_path / "out.png")
    assert [f["path"] for f in files.listing(root, pictures=files.MAX_PICTURE)] == ["ui/a.png"] and not files.listing(root)
    name, kind, data = files.picture(root, "ui/a.png")
    assert (name, kind, data[:4]) == ("a.png", "image/png", b"\x89PNG")
    for path, status in (("big.txt", 415), (".env.png", None), ("link.png", None), ("../out.png", None), ("none.png", 404)):
        with pytest.raises(files.FileProblem) as refused:
            files.picture(root, path)
        assert status in (None, refused.value.status), path


WAYS = """
from typing import Literal, TypedDict
from langgraph.graph import END, START, StateGraph

class State(TypedDict):
    text: str

def look(state):
    return {}

def way(state) -> Literal["short", "long"]:
    return "long" if len(state["text"]) > 3 else "short"

def listed(state):
    return "long" if len(state["text"]) > 5 else END

def short(state):
    return {"text": state["text"] + " short"}

def long(state):
    return {"text": state["text"] + " long"}

builder = StateGraph(State)
builder.add_node(look)
builder.add_node("short", short)
builder.add_node("long", long)
builder.add_edge(START, "look")
builder.add_conditional_edges("look", way)
builder.add_conditional_edges("short", listed, ["long", END])
builder.add_edge("long", END)
"""


def test_a_node_gets_another_name_and_a_copy(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", WAYS, "input: text\noutput: text\n")
    (folder / "tests.yaml").write_text("- message: hi\n  uses: [long]\n", encoding="utf-8")
    dock = server({"DOCK_EDIT": "1"})
    bench = Bench(dock, "one")
    assert bench.ask("rename", "long").status_code == 400 and bench.ask("rename", "long", name="short").status_code == 400
    note = bench.ask("rename", "long", name="tall").json()["note"]
    assert "A test names long" in note and "still names" in note  # what `listed` answers, which goes on to work
    bench.do("rename", "long", name="tall")
    bench.do("rename", "look", name="begin")
    nodes, lines = bench.graph()
    assert nodes == {"begin", "short", "tall"} and {"begin → tall", "begin → short", "short → tall", "tall → __end__"} <= lines
    assert reply_of(dock.send("one", "a", "hello")) == "hello long" and reply_of(dock.send("one", "b", "hi")) == "hi short long"

    bench.do("copy", "tall", name="taller", after="tall")
    assert {"tall → taller", "taller → __end__"} <= bench.graph()[1]
    assert reply_of(dock.send("one", "c", "hello")) == "hello long long"
    bench.do("code", "taller", code='def taller(state):\n    return {"text": state["text"] + " more"}\n')
    assert reply_of(dock.send("one", "d", "hello")) == "hello long more"


def test_a_copy_has_a_prompt_of_its_own_and_a_router_follows_a_name(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", CHAT)
    (folder / "langchain_fake.py").write_text(MODEL, encoding="utf-8")
    dock = server({"DOCK_EDIT": "1"})
    bench = Bench(dock, "one")
    bench.do("add", name="advise", what="model", prompt="Be kind.", after="talk")
    bench.do("copy", "advise", name="check", after="advise")
    bench.do("change", "check", prompt="Be strict.")
    code = (folder / "graph.py").read_text(encoding="utf-8")
    assert code.count('"Be kind."') == code.count('"Be strict."') == 1
    bench.do("router", name="choose", how="rule", after="check", reads="messages", rounds="5", otherwise="__end__", ways=[{"name": "again", "to": "advise", "text": "again", "test": "contains"}])
    bench.do("rename", "advise", name="help")
    nodes, lines = bench.graph()
    assert nodes == {"talk", "help", "check", "choose"} and {"talk → help", "help → check", "choose → help"} <= lines
    assert reply_of(dock.send("one", "a", "hi")) == "Money."
