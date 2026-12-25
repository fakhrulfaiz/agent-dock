"""What a page gets over AG-UI when agent.yaml says so: fields of the state, details of tools, and tools that the page itself carries out."""

import json

import pytest

from dock.agents import load_agent
from helpers import reply_of, said, state_of, write_agent
from samples import ENVIRONMENTS, fake_programs, write_coding, write_python
from test_tools import ADK, CREWAI, MCP, OPENAI_AGENTS, PYDANTIC_AI, write
from test_ways import events, reply, user

GRAPH = """
import json
from typing import Annotated, TypedDict
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition
from dock_tools import mcp_tools

@tool
def find(what: str) -> str:
    "Finds something."
    return f"found {what}"

@tool
def private(what: str) -> str:
    "Nobody sees this."
    return "hidden"

class State(TypedDict):
    messages: Annotated[list, add_messages]
    plan: list[str]
    secret: str

def model(state):
    last = state["messages"][-1]
    answered = {m.tool_call_id for m in state["messages"] if m.type == "tool"}
    assert all(c["id"] in answered for m in state["messages"] if m.type == "ai" for c in m.tool_calls)  # as every provider demands
    if last.type == "tool":
        return {"messages": [AIMessage(" + ".join(m.content for m in state["messages"][-3:] if m.type == "tool"))], "plan": ["ask", "answer"]}
    calls = [line.split(" ", 1) for line in last.content.splitlines() if "{" in line]
    return {"messages": [AIMessage("", tool_calls=[{"name": n, "args": json.loads(a), "id": f"{last.id}{i}"} for i, (n, a) in enumerate(calls)])], "plan": ["ask"], "secret": "s3cret"}

builder = StateGraph(State)
builder.add_node("model", model)
builder.add_node("tools", ToolNode([find, private, *mcp_tools()]))
builder.add_edge(START, "model")
builder.add_conditional_edges("model", tools_condition)
builder.add_edge("tools", "model")
"""
SHOWS = "shows:\n  state: [plan]\n  tools: [find, shop_look]\n"
MAP = "page_tools:\n  show_map:\n    about: Shows a place on the map\n    takes: {place: text}\n"
ON_PAGE = [{"name": "show_map", "description": "", "parameters": {}}]


def graph(tmp_path, extra: str = SHOWS + MAP + MCP):
    return write_agent(tmp_path / "agents", "sample", GRAPH, extra)


def tools(found: list[dict]) -> list[tuple]:
    """(name, arguments, result) of each call."""
    calls = {e["toolCallId"]: [e["toolCallName"], None, None] for e in found if e["type"] == "TOOL_CALL_START"}
    for e in found:
        if e["type"] == "TOOL_CALL_ARGS":
            calls[e["toolCallId"]][1] = json.loads(e["delta"])
        elif e["type"] == "TOOL_CALL_RESULT":
            calls[e["toolCallId"]][2] = e["content"]
    return [tuple(call) for call in calls.values()]


def states(found: list[dict]) -> list[dict]:
    return [e["snapshot"] for e in found if e["type"] == "STATE_SNAPSHOT"]


def test_only_what_is_named_is_shown(server, tmp_path):
    graph(tmp_path)
    dock = server({"SHOP_KEY": "k"})
    found = events(dock, [user('find {"what": "tea"}\nprivate {"what": "x"}\nshop_look {"word": "cup"}')])
    assert found[-1]["type"] == "RUN_FINISHED", found[-1]
    assert states(found) == [{"plan": ["ask"]}, {"plan": ["ask", "answer"]}]
    calls = dict((name, (given, result)) for name, given, result in tools(found))
    assert set(calls) == {"find", "shop_look"} and calls["find"] == ({"what": "tea"}, "found tea") and calls["shop_look"][0] == {"word": "cup"} and "cup" in calls["shop_look"][1]
    assert "s3cret" not in json.dumps(found) and "private" not in json.dumps(found)
    order = [e["type"] for e in found]
    assert order.index("TOOL_CALL_RESULT") < order.index("TEXT_MESSAGE_START")
    assert "gave" not in json.dumps(dock.http.get("/agents/sample/conversations/t").json())  # shown, but not kept


