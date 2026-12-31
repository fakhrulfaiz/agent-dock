"""agent-dock as an MCP server, the skills, and the look into the documentation (without the network)."""

import asyncio
import json

from dock import kinds, knowledge
from helpers import write_agent

TALK = """
import time
from typing import TypedDict
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

class State(TypedDict):
    text: str

def work(state):
    if state["text"] == "ask":
        return {"text": "you said " + interrupt("Sure?")}
    return {"text": "got " + state["text"]}

builder = StateGraph(State)
builder.add_node("work", work)
builder.add_edge(START, "work")
builder.add_edge("work", END)
"""


class Client:
    def __init__(self, dock):
        self.http = dock.http

    def ask(self, method, **params):
        answer = self.http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                                headers={"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"})
        assert answer.status_code == 200, answer.text
        return answer.json()["result"]

    def tools(self):
        return {t["name"] for t in self.ask("tools/list")["tools"]}

    def call(self, tool, wrong=False, **arguments):
        found = self.ask("tools/call", name=tool, arguments=arguments)
        assert found.get("isError", False) == wrong, found
        if wrong:
            return found["content"][0]["text"]
        kept = found.get("structuredContent")
        if kept is None:
            return json.loads(found["content"][0]["text"])
        return kept["result"] if set(kept) == {"result"} else kept


def test_the_files_of_a_reply_are_named(server, tmp_path):
    from samples import write_python

    folder = write_python(tmp_path / "agents")
    (folder / "agent.py").write_text("def run(message, context):\n    context.file('agent.py', 'code.py')\n    return 'here'\n", encoding="utf-8")
    dock = server()
    done = Client(dock).call("send_message", agent="sample", text="go")
    [file] = done["files"]
    assert file["name"] == "code.py" and dock.http.get(file["url"]).content.startswith(b"def run")


def test_an_agent_is_built_and_used_from_outside(server, tmp_path):
    dock = server({"DOCK_EDIT": "1"})
    write_agent(tmp_path / "agents", "talk", TALK)
    mcp = Client(dock)
    assert mcp.ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "t", "version": "1"})["serverInfo"]["name"] == "agent-dock"
    assert "StateGraph" in mcp.call("how_agents_are_made", framework="langgraph")
    guides = mcp.call("list_guides")
    assert "harness-cli" in guides["topics"] and any("Harness CLI" in one for one in guides["built_in"])
    assert "commands.py" in mcp.call("how_agents_are_made", topic="harness-cli")
    assert [a["id"] for a in mcp.call("list_agents")] == ["talk"]

    file = mcp.call("read_file", agent="talk", path="graph.py")
    mcp.call("write_file", agent="talk", path="graph.py", text=file["text"].replace('"got "', '"heard "'), version=file["version"])
    assert "changed" in mcp.call("write_file", wrong=True, agent="talk", path="graph.py", text="x", version=file["version"])
    assert mcp.call("check_agent", agent="talk")["ok"]

    assert "add" in mcp.call("what_can_change", agent="talk")["places"][""]
    more = {"agent": "talk", "action": "add", "values": {"name": "extra", "what": "function"}}
    assert not mcp.call("change_picture", **more)["saved"] and "extra" not in (tmp_path / "agents/talk/graph.py").read_text()
    assert mcp.call("change_picture", save=True, **more)["saved"] and "extra" in (tmp_path / "agents/talk/graph.py").read_text()

    done = mcp.call("send_message", agent="talk", text="hello")
    assert (done["state"], done["reply"]) == ("completed", "heard hello")
    asked = mcp.call("send_message", agent="talk", text="ask")
    assert (asked["state"], asked["question"]) == ("input_required", "Sure?")
    assert mcp.call("send_message", agent="talk", text="yes", conversation=asked["conversation"])["reply"] == "you said yes"
    assert mcp.call("get_reply", agent="talk", conversation=done["conversation"])["reply"] == "heard hello"
    assert mcp.call("send_message", wrong=True, agent="nobody", text="x") .endswith("no such agent")

    [now, *_, first] = mcp.call("list_versions", agent="talk")
    assert now["number"] > first["number"] and '+' in next(iter(mcp.call("compare_version", agent="talk", number=first["number"])["changes"].values()))
    assert mcp.call("go_back", agent="talk", number=first["number"])["version"] == now["number"] + 1
    assert mcp.call("send_message", agent="talk", text="hello")["reply"] == "got hello"
    mcp.call("go_back", agent="talk", number=now["number"])

    assert "no tests" in mcp.call("run_tests", wrong=True, agent="talk")
    mcp.call("keep_test", agent="talk", message="tea", has=["heard tea"])
    mcp.call("keep_test", agent="talk", message="milk", lacks=["milk"])
    tested = mcp.call("run_tests", agent="talk")
    assert (tested["state"], tested["passed"], tested["of"]) == ("done", 1, 2) and tested["failed"] == [{"message": "milk", "why": 'The reply has "milk"', "reply": "heard milk"}]
    assert mcp.call("test_results", agent="talk") == tested
    tested_version = mcp.call("list_versions", agent="talk")[0]["number"]
    compared = mcp.call("compare_tests", agent="talk", first={"version": first["number"]}, second={})
    assert compared["state"] == "done" and [(side["version"], side["passed"], len(side["failed"])) for side in compared["sides"]] == [(first["number"], 0, 2), (tested_version, 1, 1)]
    with (tmp_path / "agents/talk/tests.yaml").open("a", encoding="utf-8") as file:
        file.write("- message: secret\n  has: [nothing]\n  kept_back: true\n")
    assert "secret" not in json.dumps(mcp.call("run_tests", agent="talk")) and "keeps some of these tests back" in mcp.call("read_file", wrong=True, agent="talk", path="tests.yaml")


