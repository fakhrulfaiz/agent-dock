"""Finding runs again, and what they come to."""

import sqlite3

import pytest

from dock import past
from dock.apps import Apps
from dock.ledger import HISTORY, Ledger
from helpers import write_agent

PAID = {"cost": {"amount": 0.5, "currency": "USD"}, "context": None}


@pytest.fixture
def book(tmp_path, monkeypatch):
    """(the ledger, a function that keeps one run: its id, when it began, how long it took)"""
    ledger, clock = Ledger(tmp_path / "a.dock.sqlite3"), [0.0]
    monkeypatch.setattr("dock.ledger.time.time", lambda: clock[0])

    def run(name, at=1000.0, took=1.0, status="completed", output="", message="", context=None, usage=None, spent=None, **more):
        clock[0] = at
        ledger.accept(name, context or name, f"task-{name}", [name], message, **more)
        if status:
            clock[0] = at + took
            ledger.finish(name, status, output, usage, spent=spent)

    yield ledger, run
    ledger.close()


def names(ledger, **asked):
    return [run["id"] for run in past.listed(ledger.path, {name: str(value) for name, value in asked.items()})["runs"]]


def test_words_are_found_as_a_person_types_them(book):
    ledger, run = book
    run("sale", message="50% off", output="Bought TEA in Örebro")
    run("plain", message="500 off", output="file_name")
    run("other", message="fileXname", output="nothing")
    assert names(ledger, q="50%") == ["sale"] and names(ledger, q="file_name") == ["plain"]
    assert names(ledger, q="örebro 50%") == ["sale"]  # each word, in the message or the reply
    assert names(ledger, q="örebro 500") == []


def test_older_runs_come_page_by_page_while_new_ones_arrive(book):
    ledger, run = book
    for i in range(HISTORY + 20):
        run(f"r{i}", message="tea", output=f"reply {i}.", model="big" if i % 2 else "small")
    first = past.listed(ledger.path, {"limit": "100"})
    run("new", message="tea", status=None)
    second = past.listed(ledger.path, {"limit": "100", "before": first["runs"][-1]["id"]})
    third = past.listed(ledger.path, {"limit": "100", "before": second["runs"][-1]["id"]})
    assert [r["id"] for part in (first, second, third) for r in part["runs"]] == [f"r{i}" for i in reversed(range(HISTORY + 20))]
    assert (first["more"], second["more"], third["more"]) == (True, True, False)
    assert names(ledger, limit=1, through="r210") == ["new", *(f"r{i}" for i in reversed(range(210, HISTORY + 20)))]
    assert names(ledger, model="big", limit=2, before="r5") == ["r3", "r1"]
    # Of the oldest only the reply is left, and that is what is found and shown.
    assert "r3" not in names(ledger, q="tea", limit=500) and names(ledger, q="3.") [-1] == "r3"
    oldest = past.one(ledger.path, "r3")
    assert (oldest["kept"], oldest["message"], oldest["output"], oldest["took"], oldest["steps"]) == (False, None, "reply 3.", 1, [])


def test_a_question_waits_until_its_conversation_goes_on(book):
    ledger, run = book
    run("asks", status="input_required", context="c")
    run("asks-too", status="input_required", context="d")
    assert names(ledger, status="input_required") == ["asks-too", "asks"]
    run("answer", context="c", status=None)
    ledger.stop_waiting("task-asks-too")
    assert (names(ledger, status="answered"), names(ledger, status="cancelled"), names(ledger, status="running")) == (["asks"], ["asks-too"], ["answer"])
    assert names(ledger, status="input_required") == []


