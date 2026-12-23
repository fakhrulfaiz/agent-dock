"""DOCK_TRACES_URL: finished runs go to a tool for traces, without what people wrote."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from helpers import reply_of, wait_until, write_agent
from samples import write_sample
from test_team import NODE, WRITER, function


@pytest.fixture
def collector():
    got = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    web = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{web.server_port}", got
    web.shutdown()


def spans(got) -> list[dict]:
    return [s for _, _, body in got for r in body["resourceSpans"] for scope in r["scopeSpans"] for s in scope["spans"]]


def values(span: dict) -> dict:
    return {a["key"]: next(iter(a["value"].values())) for a in span["attributes"]}


def test_a_run_and_its_steps_arrive_without_words(server, tmp_path, collector):
    address, got = collector
    write_sample("langgraph", tmp_path / "agents")
    dock = server({"DOCK_TRACES_URL": f"{address}/v1/traces", "DOCK_TRACES_HEADERS": "Authorization=Basic abc=,X-Project=one"})
    assert reply_of(dock.send("sample", "talk", "private words")) == "got private words"
    wait_until(lambda: got)
    path, headers, body = got[0]
    assert path == "/v1/traces" and headers["Authorization"] == "Basic abc=" and headers["X-Project"] == "one"
    run, *steps = spans(got)
    about = values(run)
    assert run["name"].startswith("invoke_agent ") and about["gen_ai.agent.id"] == "sample" and about["gen_ai.conversation.id"] == "talk"
    assert steps[0]["name"] == "Work" and steps[0]["parentSpanId"] == run["spanId"] and steps[0]["traceId"] == run["traceId"]
    assert int(run["startTimeUnixNano"]) <= int(steps[0]["startTimeUnixNano"]) <= int(steps[0]["endTimeUnixNano"])
    assert "private" not in json.dumps(body)


def test_words_go_only_when_that_is_turned_on(server, tmp_path, collector):
    address, got = collector
    write_sample("python", tmp_path / "agents")
    dock = server({"DOCK_TRACES_URL": f"{address}/v1/traces", "DOCK_TRACES_TEXT": "1"})
    dock.send("sample", "talk", "some words")
    wait_until(lambda: got)
    assert "some words" in values(spans(got)[0])["gen_ai.input.messages"] and "got some words" in values(spans(got)[0])["gen_ai.output.messages"]


def test_an_address_that_is_wrong_or_away_harms_nothing(server, tmp_path):
    write_sample("python", tmp_path / "agents")
    dock = server({"DOCK_TRACES_URL": "http://127.0.0.1:9/v1/traces"})
    assert reply_of(dock.send("sample", "talk", "hi")) == "got hi"


def test_an_agent_that_was_asked_is_in_the_trace_of_the_one_that_asked(server, tmp_path, collector):
    address, got = collector
    agents = tmp_path / "agents"
    write_agent(agents, "desk", NODE, "agents: [writer]\n")
    function(agents, "writer", WRITER)
    dock = server({"DOCK_TRACES_URL": f"{address}/v1/traces"})
    assert reply_of(dock.send("desk", "talk", "rain")).startswith("It wrote a poem about rain")
    wait_until(lambda: len({values(s).get("gen_ai.agent.id") for s in spans(got)} - {None}) == 2)
    runs = {values(s)["gen_ai.agent.id"]: s for s in spans(got) if "gen_ai.agent.id" in values(s)}
    assert runs["writer"]["traceId"] == runs["desk"]["traceId"] and runs["writer"]["parentSpanId"] == runs["desk"]["spanId"]
    assert values(runs["writer"])["agent_dock.asked_by"] == "desk"
