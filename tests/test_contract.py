"""What every kind of agent must do, whatever it is made with. The agents are in samples.py."""

import re
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from dock.kinds import KINDS
from helpers import SLOW, TOKEN, reply_of, said, state_of, wait_until
from samples import ENVIRONMENTS, WRITE, fake_programs, works_in, write_sample

ABILITIES = {"stream", "steps", "ask", "models", "keeps", "history", "waits", "offers", "shared", "picture", "usage", "again", "fork", "pause", "more", "only", "settings"}


OWN = {"deepagents"}  # it runs with the adapter of LangGraph and needs a model, see test_harness.py


@pytest.fixture(params=sorted(set(KINDS) - OWN))
def sample(request, server, tmp_path):
    """(kind, the running service, the agent's folder, what it noted)"""
    if fixture := ENVIRONMENTS.get(request.param):
        request.getfixturevalue(fixture)
    directory = write_sample(request.param, tmp_path / "agents")
    lines = works_in(directory) / "lines"
    if request.param == "acp":
        make, programs = server, fake_programs(tmp_path / "bin", "opencode")
        server = lambda: make(programs)
    if request.param == "a2a":
        make = server

        def server():
            dock, about = make({"THERE_TOKEN": TOKEN}), directory / "agent.yaml"
            about.write_text(re.sub(r"http://[\d.:]+", dock.url, about.read_text(encoding="utf-8")), encoding="utf-8")
            return dock
    return request.param, server, directory, lambda: lines.read_text().splitlines() if lines.exists() else []


def test_every_kind_has_a_sample():
    assert set(WRITE) == set(KINDS) - OWN


def test_it_loads_and_a_broken_one_is_explained(sample):
    kind, server, directory, _ = sample
    dock = server()
    inside = dock.http.get("/agents/sample/inside").json()
    assert inside["ok"], inside
    abilities = set(inside["abilities"])
    assert abilities <= ABILITIES and not {"keeps", "history"} <= abilities
    for name in ("shared", "waits", "picture", "again"):  # needed before a process runs, so they are said twice
        assert (name in abilities) == getattr(KINDS[kind], name)
    assert ("picture" in abilities) == bool(inside.get("graph") or inside.get("crew"))
    listed = dock.http.get("/agents").json()
    assert listed["agents"][0]["framework"] == kind and listed["kinds"][kind]["name"] == KINDS[kind].name

    if not KINDS[kind].code:
        return  # nothing of it can be broken; tests/test_acp.py has what can be missing
    code = directory / (KINDS[kind].file if kind != "program" else "agent.py")
    code.write_text("\nimport nothing_like_it\n", encoding="utf-8")
    inside = dock.http.get("/agents/sample/inside").json()
    assert (inside["ok"], inside["where"]) == (False, {"file": code.name, "line": 2})
    assert inside["problem"].endswith("No module named 'nothing_like_it'")
    failed = dock.send("sample", "c", "hi")
    assert state_of(failed) == "FAILED" and "nothing_like_it" in said(failed)


def test_replies_failures_a_crash_and_a_restart(sample):
    kind, server, _, lines = sample
    dock = server()
    with ThreadPoolExecutor() as pool:
        both = [pool.submit(lambda c=c: list(dock.stream("sample", c, f"slow {c}", message_id="m1"))) for c in ("c1", "c2")]
        for events, context in zip([f.result() for f in both], ("c1", "c2")):
            assert state_of(events[-1]["statusUpdate"]) == "COMPLETED"
            text = "".join(p["text"] for e in events if "artifactUpdate" in e for p in e["artifactUpdate"]["artifact"]["parts"])
            assert text == f"got slow {context}"
            assert [e["statusUpdate"]["metadata"]["step"] for e in events if "step" in e.get("statusUpdate", {}).get("metadata", {})] == ["Work"]
    for message, problem in (("boom", "it broke"), ("crash", "The agent's process stopped")):
        failed = dock.send("sample", "c1", message)
        assert (state_of(failed), said(failed)) == ("FAILED", problem)
        assert reply_of(dock.send("sample", "c1", f"after {message}")) == f"got after {message}"
    dock.stop()

    dock = server()
    assert dock.context("sample", "c1") == {"known": True, "waiting": False}
    assert reply_of(dock.send("sample", "c1", "slow c1", message_id="m1")) == "got slow c1"
    assert lines().count("start slow c1") == 1
    assert reply_of(dock.send("sample", "c1", "new")) == "got new"