def test_nothing_is_written_while_editing_is_off(server, tmp_path):
    write_agent(tmp_path / "agents", "talk", TALK)
    dock = server()
    tools = Client(dock).tools()
    assert {"send_message", "read_file", "search_docs"} <= tools and not {"write_file", "change_picture", "bring_folder", "look_at_repository", "bring_repository", "run_tests", "compare_tests", "keep_test"} & tools
    assert dock.http.post("/mcp", json={}, headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_other_documentation_and_context7_are_a_choice(server, monkeypatch):
    dock = server({"DOCK_CONTEXT7": "1", "DOCK_DOCS": "mine=https://docs.example/llms.txt"})
    assert "ask_context7" in Client(dock).tools() and "mine" in Client(dock).call("list_docs")
    asked = []

    async def fetch(address, headers=None, name=""):
        asked.append((address, headers))
        return "found"

    monkeypatch.setattr(knowledge, "fetch", fetch)
    monkeypatch.delenv("DOCK_CONTEXT7", raising=False)
    try:
        asyncio.run(knowledge.context7("httpx", "timeouts"))
    except knowledge.FileProblem as problem:
        assert "is off" in str(problem) and not asked
    monkeypatch.setenv("DOCK_CONTEXT7", "1")
    monkeypatch.setenv("CONTEXT7_API_KEY", "k")
    assert asyncio.run(knowledge.context7("httpx", "time outs")) == "found"
    assert asked == [("https://context7.com/api/v3/search?library=httpx&query=time+outs&type=txt", {"Authorization": "Bearer k"})]


def test_every_framework_has_a_skill_that_names_its_packages(tmp_path):
    placed = {path.name: (path / "SKILL.md").read_text(encoding="utf-8") for path in knowledge.install(tmp_path)}
    assert set(knowledge.frameworks()) == {key for key, kind in kinds.KINDS.items() if kind.code}
    for name, text in placed.items():
        assert f"\nname: {name}\ndescription: Use when" in text
    for key in knowledge.frameworks():
        for package in kinds.KINDS[key].packages:
            assert package.split("==")[0].split("[")[0] in placed[f"agent-dock-{key}"], package


def test_words_are_looked_up_here_and_not_sent(monkeypatch):
    asked, start = [], kinds.KINDS["langgraph"].docs
    site = start.split("/_llms")[0]
    pages = {start: f"- [Part]({start.removesuffix('.txt')}/more.txt)\n- [Other](https://elsewhere.example/a.md): interrupts",
             f"{start.removesuffix('.txt')}/more.txt": f"- [Interrupts]({site}/oss/langgraph/interrupts.md): Pause\n- [Memory]({site}/oss/langgraph/memory.md)",
             f"{site}/oss/langgraph/interrupts.md": "x" * 30_000}

    async def fetch(address):
        asked.append(address)
        return pages[address]

    monkeypatch.setattr(knowledge, "fetch", fetch)
    monkeypatch.setattr(knowledge, "known", {})
    found = asyncio.run(knowledge.search("langgraph", "interrupts secret-project"))
    assert [p["title"] for p in found] == ["Interrupts"] and not any("secret" in a for a in asked)
    first = asyncio.run(knowledge.read("langgraph", found[0]["page"]))
    assert len(first["text"]) == first["next"] == 20_000
    assert "next" not in asyncio.run(knowledge.read("langgraph", found[0]["page"], first["next"]))
    try:
        asyncio.run(knowledge.read("langgraph", "https://elsewhere.example/a.md"))
    except knowledge.FileProblem as problem:
        assert "Only pages of docs.langchain.com" in str(problem)
    else:
        raise AssertionError("it read a page of another site")