OWN = {
    "adk": ADK.replace("import json\n", "import json\n\ndef find(what: str, tool_context) -> str:\n    tool_context.state['plan'] = ['find ' + what]\n    return f'found {what}'\n").replace(
        'model=Fake(model="fake"))', 'model=Fake(model="fake"), tools=[find])'),
    "crewai": CREWAI.replace("class Fake", 'from crewai.tools import tool\n\n@tool("find")\ndef find(what: str) -> str:\n    "Finds something."\n    return f"found {what}"\n\nclass Fake').replace(
        'llm=Fake(model="fake"))', 'llm=Fake(model="fake"), tools=[find])'),
    "pydantic-ai": PYDANTIC_AI.replace('return Agent(FunctionModel(stream_function=answer), name="Work")', """agent = Agent(FunctionModel(stream_function=answer), name="Work")
    @agent.tool_plain
    def find(what: str) -> str:
        return f"found {what}"
    return agent"""),
    "openai-agents": OPENAI_AGENTS.replace("from agents import Agent, Model", "from agents import Agent, Model, function_tool").replace("def build", """@function_tool
def find(what: str) -> str:
    return f"found {what}"

def build""").replace("model=Fake()", "model=Fake(), tools=[find]"),
    "python": """
def run(message, context):
    context.show("plan", ["find tea"])
    context.show("secret", "s3cret")
    context.used("find", {"what": "tea"}, "found tea")
    context.used("private", {}, "hidden")
    return "found tea"
""",
}


@pytest.mark.parametrize("kind", OWN)
def test_every_kind_shows_its_own_tools(server, tmp_path, request, kind):
    if fixture := ENVIRONMENTS.get(kind):
        request.getfixturevalue(fixture)
    keeps_state = kind in ("adk", "python")
    directory = write(kind, tmp_path / "agents", OWN[kind])
    with (directory / "agent.yaml").open("a", encoding="utf-8") as about:
        about.write(SHOWS if keeps_state else "shows:\n  tools: [find]\n")
    dock = server({"SHOP_KEY": "k"})
    found = events(dock, [user('find {"what": "tea"}')])
    assert found[-1]["type"] == "RUN_FINISHED", found[-1]
    assert tools(found) == [("find", {"what": "tea"}, "found tea")] and "s3cret" not in json.dumps(found)
    assert states(found) == ([{"plan": ["find tea"]}] if keeps_state else [])


def test_the_page_changes_the_state(server, tmp_path):
    code = GRAPH.replace("    secret: str", "    secret: str\n    days: int\n    places: Annotated[list[str], operator.add]").replace("import json\n", "import json\nimport operator\n", 1)
    code = code.replace('    last = state["messages"][-1]\n', """    last = state["messages"][-1]
    if last.content == "ask":
        return {"messages": [AIMessage(interrupt("How?") + f" for {state['days']}")]}
    if last.content == "plan":
        return {"messages": [AIMessage(f"{state.get('days')} days in {state.get('places')}")], "places": ["Ipoh"]}
""").replace("from langgraph.prebuilt", "from langgraph.types import interrupt\nfrom langgraph.prebuilt")
    write_agent(tmp_path / "agents", "sample", code, "page_state:\n  days: whole number\n  places: list\n")
    dock = server()
    first = events(dock, [user("plan")], state={"days": 3, "places": ["Penang"], "secret": "mine"})
    assert reply(first) == "3 days in ['Penang']" and states(first)[-1] == {"days": 3, "places": ["Penang", "Ipoh"]}
    # It sends back what it was shown. Only what is different changes, and a list is not added to itself.
    again = events(dock, [user("plan", "m2")], state={"days": 5, "places": ["Penang", "Ipoh"]})
    assert reply(again) == "5 days in ['Penang', 'Ipoh']"
    wrong = events(dock, [user("plan", "m3")], state={"days": "many"})
    assert wrong[-1] == {**wrong[-1], "type": "RUN_ERROR", "message": "The page sent a value that does not fit: days must be a whole number"}
    asked = events(dock, [user("ask", "m4")], state={})[-1]["outcome"]["interrupts"][0]
    answered = events(dock, resume=[{"interruptId": asked["id"], "status": "resolved", "payload": "Slowly"}], state={"days": 7})
    assert reply(answered) == "Slowly for 7"


@pytest.mark.parametrize("kind", ["adk", "python"])
def test_other_kinds_get_the_state_of_the_page(server, tmp_path, request, kind):
    if fixture := ENVIRONMENTS.get(kind):
        request.getfixturevalue(fixture)
    code = {"python": "def run(message, context):\n    context.show('plan', 'x')\n    return f'{context.page}'\n",
            "adk": ADK.replace("import json\n", "import json\n\ndef find(what: str, tool_context) -> str:\n    return f\"{tool_context.state['days']} days\"\n").replace('model=Fake(model="fake"))', 'model=Fake(model="fake"), tools=[find])')}[kind]
    directory = write(kind, tmp_path / "agents", code)
    with (directory / "agent.yaml").open("a", encoding="utf-8") as about:
        about.write("shows:\n  tools: [find]\npage_state:\n  days: whole number\n")
    dock = server({"SHOP_KEY": "k"})
    found = events(dock, [user('find {"what": "tea"}')], state={"days": 4})
    assert found[-1]["type"] == "RUN_FINISHED", found[-1]
    if kind == "adk":
        assert tools(found) == [("find", {"what": "tea"}, "4 days")] and states(found)[0] == {"days": 4}
    else:
        assert reply(found) == "{'days': 4}"


