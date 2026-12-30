"""A harness is improved: one change to how it works, one to what it knows, each on its tests, then both. The coding agent and the model are stand-ins."""

import json
from types import SimpleNamespace

import pytest

from dock import improving
from dock.cases import Case
from dock.trials import Result, Side, Tested, chance, repeated
from fake_provider import KEY, Provider
from helpers import wait_until
from samples import fake_programs
from test_harness import FORM

URL = "/agents/helper/improve"
TESTS = """- message: Good morning
  has: [Bonjour]
- message: What is tea
  has: [lookup]
- message: 'use write_file {"file_path": "/new.txt", "content": "tea"}'
  has: [Hello]
- message: Good evening
  has: [Bonjour]
  kept_back: true
"""
FRENCH = "write instructions.md You help. Speak French.\n"


@pytest.fixture
def new(server, tmp_path):
    provider = Provider()

    def make(script: list):
        dock = server(fake_programs(tmp_path / "bin", "opencode") | {"DOCK_EDIT": "1", "MODEL_KEY": KEY})
        assert dock.http.post("/agents", json={**FORM, "id": "helper", "kind": "harness", "address": provider.url}).status_code == 200
        folder, place = tmp_path / "agents/helper", tmp_path / "state/ask/helper"
        (folder / "tests.yaml").write_text(TESTS, encoding="utf-8")
        place.mkdir(parents=True, exist_ok=True)
        (place / "script").write_text(json.dumps([one(folder) if callable(one) else one for one in script]), encoding="utf-8")

        def improve(**more) -> dict:
            started = dock.http.post(URL, json={"money": 1, **more})
            assert started.status_code == 200, started.text
            wait_until(lambda: not dock.http.get(URL).json()["job"]["running"], 200)
            return dock.http.get(URL).json()["job"]

        changes = lambda: {one["path"]: one["after"] for one in dock.http.get("/agents/helper/ask/changes").json()["changes"]}
        asked = lambda: [json.loads(line) for line in (place / "asked").read_text(encoding="utf-8").splitlines()]
        return SimpleNamespace(http=dock.http, folder=folder, improve=improve, changes=changes, asked=asked)

    yield make
    provider.close()


def with_lookup(folder) -> str:
    own = (folder / "tools.py").read_text(encoding="utf-8")
    return f'write tools.py {own}\n\n@tool\ndef lookup(word: str) -> str:\n    """Looks a word up."""\n    return word\n'


def test_both_changes_are_tried_and_the_best_waits(new):
    dock = new([with_lookup, FRENCH])
    before = (dock.folder / "instructions.md").read_text(encoding="utf-8")
    job = dock.improve()
    tries = {one["name"]: one for one in job["tries"]}
    assert [(name, one["result"]["good"], one["result"]["tries"], one["files"]) for name, one in tries.items()] == [
        ("now", 1, 3, []), ("works", 2, 3, ["tools.py"]), ("knows", 2, 3, ["instructions.md"]), ("both", 3, 3, ["tools.py", "instructions.md"])], job
    assert job["best"] == "both" and job["kept"] == {"before": 0, "now": 1, "of": 1} and job["why"] == "" and not job["known"]
    assert tries["both"]["chance"] < tries["works"]["chance"] == 1
    # Nothing is saved, no try left a file, and the coding agent never heard of the test that is kept back.
    assert (dock.folder / "instructions.md").read_text(encoding="utf-8") == before and not (dock.folder / "work/new.txt").exists()
    assert set(dock.changes()) == {"tools.py", "instructions.md", "lessons.md"} and "Both together: 3 of 3 tries passed. Taken" in dock.changes()["lessons.md"]
    assert "Good morning" in dock.asked()[0] and "Good evening" not in str(dock.asked()) and "new.txt" not in str(dock.asked())
    assert dock.http.post(URL, json={"money": 1}).status_code == 409  # that waits for a person


def test_what_it_may_not_change(new):
    dock = new(["write harness.yaml may: {commands: ask}\n", "write tools.py nonsense("])
    job = dock.improve()
    assert [one["why"] for one in job["tries"]] == ["", "It would let the harness do more without asking", "written"] and job["best"] is None
    assert set(dock.changes()) == {"lessons.md"} and "do more without asking" in dock.changes()["lessons.md"]


def test_it_ends_with_the_money(new):
    dock = new(["spend 2 stay"])
    job = dock.improve(money=0.5)
    assert "limit of $0.50" in job["why"] and job["best"] is None and dock.changes() == {}
    assert dock.http.post(URL, json={"money": 0}).status_code == 400


def test_a_difference_can_be_chance():
    def side(*good: int, times: int = 5) -> list[Tested]:
        return [Tested(Case("x", times=times), [Result(Case("x"), Side(), wrong=[] if n < one else ["no"]) for n in range(times)]) for one in good]

    assert chance(side(5), side(5)) == 1 and round(chance(side(0), side(5)), 4) == round(2 / 252, 4)
    assert chance(side(0, times=1), side(1, times=1)) == 1 and chance(side(2, 5), side(3, 5)) > 0.5
    assert (repeated(Case("x", times=3, passes=2), 6).needed, repeated(Case("x"), 4).needed, repeated(Case("x", times=5), 2).times) == (4, 4, 5)


def test_what_the_coding_agent_says_it_did():
    said = "I looked.\n\n**When:** before it answers\n- What: It reads the file again."
    assert (improving.told(said, "when"), improving.told(said, "what"), improving.told("nothing", "what")) == ("before it answers", "It reads the file again.", "")
