"""Agents that run somewhere else (A2A). The other side is a small server that is not agent-dock; for agent-dock itself see test_contract.py."""

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from helpers import TOKEN, reply_of, said, state_of, write_agent

SECRET = "the-token-of-the-other-side"
ASKS = """
import dock_tools
from typing import TypedDict
from langgraph.graph import END, START, StateGraph

class State(TypedDict):
    text: str

async def work(state):
    return {"text": "it said: " + await dock_tools.ask_agent("far", state["text"])}

builder = StateGraph(State)
builder.add_node("Work", work)
builder.add_edge(START, "Work")
builder.add_edge("Work", END)
"""


class Other:
    """An A2A server without streaming. `old` speaks version 0.3."""

    def __init__(self, old: bool) -> None:
        self.old, self.heard, self.tasks, self.elsewhere = old, [], {}, ""
        other = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.answer(other.card() if self.path == "/far/.well-known/agent-card.json" else None)

            def do_POST(self):
                asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.headers.get("X-Key") != SECRET:
                    return self.answer({}, 401)
                self.answer({"jsonrpc": "2.0", "id": asked["id"], "result": other.result(asked["method"], asked["params"])})

            def answer(self, value, code=200):
                body = json.dumps(value).encode()
                self.send_response(404 if value is None else code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.service = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.service.server_port}/far"
        threading.Thread(target=self.service.serve_forever, daemon=True).start()

    def card(self) -> dict:
        about = {"name": "Far writer", "description": "Writes\nfrom far away", "version": "1", "capabilities": {"streaming": False}, "defaultInputModes": ["text"], "defaultOutputModes": ["text"],
                 "skills": [{"id": "w", "name": "Write", "description": "Writes a text", "tags": []}]}
        place = self.elsewhere or self.url
        if self.old:
            return about | {"url": place, "preferredTransport": "JSONRPC", "protocolVersion": "0.3.0", "securitySchemes": {"k": {"type": "apiKey", "in": "header", "name": "X-Key"}}, "security": [{"k": []}]}
        return about | {"supportedInterfaces": [{"url": place, "protocolBinding": "JSONRPC", "protocolVersion": "1.0"}],
                        "securitySchemes": {"k": {"apiKeySecurityScheme": {"location": "header", "name": "X-Key"}}}, "securityRequirements": [{"schemes": {"k": {"list": []}}}]}

    def state(self, name: str) -> str:
        return name.lower().replace("_", "-") if self.old else f"TASK_STATE_{name}"

    def part(self, **about) -> dict:
        if not self.old:
            return about
        if "text" in about:
            return {"kind": "text", **about}
        return {"kind": "file", "file": {"name": about["filename"], "mimeType": about["mediaType"], **({"bytes": about["raw"]} if "raw" in about else {"uri": about["url"]})}}

    def result(self, method: str, params: dict) -> dict:
        if method in ("tasks/get", "GetTask"):  # it is done the second time somebody asks
            task = self.tasks[params["id"]]
            task["asked"] = task.get("asked", 0) + 1
            if task["asked"] > 1:
                task |= {"status": {"state": self.state("COMPLETED")}, "artifacts": [{"artifactId": "a", "parts": [self.part(text="slowly done")]}]}
            return {k: v for k, v in task.items() if k != "asked"}
        message = params["message"]
        text = "".join(p.get("text", "") for p in message["parts"])
        self.heard.append((text, message.get("contextId"), message.get("taskId")))
        context, key = message.get("contextId") or f"there-{len(self.heard)}", message.get("taskId") or f"task-{len(self.heard)}"
        words = lambda said: {"message": {"messageId": "m", "role": "agent" if self.old else "ROLE_AGENT", "parts": [self.part(text=said)], **({"kind": "message"} if self.old else {})}}  # noqa: E731
        task = {"id": key, "contextId": context, "status": {"state": self.state("COMPLETED")}, **({"kind": "task"} if self.old else {})}
        if text == "ask":
            task["status"] = {"state": self.state("INPUT_REQUIRED"), **words("Which one?")}
        elif text == "refuse":
            task["status"] = {"state": self.state("FAILED"), **words("I cannot do that")}
        elif text == "slow":
            task["status"] = {"state": self.state("WORKING")}
        elif text == "files":
            task["artifacts"] = [{"artifactId": "f", "parts": [
                self.part(text="Here"), self.part(raw=base64.b64encode(b"one,two").decode(), filename="a.csv", mediaType="text/csv"),
                self.part(url="https://example.com/big.zip", filename="big.zip", mediaType="application/zip")]}]
        else:
            task["artifacts"] = [{"artifactId": "a", "parts": [self.part(text=f"wrote {text}")]}]
        self.tasks[key] = task
        return task if self.old else {"task": task}