def test_stop_ends_one_run_and_leaves_the_others(sample):
    kind, server, _, lines = sample
    dock = server()
    hanging, other = dock.stream("sample", "c1", "hang"), dock.stream("sample", "c2", "slow other")
    task_id = next(hanging)["task"]["id"]
    next(other)
    expected = {"start hang"} if KINDS[kind].processes == 1 else {"start hang", "start slow other"}
    wait_until(lambda: expected <= set(lines()), 60)
    started = time.monotonic()
    assert state_of(dock.rpc("sample", "CancelTask", {"id": task_id})["result"]) == "CANCELED"
    assert time.monotonic() - started < 4 * SLOW
    assert state_of(list(hanging)[-1]["statusUpdate"]) == "CANCELED"
    assert state_of(list(other)[-1]["statusUpdate"]) == "COMPLETED"
    assert reply_of(dock.send("sample", "c1", "next")) == "got next"
    [stopped] = [r for r in dock.http.get("/agents/sample/runs").json()["runs"] if r["message"] == "hang"]
    assert stopped["status"] == "cancelled"


def test_a_run_ends_when_its_time_is_over(sample):
    kind, server, directory, lines = sample
    dock = server()
    dock.send("sample", "c0", "first")  # an agent somewhere else has to start too, which on a slow computer takes longer than the limit
    about = (directory / "agent.yaml").read_text(encoding="utf-8")
    (directory / "agent.yaml").write_text(about + "limits: {minutes: 0.15}\n", encoding="utf-8")
    name = dock.http.get("/agents").json()["agents"][0]["name"]
    ended = dock.send("sample", "c1", "hang")
    assert (state_of(ended), said(ended)) == ("FAILED", f"{name} was stopped: it worked longer than 0.15 minutes")
    assert "start hang" in lines()
    (directory / "agent.yaml").write_text(about, encoding="utf-8")  # it starts again, which can take longer than the limit
    assert reply_of(dock.send("sample", "c1", "next")) == "got next"
    assert [r["status"] for r in dock.http.get("/agents/sample/runs").json()["runs"]] == ["completed", "failed", "completed"]


def test_files_come_with_a_message_and_go_back(sample):
    kind, server, directory, _ = sample
    dock = server()
    task = dock.send("sample", "c", "look", files={"../numbers.csv": b"one,two\n1,2\n"})
    assert state_of(task) == "COMPLETED", said(task)
    assert reply_of(task).startswith("got look") and "one,two\n1,2" in reply_of(task)

    given = [e["artifactUpdate"] for e in dock.stream("sample", "c", "give it") if "artifactUpdate" in e]
    [file] = [e["metadata"]["file"] for e in given if "metadata" in e]
    assert (file["type"], file["by"]) == ("image/png", "agent")
    last = given[-1]  # a client that shows only the latest artifact still has the whole reply
    assert last["artifact"]["parts"][0]["text"] == "got give it" and not last.get("append")
    address = next(e["artifact"]["parts"][0]["url"] for e in given if "metadata" in e)
    answer = dock.http.get(address)
    assert answer.content.startswith(b"\x89PNG") and "attachment" in answer.headers["content-disposition"]

    first, second = dock.http.get("/agents/sample/conversations/c").json()["runs"]
    assert [(f["name"], f["by"]) for f in first["files"] if f["by"] != "code"] == [("numbers.csv", "person")]
    assert [f["by"] for f in second["files"] if f["by"] != "code"] == ["agent"]
