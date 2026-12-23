"""Each saved change of an agent has a number, each run shows it, and one click goes back."""

import pytest

from helpers import reply_of
from samples import write_sample

SAY = "def run(message, context):\n    return {!r}\n"


@pytest.fixture
def agent(server, tmp_path):
    directory = write_sample("python", tmp_path / "agents")
    (directory / "act.py").unlink()
    (directory / "agent.py").write_text(SAY.format("one"), encoding="utf-8")
    dock = server({"DOCK_EDIT": "1"})
    return dock, directory


def versions(dock) -> list[dict]:
    return dock.http.get("/agents/sample/versions").json()["versions"]


def save(dock, path: str, text: str) -> None:
    found = dock.http.get(f"/agents/sample/files/{path}").json()
    assert dock.http.put(f"/agents/sample/files/{path}", json={"text": text, "version": found.get("version")}).status_code == 200


def test_changes_get_numbers_and_one_click_goes_back(agent):
    dock, directory = agent
    assert versions(dock) == []
    assert reply_of(dock.send("sample", "c", "hi")) == "one"
    save(dock, "agent.py", SAY.format("two"))
    save(dock, "more.py", "x = 1\n")
    assert reply_of(dock.send("sample", "c", "hi")) == "two"
    dock.send("sample", "c", "hi")
    assert [(v["number"], v["current"], v["files"]) for v in versions(dock)] == [(3, True, ["more.py"]), (2, False, ["agent.py"]), (1, False, ["agent.yaml", "agent.py"])]
    assert [r["version"] for r in dock.http.get("/agents/sample/runs").json()["runs"]] == [3, 3, 1]

    # What going back would do, and doing it.
    found = dock.http.get("/agents/sample/versions/1").json()
    assert [(c["path"], c["after"] and c["after"].replace("\r\n", "\n")) for c in found["changes"]] == [("agent.py", SAY.format("one")), ("more.py", None)]
    back = lambda number, now: dock.http.post(f"/agents/sample/versions/{number}/back", json={"now": now})
    assert back(1, 2).status_code == 409  # it was changed since the person looked
    assert back(9, 3).status_code == 404
    assert back(1, 3).json()["number"] == 4
    assert not (directory / "more.py").exists() and reply_of(dock.send("sample", "c", "hi")) == "one"
    [now, *_] = versions(dock)
    assert (now["number"], now["why"], now["current"]) == (4, "Back to version 1", True)


def test_a_change_from_outside_is_not_lost(agent):
    dock, directory = agent
    dock.send("sample", "c", "hi")
    (directory / "agent.py").write_text(SAY.format("from my editor"), encoding="utf-8")
    (directory / "notes.txt").write_text("written by the agent", encoding="utf-8")
    save(dock, "agent.yaml", "framework: python\nentry: agent:run\nname: Two\n")
    assert [v["why"] for v in versions(dock)] == ["Changed on the page", "Changed outside of agent-dock", "The first one"]
    changes = dock.http.get("/agents/sample/versions/1").json()["changes"]
    assert [c["path"] for c in changes] == ["agent.py", "agent.yaml"]  # not what it wrote itself


def test_without_editing_nobody_goes_back(server, tmp_path):
    write_sample("python", tmp_path / "agents")
    dock = server()
    dock.send("sample", "c", "hi")
    assert versions(dock)[0]["number"] == 1
    assert dock.http.post("/agents/sample/versions/1/back", json={"now": 1}).status_code == 403
