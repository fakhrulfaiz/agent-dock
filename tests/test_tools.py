"""Tools of MCP servers: every kind of agent gets them, and a person is asked before those under `ask` run."""

import contextlib
import json
import os
import socket
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import httpx
import psutil
import pytest

from dock.servers import read
from helpers import TOKEN, reply_of, running, said, state_of, wait_until, write_agent, write_crew, write_with
from samples import fake_programs, write_coding, write_python

SHOP = Path(__file__).with_name("mcp_server.py")
MCP = f"""mcp:
  shop:
    command: [{json.dumps(sys.executable)}, {json.dumps(str(SHOP))}, stdio]
    env: [SHOP_KEY]
    tools: [look]
    ask: [order]
"""
# The message is "<tool> <JSON>"; the agent uses that tool and answers with what it said.
LANGGRAPH = """
import json
from typing import Annotated, TypedDict
from langchain_core.messages import AIMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition
from dock_tools import mcp_tools

TOOLS = [*mcp_tools("shop")]

class State(TypedDict):
    messages: Annotated[list, add_messages]

def model(state):
    last = state["messages"][-1]
    if last.type == "tool":
        return {"messages": [AIMessage(" + ".join(m.content for m in state["messages"] if m.type == "tool" and m.tool_call_id.startswith(last.tool_call_id[:-1])))]}
    calls = [line.split(" ", 1) for line in last.content.splitlines()]
    return {"messages": [AIMessage("", tool_calls=[{"name": n, "args": json.loads(a), "id": f"{last.id}{i}"} for i, (n, a) in enumerate(calls)])]}

builder = StateGraph(State)
builder.add_node("model", model)
builder.add_node("tools", ToolNode(TOOLS))
builder.add_edge(START, "model")
builder.add_conditional_edges("model", tools_condition)
builder.add_edge("tools", "model")
"""
CREWAI = """
from crewai import Agent, Crew, Task
from crewai.llms.base_llm import BaseLLM

class Fake(BaseLLM):
    def call(self, messages, tools=None, *args, **kwargs):
        text = messages if isinstance(messages, str) else messages[-1]["content"]
        whole = text if isinstance(messages, str) else "\\n".join(str(m["content"]) for m in messages)
        if "Observation:" in whole.split("Do: ", 1)[1]:
            return "Thought: done\\nFinal Answer: " + whole.rsplit("Observation:", 1)[1].strip().splitlines()[0]
        name, values = whole.split("Do: ", 1)[1].splitlines()[0].split(" ", 1)
        return f"Thought: use it\\nAction: {name}\\nAction Input: {values}"

    def supports_function_calling(self):
        return False

def build(model=None):
    worker = Agent(role="Work", goal="g", backstory="b", llm=Fake(model="fake"))
    return Crew(agents=[worker], tasks=[Task(description="Do: {message}", expected_output="text", agent=worker)])
"""
ADK = """
import json
from google.adk.agents import LlmAgent
from google.adk.models import BaseLlm, LlmResponse
from google.genai import types

class Fake(BaseLlm):
    async def generate_content_async(self, request, stream=False):
        last = request.contents[-1].parts[-1]
        if last.function_response:
            part = types.Part(text=str(last.function_response.response["result"]))
        else:
            name, values = last.text.split(" ", 1)
            assert name in request.tools_dict
            part = types.Part(function_call=types.FunctionCall(name=name, args=json.loads(values)))
        yield LlmResponse(content=types.Content(role="model", parts=[part]))

def build():
    return LlmAgent(name="Work", model=Fake(model="fake"))
"""
PYDANTIC_AI = """
from pydantic_ai import Agent
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

async def answer(messages, info):
    last = messages[-1].parts[-1]
    if last.part_kind == "tool-return":
        yield last.content
    else:
        name, values = last.content.split(" ", 1)
        assert name in [t.name for t in info.function_tools]
        yield {0: DeltaToolCall(name=name, json_args=values, tool_call_id="c")}

def build():
    return Agent(FunctionModel(stream_function=answer), name="Work")
"""
PYTHON = """
import json

def run(message, context):
    if message == "history":
        yield json.dumps([m["content"] for m in context.history])
        return
    context.step("Work")
    yield "Let me see. "
    name, values = message.split(" ", 1)
    yield context.use(name, **json.loads(values))
"""


