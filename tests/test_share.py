"""The chat with an agent for other people: who comes in, how much they may send, and what they never reach."""

import json

import sys

import httpx
import pytest

from helpers import wait_until, write_agent

CODE = '''
from typing import TypedDict
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

class State(TypedDict):
    text: str

def work(state):
    if state["text"] == "fail":
        raise RuntimeError("secret place /home/me")
    if state["text"] == "ask":
        return {"text": "said " + interrupt("Really?")}
    return {"text": "heard " + state["text"]}

builder = StateGraph(State)
builder.add_node("work", work)
builder.add_edge(START, "work")
builder.add_edge("work", END)
'''


@pytest.fixture
def dock(server, tmp_path):
    write_agent(tmp_path / "agents", "shop", CODE)
    write_agent(tmp_path / "agents", "open", CODE, "limits: {tokens: 1000}\n")
    return server({"DOCK_EDIT": "1"})


def share(dock, name="shop", status=200, **body):
    answer = dock.http.put(f"/agents/{name}/share", json=body)
    assert answer.status_code == status, answer.text
    return answer.json()


def visitor(address):
    return httpx.Client(base_url=address, headers={"Origin": address.split("/", 3)[0] + "//" + address.split("/")[2]}, timeout=60)


def say(person, text, thread="t", **more):
    answer = person.post(".dock/ag-ui", json={"threadId": thread, "runId": "r", "messages": [{"id": text, "role": "user", "content": text}], **more})
    return answer, [json.loads(line[6:]) for line in answer.text.splitlines() if line.startswith("data: ")]


def test_a_password_lets_in_and_only_to_the_chat(dock):
    assert "password" in share(dock, status=422, who="password")["error"]
    found = share(dock, who="password", password="open sesame")
    port = found["address"].split("/shop/")[0]  # httpx puts a path that begins with / under the base too
    with visitor(found["address"]) as person, visitor(found["address"]) as other:
        assert [person.get(port + path).status_code for path in ("/shop/chat/", "/page/chat.js", "/page/index.html")] == [200, 200, 404]
        assert person.get(".dock/about").json() == {"name": "Shop", "inside": False, "files": False}
        assert say(person, "hi")[0].status_code == 401
        assert person.post(".dock/enter", json={"password": "wrong one"}).status_code == 401
        assert person.post(".dock/enter", json={"password": "open sesame"}, headers={"Origin": "https://evil.example"}).status_code == 403
        assert person.post(".dock/enter", json={"password": "open sesame"}).status_code == 200
        _, events = say(person, "hi")
        assert "heard hi" in json.dumps(events) and events[-1]["type"] == "RUN_FINISHED"
        # Another visitor has not these conversations.
        other.post(".dock/enter", json={"password": "open sesame"})
        assert other.get(".dock/conversations/t/result").status_code == 404 and say(other, "hi")[0].status_code == 403
        for path in ("/shop/app/", "/agents", "/agents/shop/runs", "/shop/chat/.dock/invoke", "/shop/chat/.dock/runs", "/open/chat/.dock/about"):
            assert person.get(port + path).status_code in (401, 404), path
        assert dock.http.get("/agents/shop/runs").json()["runs"][0]["source_name"] == "Shared chat"
        # A new password signs everybody out, and so does the end of sharing.
        share(dock, who="password", password="another one")
        assert not person.get(".dock/about").json()["inside"]
        dock.http.request("DELETE", "/agents/shop/share", json={})
        assert person.get("").status_code == 404 and person.get(".dock/about").status_code == 404


def test_wrong_passwords_are_slowed_down(dock):
    with visitor(share(dock, who="password", password="open sesame")["address"]) as person:
        tried = [person.post(".dock/enter", json={"password": f"wrong {i}"}).status_code for i in range(11)]
        assert tried == [401] * 10 + [429] and person.post(".dock/enter", json={"password": "open sesame"}).status_code == 429


def test_anyone_needs_a_limit_and_gets_so_many_messages(dock, tmp_path):
    assert "limit" in share(dock, status=422, who="anyone")["error"]
    found = share(dock, "open", who="anyone", visitor=2, day=3)
    with visitor(found["address"]) as one, visitor(found["address"]) as two:
        one.get("")
        two.get("")
        assert [say(one, text)[0].status_code for text in ("a", "b", "c")] == [200, 200, 429]
        assert [say(two, text, "u")[0].status_code for text in ("a", "b")] == [200, 429]
        assert dock.http.get("/agents/open/share").json()["used"] == 3
        # Without its limit it is closed, whoever took it away.
        (tmp_path / "agents/open/agent.yaml").write_text("name: Open\nentry: graph:builder\n", encoding="utf-8")
        assert one.get(".dock/about").status_code == 404


def test_questions_are_answered_and_reasons_stay_here(dock):
    with visitor(share(dock, "open", who="anyone")["address"]) as person:
        person.get("")
        asked = say(person, "ask")[1][-1]["outcome"]["interrupts"][0]
        assert asked["message"] == "Really?"
        _, events = say(person, "", messages=[], resume=[{"interruptId": asked["id"], "status": "resolved", "payload": "yes"}])
        assert "said yes" in json.dumps(events)
        answer, events = say(person, "fail", "f")
        assert events[-1]["type"] == "RUN_ERROR" and "secret" not in answer.text and "secret" not in person.get(".dock/conversations/f/result").text


def test_the_address_people_use(dock):
    assert dock.http.put("/share-address", json={"address": "https://x.example/path"}).status_code == 422
    dock.http.put("/share-address", json={"address": "https://chat.example.com/"}).raise_for_status()
    assert share(dock, "open", who="anyone")["address"] == "https://chat.example.com/open/chat/"


PAGE = """
import http.server, os
class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"its own page " + self.path.encode())
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), Page).serve_forever()
"""


def test_its_own_page_has_a_password_too(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "shop", CODE, f"serve:\n  command: ['{sys.executable.replace(chr(92), '/')}', site.py]\n")
    (folder / "site.py").write_text(PAGE, encoding="utf-8")
    dock = server({"DOCK_EDIT": "1"})
    assert "limit" in share(dock, status=422, what="page", who="anyone")["error"]
    page = share(dock, what="page", who="password", password="open sesame")["page"]
    now = wait_until(lambda: (found := dock.http.get("/agents/shop/share").json())["page"]["state"] == "running" and found, 30)
    assert now["page"]["who"] == "password" and now["who"] is None  # the chat stays closed
    asks = {"Accept": "text/html"}
    with visitor(page["address"]) as person:
        assert "its own" not in person.get("", headers=asks).text and person.get("list", headers=asks).status_code == 303 and person.get("data").status_code == 401
        assert person.get(".dock/about").json() == {"name": "Shop", "inside": False, "files": False, "app": True}
        assert person.post(".dock/enter", json={"password": "open sesame"}, headers={"Origin": "https://evil.example"}).status_code == 403
        assert person.post(".dock/enter", json={"password": "wrong one"}).status_code == 401
        assert person.post(".dock/enter", json={"password": "open sesame"}).status_code == 200
        assert person.get("list", headers=asks).text == "its own page /list"
        assert person.get(page["address"].replace("/app/", "/chat/")).status_code == 404
        share(dock, what="page", who="password", password="another one")
        assert person.get("list").status_code == 401
        person.post(".dock/enter", json={"password": "another one"}).raise_for_status()
        dock.http.request("DELETE", "/agents/shop/share", json={"what": "page"})
        assert person.get("list").status_code == 401 and person.post(".dock/enter", json={"password": "another one"}).status_code == 401
