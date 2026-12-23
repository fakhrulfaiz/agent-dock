"""What a run of a coding agent cost, and how full its conversation is. The program is a stand-in (fake_acp.py)."""

import sqlite3

import pytest

from _dock_acp import Adapter, prepare, reported
from helpers import state_of, wait_until


def usd(amount):
    return {"amount": amount, "currency": "USD"}


def with_db(db):
    adapter = Adapter.__new__(Adapter)
    adapter.db = db
    return adapter


def test_a_run_costs_the_difference():
    db = sqlite3.connect(":memory:", isolation_level=None)
    prepare(db)
    db.execute("INSERT INTO sessions (context, session, cost) VALUES ('c', 's', 0)")
    adapter = with_db(db)
    assert adapter.spend("s", usd(0.5)) == 0.5
    assert adapter.spend("s", usd(0.75)) == 0.25
    assert adapter.spend("s", usd(0.75)) == 0
    assert adapter.spend("s", usd(0.1)) is None  # it went down: a new start
    assert adapter.spend("s", usd(0.3)) == pytest.approx(0.2)
    assert adapter.spend("s", {"amount": 9, "currency": "EUR"}) is None
    assert adapter.spend("s", None) is None  # stores nothing
    assert adapter.spend("s", {"amount": 10, "currency": "EUR"}) == 1


def test_a_session_from_before_has_no_start():
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.execute("CREATE TABLE sessions (context TEXT PRIMARY KEY, session TEXT)")
    db.execute("INSERT INTO sessions VALUES ('c', 's')")
    prepare(db)
    prepare(db)  # twice does no harm
    assert with_db(db).spend("s", usd(5)) is None
    assert with_db(db).spend("s", usd(6)) == 1


def test_only_sensible_numbers_count():
    ok = {"used": 340, "size": 1000, "cost": {"amount": 0, "currency": "USD"}}
    assert reported(ok) == ({"amount": 0.0, "currency": "USD"}, {"used": 340, "size": 1000})
    for cost in ("much", None, {}, {"amount": -1, "currency": "USD"}, {"amount": float("nan"), "currency": "USD"},
                 {"amount": True, "currency": "USD"}, {"amount": 1, "currency": ""}, {"amount": 1, "currency": "x" * 21}):
        assert reported({**ok, "cost": cost})[0] is None
    for used, size in ((1, 0), ("x", None), (-1, 10), (True, 10)):
        assert reported({**ok, "used": used, "size": size})[1] is None


def runs(dock):
    """Oldest first."""
    return dock.http.get("/agents/repo/runs").json()["runs"][::-1]


def cost(run):
    return run["spent"] and run["spent"]["cost"]["amount"]


def test_cost_of_each_run_through_the_service(coding):
    start, _, _ = coding
    dock = start()
    dock.send("repo", "c", "spend 0.5")
    dock.send("repo", "c", "spend 0.25")
    dock.stop()
    dock = start()
    *_, end = dock.stream("repo", "c", "spend 1")
    end = end["statusUpdate"]
    assert [cost(run) for run in runs(dock)] == [0.5, 0.25, 1]
    assert end["metadata"]["spent"] == {"cost": {"amount": 1, "currency": "USD"}, "context": {"used": 340, "size": 1000}}
    assert set(end["metadata"]["usage"]) == {"input_tokens", "output_tokens", "cached_tokens"}


def test_failed_stopped_and_asking_runs_keep_their_cost(coding):
    start, _, _ = coding
    dock = start()
    dock.send("repo", "c", "spend 0.5 boom")
    stream = dock.stream("repo", "c", "spend 0.25 hang")
    task = next(stream)["task"]["id"]
    wait_until(lambda: any(r["steps"] for r in dock.http.get("/runs").json()["runs"]))
    dock.rpc("repo", "CancelTask", {"id": task})
    stream.close()
    assert state_of(dock.send("repo", "c", "spend 1 ask")) == "INPUT_REQUIRED"
    dock.send("repo", "c", "yes")
    dock.send("repo", "c", "spend 2")
    assert [(run["status"], cost(run)) for run in runs(dock)] == [
        ("failed", 0.5), ("cancelled", 0.25), ("input_required", None), ("completed", 1), ("completed", 2)]
    assert dock.http.get("/agents/repo/inside").json()["limits"]["paid"] == 3.75  # all of it counts for a limit in money


def test_nonsense_and_silence_show_nothing(coding):
    start, _, _ = coding
    dock = start()
    dock.send("repo", "c", "spend odd")
    dock.send("repo", "c", "hi")
    assert [run["spent"] for run in runs(dock)] == [None, None]