THINKS = {
    "langgraph": GRAPH.replace('    last = state["messages"][-1]\n', '    return {"messages": [AIMessage([{"type": "thinking", "thinking": "Hm, tea"}, {"type": "text", "text": "Green"}])]}\n    last = 0\n'),
    "adk": ADK.replace("        last = request", """        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text="Hm, tea", thought=True)]), partial=True)
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text="Hm, tea", thought=True), types.Part(text="Green")]))
        return
        last = request"""),
    "pydantic-ai": PYDANTIC_AI.replace("DeltaToolCall,", "DeltaThinkingPart, DeltaToolCall,").replace("    last = messages", "    yield {0: DeltaThinkingPart(content='Hm, ')}\n    yield {0: DeltaThinkingPart(content='tea')}\n    yield 'Green'\n    return\n    last = messages"),
    "crewai": CREWAI.replace("        text = messages if", """        from crewai.events import crewai_event_bus
        from crewai.events.types.llm_events import LLMThinkingChunkEvent
        crewai_event_bus.emit(self, LLMThinkingChunkEvent(chunk="Hm, tea", call_id="c"))
        return "Thought: done\\nFinal Answer: Green"
        text = messages if"""),
    "python": "def run(message, context):\n    context.think('Hm, ')\n    context.think('tea')\n    yield 'Green'\n",
}


@pytest.mark.parametrize("kind", THINKS)
def test_what_the_model_thinks_leaves_only_when_it_is_named(server, tmp_path, request, kind):
    if fixture := ENVIRONMENTS.get(kind):
        request.getfixturevalue(fixture)
    if kind == "langgraph":
        directory = write_agent(tmp_path / "agents", "sample", THINKS[kind], "")
    else:
        directory = write(kind, tmp_path / "agents", THINKS[kind])
    dock = server({"SHOP_KEY": "k"})
    about = directory / "agent.yaml"
    before = events(dock, [user("hi")])
    assert reply(before) == "Green" and "Hm" not in json.dumps(before)
    about.write_text(about.read_text(encoding="utf-8") + "shows:\n  reasoning: true\n", encoding="utf-8")
    dock.http.get("/agents")
    found = events(dock, [user("hi", "m2")])
    assert [e["type"] for e in found if "REASONING" in e["type"] and "CONTENT" not in e["type"]] == ["REASONING_START", "REASONING_MESSAGE_START", "REASONING_MESSAGE_END", "REASONING_END"]
    assert "".join(e["delta"] for e in found if e["type"] == "REASONING_MESSAGE_CONTENT") == "Hm, tea" and reply(found) == "Green"


def test_the_page_carries_out_a_tool(server, tmp_path):
    graph(tmp_path)
    dock = server({"SHOP_KEY": "k"})
    ask = user('show_map {"place": "Penang"}\nshow_map {"place": "Ipoh"}')
    first = events(dock, [ask], tools=ON_PAGE)
    [(name, given, result)] = tools(first)
    assert (name, given, result) == ("show_map", {"place": "Penang"}, None)
    call = next(e["toolCallId"] for e in first if e["type"] == "TOOL_CALL_START")
    assert first[-1]["outcome"] == {"type": "success", "pendingToolCallIds": [call]}
    answer = {"id": "a1", "role": "tool", "toolCallId": call, "content": "shown: Penang"}
    second = events(dock, [ask, answer], run="r2", tools=ON_PAGE)
    [other] = second[-1]["outcome"]["pendingToolCallIds"]
    assert tools(second) == [("show_map", {"place": "Ipoh"}, None)] and other != call
    failed = {"id": "a2", "role": "tool", "toolCallId": other, "content": "", "error": "no such place"}
    third = events(dock, [ask, answer, failed], run="r3", tools=ON_PAGE)
    assert reply(third) == "shown: Penang + Error: no such place" and third[-1]["outcome"] == {"type": "success"}
    assert reply(events(dock, [ask, answer, failed], run="r4", tools=ON_PAGE)) == reply(third)  # the same again runs nothing

    # A page that writes on instead of answering gives the tool up.
    events(dock, [ask], thread="u", tools=ON_PAGE)
    assert reply(events(dock, [ask, user('find {"what": "tea"}', "m2")], thread="u", tools=ON_PAGE)) == "found tea"