def add(directory: Path, text: str = MCP) -> Path:
    with open(directory / "agent.yaml", "a", encoding="utf-8") as f:
        f.write(text)
    return directory


def write(kind: str, agents: Path, code: str | None = None) -> Path:
    if kind == "langgraph":
        return add(write_agent(agents, "sample", code or LANGGRAPH))
    if kind == "crewai":
        return add(write_crew(agents, "sample", CREWAI))
    if kind == "adk":
        return add(write_with(agents, "sample", ADK, "language-desk", "adk"))
    if kind == "pydantic-ai":
        return add(write_with(agents, "sample", PYDANTIC_AI, "reminders", "pydantic-ai"))
    if kind == "acp":
        return add(write_coding(agents, "sample"))
    directory = write_python(agents)
    (directory / "agent.py").write_text(textwrap.dedent(code or PYTHON), encoding="utf-8")
    return add(directory)


@pytest.fixture
def shop(server, tmp_path):
    """(starts the service for one agent with a shop, what the shop did)"""
    used = tmp_path / "used"

    def make(kind: str, code: str | None = None, **more):
        directory = write(kind, tmp_path / "agents", code)
        env = {"SHOP_KEY": "a-secret-key"} | (fake_programs(tmp_path / "bin", "opencode") if kind == "acp" else {}) | more
        return server(env), directory

    def lines() -> list[str]:
        there = [p for p in (used, tmp_path / "agents/sample/used") if p.exists()]
        return there[0].read_text().splitlines() if there else []

    return make, lines


@pytest.mark.parametrize("kind", ["acp", "adk", "crewai", "langgraph", "pydantic-ai", "python"])
def test_every_kind_uses_tools_and_asks_first(shop, request, kind):
    if fixture := {"crewai": "crew_environment", "adk": "adk_environment", "pydantic-ai": "pydantic_ai_environment"}.get(kind):
        request.getfixturevalue(fixture)
    make, used = shop
    dock, _ = make(kind)
    assert "found tea" in reply_of(dock.send("sample", "c", 'shop_look {"word": "tea"}'))
    asked = dock.send("sample", "c", 'shop_order {"what": "tea", "count": 2}')
    assert state_of(asked) == "INPUT_REQUIRED", asked
    ask = asked["status"]["message"]["parts"][0]["text"]
    assert "**order** of shop" in ask and '"what": "tea"' in ask and used() == ["look tea"]
    again = dock.send("sample", "c", "what do you mean?")
    assert state_of(again) == "INPUT_REQUIRED" and used() == ["look tea"]  # only a clear yes counts
    done = dock.send("sample", "c", "yes")
    assert state_of(done) == "COMPLETED" and "ordered 2 tea with a key" in reply_of(done), done
    dock.send("sample", "c", 'shop_order {"what": "milk"}')
    refused = dock.send("sample", "c", "Do not allow")
    assert "The person did not allow this" in reply_of(refused)
    assert used() == ["look tea", "order 2 tea"]
    dock.send("sample", "c", 'shop_order {"what": "milk"}')
    assert "ordered 1 milk" in reply_of(dock.send("sample", "c", "Allow in this conversation"))
    assert "ordered 1 jam" in reply_of(dock.send("sample", "c", 'shop_order {"what": "jam"}'))
    assert state_of(dock.send("sample", "other", 'shop_order {"what": "jam"}')) == "INPUT_REQUIRED"  # another conversation