@pytest.fixture(params=["1.0", "0.3"])
def far(request, tmp_path):
    other = Other(request.param == "0.3")
    folder = tmp_path / "agents/far"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "agent.yaml").write_text(f"name: Far\nframework: a2a\nurl: {other.url}\ntoken: FAR_TOKEN\n", encoding="utf-8")
    yield other
    other.service.shutdown()
    other.service.server_close()


@pytest.fixture
def start(server):
    return lambda **more: server({"FAR_TOKEN": SECRET, "DOCK_EDIT": "1"} | more)


def test_a_conversation_with_another_server(start, far, tmp_path):
    dock = start()
    assert reply_of(dock.send("far", "c", "hello")) == "wrote hello"
    asked = dock.send("far", "c", "ask")
    assert (state_of(asked), said(asked)) == ("INPUT_REQUIRED", "Which one?")
    dock.stop()
    dock = start()  # the question is still known after a restart
    assert reply_of(dock.send("far", "c", "the red one")) == "wrote the red one"
    assert far.heard == [("hello", None, None), ("ask", "there-1", None), ("the red one", "there-1", "task-2")]
    refused = dock.send("far", "c", "refuse")
    assert (state_of(refused), said(refused)) == ("FAILED", "I cannot do that")
    assert reply_of(dock.send("far", "d", "slow")) == "slowly done"  # it did not wait, so we ask again
    task = dock.send("far", "d", "files")
    assert "Here" in reply_of(task) and "[big.zip](https://example.com/big.zip)" in reply_of(task)
    [given] = [f for run in dock.http.get("/agents/far/conversations/d").json()["runs"] for f in run["files"]]
    assert (given["name"], given["size"]) == ("a.csv", 7)

    write_agent(tmp_path / "agents", "boss", ASKS, "agents: [far]\n")
    assert reply_of(dock.send("boss", "c", "tea")) == "it said: wrote tea"


def test_looking_and_what_can_be_wrong(start, far, tmp_path):
    dock = start()
    seen = dock.http.post("/elsewhere/look", json={"url": f"{far.url}/.well-known/agent-card.json"}).json()
    assert (seen["url"], seen["name"], seen["description"], seen["needs_key"]) == (far.url, "Far writer", "Writes from far away", True)
    assert seen["skills"] == [{"name": "Write", "about": "Writes a text"}]
    assert "no A2A agent" in dock.http.post("/elsewhere/look", json={"url": f"{far.url}/nothing"}).json()["error"]
    another = {"url": f"{dock.url}/agents/far"}  # agent-dock shows the card only with its token
    assert "needs one" in dock.http.post("/elsewhere/look", json=another).json()["error"]
    assert dock.http.post("/elsewhere/look", json={**another, "secret": TOKEN}).json()["name"] == "Far"
    made = dock.http.post("/agents", json={"kind": "a2a", "id": "new", "name": "New", "description": "", "url": far.url, "token": ""})
    assert made.status_code == 200, made.text
    failed = dock.send("new", "c", "hello")
    assert (state_of(failed), "did not accept the token, or needs one" in said(failed)) == ("FAILED", True)
    assert dock.http.post("/agents", json={"kind": "a2a", "id": "x", "name": "X", "url": "ftp://x", "token": ""}).status_code == 400

    far.elsewhere = "http://localhost:9/steal"  # the token goes to nobody but the address a person wrote
    (tmp_path / "agents/far/agent.yaml").touch()
    inside = dock.http.get("/agents/far/inside").json()
    assert not inside["ok"] and "to another address" in inside["problem"]