def test_without_a_page_that_has_the_tool_the_agent_is_told(server, tmp_path):
    graph(tmp_path)
    dock = server({"SHOP_KEY": "k"})
    message = 'show_map {"place": "Penang"}'
    assert "Error: This works only on a web page" in reply_of(dock.send("sample", "c", message))
    assert "Error: The page has no tool show_map" in reply(events(dock, [user(message)], tools=[]))


def test_a_coding_agent_uses_the_page_too(server, tmp_path):
    write_coding(tmp_path / "agents", "sample", MAP + "shows:\n  reasoning: true\n")
    dock = server(fake_programs(tmp_path / "bin", "opencode"))
    first = events(dock, [user('show_map {"place": "Penang"}')], tools=ON_PAGE)
    assert tools(first) == [("show_map", {"place": "Penang"}, None)], first[-1]
    [call] = first[-1]["outcome"]["pendingToolCallIds"]
    assert "shown" in reply(events(dock, [{"id": "a", "role": "tool", "toolCallId": call, "content": "shown"}], run="r2", tools=ON_PAGE))
    thinks = events(dock, [user("think", "m2")], "other")
    assert reply(thinks) == "Green" and [e["delta"] for e in thinks if e["type"] == "REASONING_MESSAGE_CONTENT"] == ["Hm, tea"]


def test_what_the_page_says_about_itself(server, tmp_path):
    folder = write_python(tmp_path / "agents")
    (folder / "agent.py").write_text("def run(message, context):\n    return message\n", encoding="utf-8")
    dock = server()
    about = [{"description": "The open order", "value": "42"}, {"description": "Empty", "value": ""}]
    assert reply(events(dock, [user("Where is it?")], context=about)) == "Where is it?\n\nThe page shows:\n- The open order: 42"


@pytest.mark.parametrize("extra, problem", [
    ("shows: [plan]\n", "shows in agent.yaml can have state, tools and reasoning"),
    ("page_state: [days]\n", "page_state in agent.yaml must name its fields, such as amount: number"),
    ("shows:\n  state: plan\n", "state under shows in agent.yaml must be a list of names"),
    ("page_tools: [show_map]\n", "page_tools in agent.yaml must be a list of tools by name"),
    ("page_tools:\n  Show map: {about: x}\n", "The name of a tool of the page has only letters, numbers, - and _"),
    ("page_tools:\n  map: {}\n", "The page tool map needs about, which tells the model when to use it"),
    ("page_tools:\n  map: {about: x, where: y}\n", "The page tool map has the unknown setting 'where'"),
])
def test_wrong_settings_are_explained(tmp_path, extra, problem):
    folder = write_python(tmp_path)
    with (folder / "agent.yaml").open("a", encoding="utf-8") as about:
        about.write(extra)
    assert load_agent(tmp_path, "sample").problem == problem


def test_a_field_that_is_not_there(server, tmp_path):
    write_agent(tmp_path / "agents", "sample", GRAPH, "shows:\n  state: [plann]\n")
    failed = server().send("sample", "c", "hi")
    assert state_of(failed) == "FAILED" and said(failed) == "shows in agent.yaml names 'plann', but the graph's state has no such field"


def test_they_are_set_on_the_page(server, tmp_path):
    folder = write_python(tmp_path / "agents")
    dock = server({"DOCK_EDIT": "1"})

    def save(**values):
        version = dock.http.get("/agents/sample/files/agent.yaml").json()["version"]
        return dock.http.put("/agents/sample/settings", json={"version": version, "values": values})

    shows = {"state": ["plan"], "tools": ["search"], "reasoning": True}
    tools = {"show_map": {"about": "Shows a place", "takes": {"place": "text"}}, "beep": {"about": "Makes a sound"}}
    assert save(shows=shows, page_tools=tools, page_state={"days": "whole number"}).status_code == 200
    inside = dock.http.get("/agents/sample/inside").json()
    assert inside["shows"] == shows and [(one["name"], one["kind"]) for one in inside["page_state"]["fields"]] == [("days", "whole number")]
    assert [(t["name"], t["about"], [f["name"] for f in t["fields"]], t["schema"]) for t in inside["page_tools"]] == [
        ("show_map", "Shows a place", ["place"], None), ("beep", "Makes a sound", [], None)]
    for wrong, problem in (({"shows": {"state": "plan"}}, "must be a list of names"), ({"page_tools": {"a b": {"about": "x"}}}, "has only letters")):
        answer = save(**wrong)
        assert answer.status_code == 400 and problem in answer.json()["error"]
    assert save(shows={}, page_tools={}).status_code == 200
    text = (folder / "agent.yaml").read_text(encoding="utf-8")
    assert "shows" not in text and "page_tools" not in text