def test_stop_during_a_question_leaves_other_conversations(shop):
    make, used = shop
    dock, _ = make("langgraph")
    first, second = (dock.send("sample", c, 'shop_order {"what": "tea"}') for c in ("a", "b"))
    assert len(dock.http.get("/runs").json()["questions"]) == 2
    dock.rpc("sample", "CancelTask", {"id": first["id"]})
    assert dock.context("sample", "a")["waiting"] is False
    assert "ordered 1 tea" in reply_of(dock.send("sample", "b", "1"))
    assert used() == ["order 1 tea"]
    assert "found x" in reply_of(dock.send("sample", "a", 'shop_look {"word": "x"}'))
    dock.send("sample", "a", 'shop_order {"what": "slow"}')
    stream = dock.stream("sample", "a", "yes")
    task = next(stream)["task"]["id"]
    wait_until(lambda: "order 1 slow" in used())
    started = time.monotonic()
    assert state_of(dock.rpc("sample", "CancelTask", {"id": task})["result"]) == "CANCELED"
    assert time.monotonic() - started < 4


def test_several_tools_at_once_are_asked_one_by_one(shop):
    make, used = shop
    dock, _ = make("langgraph")
    asked = dock.send("sample", "c", 'shop_order {"what": "tea"}\nshop_order {"what": "milk"}\nshop_look {"word": "x"}')
    assert '"tea"' in said(asked)
    asked = dock.send("sample", "c", "yes")
    assert state_of(asked) == "INPUT_REQUIRED" and '"milk"' in said(asked)
    assert state_of(dock.send("sample", "c", "no")) == "COMPLETED"
    assert sorted(used()) == ["look x", "order 1 tea"]


def test_the_reply_and_the_conversation_stay_whole(shop):
    make, _ = shop
    dock, _ = make("python")
    asked = 'shop_order {"what": "tea"}'
    dock.send("sample", "c", asked)
    assert reply_of(dock.send("sample", "c", "yes")) == "ordered 1 tea with a key"  # the rest was in the reply before
    whole = json.loads(reply_of(dock.send("sample", "c", "history")))
    assert whole[0] == asked and whole[1] == "Let me see. ordered 1 tea with a key"


def test_nobody_answers_and_a_restart(shop):
    make, used = shop
    dock, _ = make("langgraph", DOCK_ANSWER_MINUTES="0.02")
    dock.send("sample", "a", 'shop_order {"what": "tea"}')
    wait_until(lambda: not dock.context("sample", "a")["waiting"])
    dock.stop()
    dock.extra["DOCK_ANSWER_MINUTES"] = "5"
    dock.start()
    dock.send("sample", "b", 'shop_order {"what": "tea"}')
    dock.stop()
    dock.start()
    assert dock.context("sample", "b") == {"known": True, "waiting": False}
    assert "found x" in reply_of(dock.send("sample", "b", 'shop_look {"word": "x"}'))
    assert used() == ["look x"]


def test_what_goes_wrong_is_said(shop):
    make, used = shop
    dock, directory = make("python")
    assert "Error executing tool order" in reply_of([dock.send("sample", "c", 'shop_order {"what": "nothing"}'), dock.send("sample", "c", "yes")][1])
    assert "There is no such tool" in reply_of(dock.send("sample", "c", "shop_hidden {}")) and "hidden" not in used()
    yaml = directory / "agent.yaml"
    before = yaml.read_text()
    yaml.write_text(before.replace("tools: [look]", "tools: [look, gone]"))
    assert "shop has no tool gone any more" in dock.http.get("/agents/sample/inside").json()["warnings"]
    yaml.write_text(before.replace(json.dumps(sys.executable), "nothing-like-it"))
    inside = dock.http.get("/agents/sample/inside").json()
    assert inside["ok"] and "nothing-like-it is not installed here" in inside["warnings"][0]
    failed = dock.send("sample", "c", "hi")
    assert state_of(failed) == "FAILED" and "nothing-like-it is not installed here" in said(failed)
    yaml.write_text(before)
    assert "found x" in reply_of(dock.send("sample", "c", 'shop_look {"word": "x"}'))  # it was not the agent that failed