def test_totals_say_what_is_not_known(book):
    ledger, run = book
    usage = {"input_tokens": 100, "output_tokens": 10, "cached_tokens": 40}
    for i in range(20):
        run(f"r{i}", at=1000 + i, took=i + 1, usage=usage, spent=PAID if i < 5 else None, status="failed" if i == 7 else "completed", source=("page", None))
    ledger.refuse("no", "x", "x", "hi", "Needs a key")  # the agent never saw it: no time, and nothing to pay
    run("now", at=2000, status=None, source=("app:1", "Shop"))
    found = past.totals(ledger.path, {"days": "1000,1010,2000"})
    about = found["totals"]
    assert (about["runs"], about["failed"], about["running"], about["worked"]) == (22, 2, 1, 20)
    assert (about["median"], about["slow"]) == (10.5, 19)
    assert about["usage"] == {"input_tokens": 2000, "output_tokens": 200, "cached_tokens": 800} and about["costs"] == [{"currency": "USD", "amount": 2.5, "runs": 5}]
    assert [(day["runs"], day["failed"], day["costs"]) for day in found["days"]] == [(10, 1, {"USD": 2.5}), (11, 1, {}), (1, 0, {})]
    assert found["choices"]["from"] == [{"id": "app:1", "name": "Shop"}, {"id": "page", "name": None}, {"id": "unknown", "name": None}]
    assert past.totals(ledger.path, {"from": "app:1", "days": "1000"})["totals"]["runs"] == 1


def test_a_file_of_an_older_version_gets_its_numbers(tmp_path):
    file = tmp_path / "a.dock.sqlite3"
    db = sqlite3.connect(file)
    db.executescript("""
        CREATE TABLE runs (id TEXT PRIMARY KEY, context TEXT, task TEXT, status TEXT, output TEXT, started REAL, ended REAL, message TEXT, usage TEXT, spent TEXT, caller TEXT);
        CREATE TABLE owners (context TEXT PRIMARY KEY, app TEXT);
        INSERT INTO owners VALUES ('of-app', '7');
        INSERT INTO runs VALUES ('oldest', 'c', 't0', 'completed', 'tea', NULL, 50, NULL, NULL, NULL, NULL);
        INSERT INTO runs VALUES ('app', 'of-app', 't1', 'completed', 'x', 100, 104, 'hi', '{"input_tokens": 5, "output_tokens": 2}', '{"cost": {"amount": 0.1, "currency": "USD"}}', NULL);
        INSERT INTO runs VALUES ('asked', 'd', 't2', 'completed', 'x', 200, 202, 'hi', NULL, NULL, '{"agent": "boss", "name": "Boss"}');
    """)
    db.close()
    for _ in range(2):
        ledger = Ledger(file)
        found = past.totals(file, {})
        assert (found["totals"]["runs"], found["totals"]["timed"], found["totals"]["median"], found["totals"]["counted"]) == (3, 2, 3, 1)
        assert [(run["id"], run["started"], run["took"], run["source"]) for run in past.listed(file, {})["runs"]] == [
            ("asked", 200, 2, "agent:boss"), ("app", 100, 4, "app:7"), ("oldest", 50, None, "unknown")]
        ledger.close()


def test_the_service_knows_who_asked_and_sends_nothing_twice(server, tmp_path):
    write_agent(tmp_path / "agents", "echo", """
        from typing import TypedDict
        from langgraph.graph import END, START, StateGraph
        class State(TypedDict):
            text: str
        builder = StateGraph(State)
        builder.add_node("say", lambda state: {"text": "tea"})
        builder.add_edge(START, "say")
        builder.add_edge("say", END)
    """, "input: text\noutput: text\n")
    dock = server()
    _, token = Apps(tmp_path / "state").add("Shop", ["echo"])
    app = {"authorization": f"Bearer {token}"}
    assert dock.http.post("/agents/echo/invoke", json={"input": "one", "conversation": "a"}, headers=app).status_code == 200
    dock.http.post("/agents/echo/invoke", json={"input": "two"})
    dock.send("echo", "c", "three")
    first = dock.http.get("/agents/echo/runs").json()
    assert [(run["message"], run["source"].partition(":")[0], run["source_name"]) for run in first["runs"]] == [("three", "a2a", None), ("two", "json", None), ("one", "app", "Shop")]
    assert dock.http.get("/agents/echo/runs", params={"mark": first["mark"]}).json() == {"mark": first["mark"], "same": True}
    assert dock.http.get("/agents/echo/runs/totals").json()["totals"]["runs"] == 3
    for path in ("runs", "runs/totals"):
        assert dock.http.get(f"/agents/echo/{path}", headers=app).status_code == 403
    assert dock.http.get("/agents/echo/runs", params={"since": "soon"}).status_code == 400
