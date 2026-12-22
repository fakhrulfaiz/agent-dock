"""What the service keeps about runs, apart from any agent."""

import sqlite3

from dock.ledger import Ledger


def test_runs_stay_in_order_when_the_clock_goes_back(tmp_path, monkeypatch):
    ledger = Ledger(tmp_path / "a.dock.sqlite3")
    for number, now in enumerate((100.0, 50.0, 70.0)):
        monkeypatch.setattr("dock.ledger.time.time", lambda now=now: now)
        ledger.accept(str(number), "c", str(number), [str(number)], f"m{number}")
        ledger.finish(str(number), "completed", "")
    assert [r["message"] for r in ledger.history()] == ["m2", "m1", "m0"]
    assert [r["message"] for r in ledger.runs_in("c")] == ["m0", "m1", "m2"]


def test_an_older_file_is_copied_before_its_tables_change(tmp_path):
    file = tmp_path / "a.dock.sqlite3"
    db = sqlite3.connect(file)
    db.executescript("CREATE TABLE runs (id TEXT PRIMARY KEY, context TEXT, task TEXT, status TEXT, output TEXT); INSERT INTO runs VALUES ('1', 'c', 't', 'completed', 'hi')")
    db.close()
    for _ in range(2):  # the second time nothing changes, so there is no second copy
        ledger = Ledger(file)
        ledger.close()
    [copy] = (tmp_path / "before-update").iterdir()
    db = sqlite3.connect(copy)
    assert copy.name.startswith("a.dock.sqlite3.") and db.execute("SELECT output FROM runs").fetchall() == [("hi",)]
    assert len(db.execute("PRAGMA table_info(runs)").fetchall()) == 5
    db.close()
    fresh = Ledger(tmp_path / "b.dock.sqlite3")  # a new one has nothing to lose
    fresh.close()
    assert len(list((tmp_path / "before-update").iterdir())) == 1