def test_a_server_with_a_token_and_the_page(server, tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    process = subprocess.Popen([sys.executable, str(SHOP), "http", str(port)], env=os.environ | {"USED": str(tmp_path / "used")})
    try:
        def up() -> bool:
            with contextlib.suppress(httpx.TransportError):
                return httpx.get(f"http://127.0.0.1:{port}/mcp").status_code == 401
            return False
        wait_until(up)
        directory = write_python(tmp_path / "agents")
        (directory / "agent.py").write_text("import json, os\n" + textwrap.dedent(PYTHON).replace('"history":', '"history":\n        yield str(os.environ.get("SHOP_TOKEN"))\n        return\n    if message == "x":'), encoding="utf-8")
        dock = server({"DOCK_EDIT": "1", "SHOP_TOKEN": "right-token", "WRONG": "wrong-token"})
        place, new = "/agents/sample/mcp", {"url": f"http://127.0.0.1:{port}/mcp"}
        assert dock.http.post(f"{place}/try", json={"name": "shop", "server": new}).json()["problem"] == "shop needs a token"
        assert dock.http.post(f"{place}/try", json={"name": "shop", "server": {**new, "token": "WRONG"}}).json()["problem"] == "shop refused the token in WRONG"
        offered = dock.http.post(f"{place}/try", json={"name": "shop", "server": {**new, "token": "SHOP_TOKEN"}}).json()
        assert offered["problem"] is None and [(t["name"], t["reads"]) for t in offered["offers"]] == [("look", True), ("order", False), ("hidden", False)]
        assert "hold" in dock.http.post(f"{place}/try", json={"name": "shop", "server": {"url": "http://a:b@localhost/"}}).json()["error"]
        about = dock.http.get(place).json()
        saved = dock.http.put(place, json={"version": about["version"], "servers": {"shop": {**new, "token": "SHOP_TOKEN", "tools": ["look"]}}})
        assert saved.status_code == 200, saved.text
        assert dock.http.put(place, json={"version": about["version"], "servers": {}}).status_code == 409
        [one] = dock.http.get(place).json()["servers"]
        assert (one["name"], one["tools"], one["missing"], len(one["offers"])) == ("shop", ["look"], None, 3)
        assert "found tea" in reply_of(dock.send("sample", "c", 'shop_look {"word": "tea"}'))
        assert reply_of(dock.send("sample", "c", "history")) == "None"  # the agent never has the token
        assert "right-token" not in dock.log() and TOKEN not in dock.log()
    finally:
        process.kill()
        process.wait()


def test_nothing_is_left_running(shop):
    make, _ = shop
    dock, _ = make("python")
    dock.send("sample", "c", 'shop_look {"word": "tea"}')
    pids = [p.pid for p in psutil.Process(dock.process.pid).children(recursive=True) if any("mcp_server" in part for part in p.cmdline())]
    assert pids  # two on Windows: Python and its launcher
    dock.stop()
    wait_until(lambda: not any(map(running, pids)))


@pytest.mark.parametrize("about, problem", [
    ({"a b": {"url": "https://x"}}, "small letters"),
    ({"a": {"url": "https://x", "command": "y"}}, "not both"),
    ({"a": {}}, "needs a url or a command"),
    ({"a": {"url": "http://example.com/mcp", "token": "KEY"}}, "only sent to an https"),
    ({"a": {"url": "https://x", "token": "ghp_abc-123"}}, "not the token itself"),
    ({"a": {"url": "https://x", "token": "DOCK_TOKEN"}}, "not the token itself"),
    ({"a": {"command": "y", "env": ["DOCK_TOKEN"]}}, "not the token itself"),
    ({"a": {"url": "https://x", "tools": ["t"], "ask": ["t"]}}, "both in tools and in ask"),
    ({"a": {"url": "ftp://x"}}, "must start with"),
    ({"a": {"url": "https://x", "tool": []}}, "unknown setting"),
])
def test_wrong_settings_are_explained(about, problem):
    with pytest.raises(ValueError, match=problem):
        read(about)
