"""record in agent.yaml: what went in and out of steps is kept, only then, and can be deleted."""

import json

import pytest

from dock.kinds import KINDS
from helpers import reply_of, wait_until
from samples import write_sample

CODE = sorted(name for name, kind in KINDS.items() if kind.code)


@pytest.mark.parametrize("kind", CODE)
def test_steps_are_kept_only_when_asked_and_reach_no_app(kind, server, tmp_path, request):
    if fixture := {"crewai": "crew_environment", "adk": "adk_environment", "pydantic-ai": "pydantic_ai_environment"}.get(kind):
        request.getfixturevalue(fixture)
    directory = write_sample(kind, tmp_path / "agents")
    dock = server({"DOCK_EDIT": "1", "SECRET_KEY": "sesame-open"})
    settings = directory / "agent.yaml"
    assert reply_of(dock.send("sample", "c1", "first")) == "got first"

    def steps(number: int) -> list[dict]:
        runs = dock.http.get("/agents/sample/runs").json()["runs"]
        return dock.http.get(f"/agents/sample/runs/{runs[number]['id']}").json()["steps"]

    assert steps(0) and not any({"got", "gave"} & set(step) for step in steps(0))

    settings.write_text(settings.read_text(encoding="utf-8") + "\nrecord: true\n" + ("env: [SECRET_KEY]\n" if kind != "program" else ""), encoding="utf-8")
    word = "sesame-open" if kind != "program" else "word"
    events = list(dock.stream("sample", "c2", f"say {word}"))
    [step] = steps(0)
    shown = "say ***" if kind != "program" else "say word"
    assert shown in step["got"] and f"got {shown}" in step["gave"], step
    assert not any(name in json.dumps(events) for name in ('"got"', '"gave"'))
    wanted = dock.http.post(f"/agents/sample/repair", json={"run": dock.http.get("/agents/sample/runs").json()["runs"][0]["id"], "wrong": "It should sing"}).json()
    assert f"got {shown}" in json.dumps(wanted)

    assert dock.http.request("DELETE", "/agents/sample/recorded", json={}).json() == {"runs": 1}
    assert not {"got", "gave"} & set(steps(0)[0]) and steps(0)[0]["name"] == "Work"


def test_a_coding_agent_has_nothing_to_record(server, tmp_path):
    settings = write_sample("acp", tmp_path / "agents") / "agent.yaml"
    settings.write_text(settings.read_text(encoding="utf-8") + "\nrecord: true\n", encoding="utf-8")
    dock = server()
    wait_until(lambda: dock.http.get("/agents").json()["agents"])
    assert "already" in dock.http.get("/agents").json()["agents"][0]["problem"]
