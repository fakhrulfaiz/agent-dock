"""Tests that a coding agent suggests. The program is a stand-in (fake_acp.py)."""

import json

import pytest

from helpers import wait_until, write_agent
from samples import fake_programs
from test_connect import TALK

URL = "/agents/talk/tests/suggested"


@pytest.fixture
def new(server, tmp_path):
    def make(*script):
        folder = write_agent(tmp_path / "agents", "talk", TALK)
        (folder / "tests.yaml").write_text("- message: Known already\n  has: [secret-word]\n", encoding="utf-8")
        place = tmp_path / "state/ask/talk"
        place.mkdir(parents=True)
        (place / "script").write_text(json.dumps(script), encoding="utf-8")
        return server(fake_programs(tmp_path / "bin", "opencode", "claude-agent-acp") | {"DOCK_EDIT": "1"}), folder, place

    return make


def ended(dock):
    wait_until(lambda: not dock.http.get(URL).json()["job"]["running"], 60)
    return dock.http.get(URL).json()["job"]


def test_it_suggests_and_saves_nothing(new):
    answer = [{"why": "A plain order", "message": "Two cups", "has": ["2"], "judge": "It is kind", "returns": {"a": 1}, "times": 20, "kept_back": True},
              {"message": "known already "}, {"message": ""}, {"message": "Empty?", "has": {"not": "a list"}}, {"message": "Three", "uses": "talk"}]
    dock, folder, place = new(f"Here [they] are:\n{json.dumps(answer)}\nGood luck")
    before = (folder / "tests.yaml").read_text(encoding="utf-8")
    assert dock.http.post(URL, json={"wish": 3}).status_code == 400
    assert dock.http.post(URL, json={"wish": "How it counts cups"}).status_code == 200
    job = ended(dock)
    # No judge and no returns, as this agent has neither; and never more than was asked for.
    assert job["tests"] == [{"why": "A plain order", "test": {"message": "Two cups", "has": ["2"], "lacks": []}},
                            {"why": "", "test": {"message": "Three", "has": [], "lacks": [], "uses": ["talk"]}}], job
    assert (folder / "tests.yaml").read_text(encoding="utf-8") == before
    [asked] = [json.loads(line) for line in (place / "asked").read_text(encoding="utf-8").splitlines()]
    assert "How it counts cups" in asked and "secret-word" not in asked and "Known already" not in asked
    assert dock.http.request("DELETE", URL, json={}).json()["job"] is None


def test_what_it_changed_is_taken_back(new):
    dock, _, place = new("write graph.py nonsense")
    dock.http.post(URL, json={})
    assert "no tests: written" in ended(dock)["why"]
    assert (place / "work/graph.py").read_text(encoding="utf-8") == TALK and dock.http.get("/agents/talk/ask/changes").json()["changes"] == []


def test_the_copy_is_for_nobody_else_until_it_ends(new):
    dock, _, place = new("hang")
    dock.http.post(URL, json={})
    wait_until(lambda: (place / "lines").exists() and "start hang" in (place / "lines").read_text(), 60)
    assert dock.http.post(URL, json={}).status_code == 409
    assert dock.http.request("DELETE", "/agents/talk/ask", json={}).status_code == 409
    assert dock.http.post("/agents/talk/set-up", json={"repair": True}).status_code == 409
    assert dock.http.request("DELETE", URL, json={}).json()["job"]["why"] == "Stopped"
    assert dock.http.request("DELETE", "/agents/talk/ask", json={}).status_code == 200
