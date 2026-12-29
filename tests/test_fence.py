"""The fence (`runs_in: fence`): what an agent behind it cannot do, and when a person is asked."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from dock import fence
from helpers import reply_of, said, state_of, write_agent

SITE = "127.0.0.2"
real = pytest.mark.skipif(fence.unavailable() is not None, reason=f"no fence can be made here: {fence.unavailable()}")

# Each word of the message is one thing it tries; the answer says how each went.
TRIES = """
import os, urllib.request
from typing import TypedDict
from langgraph.graph import END, START, StateGraph

class State(TypedDict):
    text: str

def attempt(word):
    what, _, at = word.partition("=")
    try:
        if what == "read":
            return open(at).read().strip() or "empty"
        if what == "write":
            open(at, "w").write("x")
            return "written"
        return urllib.request.urlopen(at, timeout=20).read().decode()
    except Exception as error:
        return type(error).__name__

def work(state):
    return {"text": " ".join(attempt(word) for word in state["text"].split())}

builder = StateGraph(State)
builder.add_node("Work", work)
builder.add_edge(START, "Work")
builder.add_edge("Work", END)
"""


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "5")
        self.end_headers()
        self.wfile.write(b"there")

    def log_message(self, *args):
        pass


@pytest.fixture
def site():
    """A site on this computer, which stands for one on the internet. Not on 127.0.0.1, which is the agent's own behind a fence."""
    one = ThreadingHTTPServer((SITE, 0), Site)
    threading.Thread(target=one.serve_forever, daemon=True).start()
    yield one.server_address[1]
    one.shutdown()
    one.server_close()


@real
def test_what_a_fenced_agent_cannot_do(server, tmp_path, site):
    secret = Path.home() / ".dock-fence-test"  # in the real home folder
    secret.write_text("secret", encoding="utf-8")
    try:
        directory = write_agent(tmp_path / "agents", "walled", TRIES, f"runs_in: fence\nnetwork: ['{SITE}:{site}']\n")
        (directory / ".env").write_text("KEY=secret\n", encoding="utf-8")
        service = server()
        port = service.url.rsplit(":", 1)[1]
        outside = tmp_path / "outside"
        outside.mkdir()
        words = [
            f"read={secret}", f"read={directory}/.env", f"read={tmp_path}/server.log", f"write={outside}/made", f"write={Path.home()}/.dock-fence-made",
            f"write={directory}/agent.yaml", f"write={directory}/mine", f"fetch=http://{SITE}:{site}/", "fetch=http://example.invalid/", f"fetch=http://127.0.0.1:{port}/agents",
        ]
        task = service.send("walled", "c1", " ".join(words))
        assert state_of(task) == "COMPLETED", task
        assert reply_of(task).split() == [
            "FileNotFoundError", "empty", "FileNotFoundError", "FileNotFoundError", "OSError",
            "OSError", "written", "there", "HTTPError", "URLError",
        ]
        assert not (Path.home() / ".dock-fence-made").exists()
        assert not (outside / "made").exists()
    finally:
        secret.unlink()


@real
def test_a_person_is_asked_in_the_chat_and_nobody_else(server, tmp_path, site):
    write_agent(tmp_path / "agents", "walled", TRIES, "runs_in: fence\nnetwork: none\n")
    write_agent(tmp_path / "agents", "asking", TRIES, "runs_in: fence\n")
    service = server()
    fetch = f"fetch=http://{SITE}:{site}/"

    # A program sends it: nobody is there, so it is blocked, and the run says so.
    events = list(service.stream("asking", "c1", fetch))
    assert f"The fence blocked {SITE}" in str(events)
    assert "INPUT_REQUIRED" not in str(events)

    # The chat of the page: a question, and the answer goes to the request that waits.
    service.http.headers["Origin"] = service.url
    task = service.send("asking", "c2", fetch)
    assert state_of(task) == "INPUT_REQUIRED" and f"{SITE}:{site}" in said(task), task
    task = service.send("asking", "c2", "Allow", task_id=task["id"])
    assert state_of(task) == "COMPLETED" and reply_of(task) == "there", task

    # `network: none`: nobody is asked.
    task = service.send("walled", "c3", fetch)
    assert state_of(task) == "COMPLETED", (task, service.log()[-3000:])


def test_without_a_fence_it_does_not_start(server, tmp_path):
    write_agent(tmp_path / "agents", "walled", TRIES, "runs_in: fence\n")
    service = server({"DOCK_BWRAP": str(tmp_path / "no-bwrap")})
    task = service.send("walled", "c1", f"write={tmp_path}/made")
    assert state_of(task) in ("FAILED", "REJECTED"), task
    assert "fence" in said(task)
    assert not (tmp_path / "made").exists()


def test_the_list_of_sites():
    sites = ("api.example.com", "*.example.org", "example.net:8443")
    reached = [("api.example.com", 443), ("a.b.example.org", 80), ("example.net", 8443)]
    refused = [("example.com", 443), ("api.example.com.evil.test", 443), ("example.org", 443), ("badexample.org", 443), ("example.net", 443)]
    assert all(fence.listed(sites, *one) for one in reached)
    assert not any(fence.listed(sites, *one) for one in refused)


def test_each_copy_of_a_coding_agent_has_packages_of_its_own(tmp_path, monkeypatch):
    from dock.fence import Walls

    monkeypatch.setenv("DOCK_STATE_DIR", str(tmp_path / "state"))
    one, two = (Walls.of(tmp_path / f"state/ask/{name}/work", "work", None) for name in ("one", "two"))
    assert one.packages == tmp_path / "state/ask/one/loaded/.venv" and one.home != two.home and one.packages != two.packages
    assert Walls.of(tmp_path / "agents/work", "work", None).packages == tmp_path / "state/work.fence/.venv"
