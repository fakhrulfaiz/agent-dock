"""A harness is improved: one change to how it works, one to what it knows, each on its tests, then both. The coding agent and the model are stand-ins."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from dock import cli, improving
from dock.agents import load_agent
from dock.cases import Case
from dock.trials import Result, Side, Tested, chance, repeated
from fake_provider import KEY, Provider
from helpers import TOKEN, wait_until
from samples import fake_programs
from test_connect import Client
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
    assert dock.http.post(URL, json={"money": 1, "rounds": "bad"}).status_code == 400


def test_a_difference_can_be_chance():
    def side(*good: int, times: int = 5) -> list[Tested]:
        return [Tested(Case("x", times=times), [Result(Case("x"), Side(), wrong=[] if n < one else ["no"]) for n in range(times)]) for one in good]

    assert chance(side(5), side(5)) == 1 and round(chance(side(0), side(5)), 4) == round(2 / 252, 4)
    assert chance(side(0, times=1), side(1, times=1)) == 1 and chance(side(2, 5), side(3, 5)) > 0.5
    assert (repeated(Case("x", times=3, passes=2), 6).needed, repeated(Case("x"), 4).needed, repeated(Case("x", times=5), 2).times) == (4, 4, 5)


def test_what_the_coding_agent_says_it_did():
    said = "I looked.\n\n**When:** before it answers\n- What: It reads the file again."
    assert (improving.told(said, "when"), improving.told(said, "what"), improving.told("nothing", "what")) == ("before it answers", "It reads the file again.", "")


def run_fake_improve(
    monkeypatch,
    tmp_path: Path,
    *,
    rounds: int = 1,
    money: float = 10.0,
    round_outcomes: list[dict],
    baseline_visible: tuple[int, int] | None = None,
    baseline_held_out: tuple[int, int] | None = None,
):
    """Runs Improver against a minimal fake harness and monkeypatched attempt_all."""
    agent_dir = tmp_path / "agents" / "helper"
    copy_dir = tmp_path / "copy"
    agent_dir.mkdir(parents=True)
    copy_dir.mkdir(parents=True)
    (agent_dir / "agent.yaml").write_text("name: Helper\nframework: deepagents\nentry: harness:agent\n", encoding="utf-8")
    (agent_dir / "harness.yaml").write_text("may: {read: allow, change: ask, commands: off}\n", encoding="utf-8")
    (agent_dir / "harness.py").write_text("agent = None\n", encoding="utf-8")
    (agent_dir / "tools.py").write_text("TOOLS = []\n", encoding="utf-8")
    (agent_dir / "instructions.md").write_text("v0", encoding="utf-8")

    vis_total = baseline_visible[1] if baseline_visible else round_outcomes[0]["visible"][1]
    held_total = baseline_held_out[1] if baseline_held_out else (round_outcomes[0]["held_out"][1] if "held_out" in round_outcomes[0] else 0)
    vis_base_good = baseline_visible[0] if baseline_visible else 1
    held_base_good = baseline_held_out[0] if baseline_held_out else held_total

    tests_yaml = [f"- message: vis-{i}\n  has: [ok]\n" for i in range(vis_total)]
    tests_yaml += [f"- message: held-{i}\n  has: [ok]\n  kept_back: true\n" for i in range(held_total)]
    (agent_dir / "tests.yaml").write_text("".join(tests_yaml), encoding="utf-8")

    for name in ("agent.yaml", "harness.yaml", "harness.py", "tools.py", "instructions.md"):
        (copy_dir / name).write_text((agent_dir / name).read_text(encoding="utf-8"), encoding="utf-8")

    agent = load_agent(tmp_path / "agents", "helper")
    assert agent is not None and agent.problem is None

    class FakeHelper:
        def copy_of(self, _agent):
            return copy_dir

        def packages_of(self, _agent):
            return copy_dir

        def load(self, _root, _agent_id):
            return SimpleNamespace(name="opencode", model="fake")

        async def host(self, _agent):
            return SimpleNamespace()

        def busy(self, _agent):
            return False

        def state(self, _agent):
            return {"choice": "opencode"}

        def changes(self, _agent):
            found = []
            for path in sorted({p.relative_to(copy_dir).as_posix() for p in copy_dir.rglob("*") if p.is_file()}):
                orig = agent_dir / path
                after_text = (copy_dir / path).read_text(encoding="utf-8")
                before_text = orig.read_text(encoding="utf-8") if orig.is_file() else ""
                if not orig.is_file() or after_text != before_text:
                    found.append({"path": path, "before": before_text, "after": after_text})
            return {"changes": found, "clash": None}

        def restore(self, _agent, kept):
            existing = {p.relative_to(copy_dir).as_posix(): p for p in copy_dir.rglob("*") if p.is_file()}
            for path in existing.keys() - kept.keys():
                existing[path].unlink()
            for path, text in kept.items():
                target = copy_dir / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")

        async def check(self, _agent):
            return {"ok": True}

    class FakeMender:
        closed = False

        def running(self, _agent_id):
            return False

        async def ask(self, job, _agent, _entry, limit, text, _name, _longest):
            idx = max(0, getattr(job, "round", 1) - 1)
            outcome = round_outcomes[idx] if idx < len(round_outcomes) else {}
            if outcome.get("ask_limit"):
                job.cost = (job.cost or 0.0) + limit
                return "limit", ""
            if coding_cost := outcome.get("coding_cost"):
                job.cost = (job.cost or 0.0) + coding_cost
                if job.cost >= limit:
                    return "limit", ""
            kind = "knows" if "what it knows" in text else "works"
            applied = False
            for change in outcome.get("changes", []):
                if improving.allowed(kind, change["path"]):
                    target = copy_dir / change["path"]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(change["text"], encoding="utf-8")
                    applied = True
            return "completed", "When: answering\nWhat: updated" if applied else "No change needed"

    async def fake_attempt_all(_agent, results, _root, _servers):
        for res in results:
            outcome = None
            if res.side.changed:
                # Pick the outcome matching the latest round whose changes match res.side.changes
                for item in round_outcomes:
                    if all(any(c["path"] == ch["path"] and c["after"] == ch["text"] for c in res.side.changes) for ch in item.get("changes", [])) and item.get("changes"):
                        outcome = item
            if res.case.kept_back:
                idx = int(res.case.message.split("-")[1])
                good = outcome["held_out"][0] if outcome and "held_out" in outcome else held_base_good
                cost = (outcome or {}).get("held_out_cost", 0.0)
            else:
                idx = int(res.case.message.split("-")[1])
                good = outcome["visible"][0] if outcome else vis_base_good
                cost = (outcome or {}).get("test_cost", 0.0)
            res.state = "completed"
            res.seconds = 0.01
            res.cost = {"amount": cost, "currency": "USD"}
            res.wrong = [] if idx < good else ["mismatch"]

    monkeypatch.setattr(improving, "attempt_all", fake_attempt_all)

    async def fake_change(fn, *args):
        return fn(*args)

    async def run():
        improver = improving.Improver(FakeMender(), FakeHelper(), fake_change, tmp_path / "state", SimpleNamespace())
        improver.start(agent, money=money, times=1, rounds=rounds)
        job = improver.jobs[agent.id]
        await job.task
        return job

    return asyncio.run(run())


def test_multi_round_improve_stops_on_held_out_regression_and_keeps_round1(monkeypatch, tmp_path):
    # Round 1 improves visible + held-out; Round 2 improves visible but regresses held-out
    job = run_fake_improve(
        monkeypatch,
        tmp_path,
        rounds=3,
        round_outcomes=[
            {"visible": (2, 3), "held_out": (2, 2), "changes": [{"path": "instructions.md", "text": "v1"}]},
            {"visible": (3, 3), "held_out": (1, 2), "changes": [{"path": "instructions.md", "text": "v2"}]},
        ],
    )
    assert job.round == 2
    assert job.rounds == 3
    assert job.best == "round-1"
    assert (tmp_path / "copy" / "instructions.md").read_text(encoding="utf-8") == "v1"
    assert len(job.history) == 2
    assert job.history[0]["accepted"] is True
    assert job.history[1]["accepted"] is False


def test_multi_round_improve_stops_on_budget_guard_and_keeps_round1(monkeypatch, tmp_path):
    # Round 1 succeeds within budget; Round 2 exceeds money budget and must be discarded
    job = run_fake_improve(
        monkeypatch,
        tmp_path,
        rounds=3,
        money=1.0,
        round_outcomes=[
            {"visible": (2, 3), "held_out": (2, 2), "coding_cost": 0.4, "changes": [{"path": "instructions.md", "text": "v1"}]},
            {"visible": (3, 3), "held_out": (2, 2), "coding_cost": 0.8, "changes": [{"path": "instructions.md", "text": "v2"}]},
        ],
    )
    assert job.round == 2
    assert job.best == "round-1"
    assert "limit of $1.00" in job.why
    assert (tmp_path / "copy" / "instructions.md").read_text(encoding="utf-8") == "v1"


def test_multi_round_improve_clamps_rounds_and_advances_until_all_pass(monkeypatch, tmp_path):
    # Clamps rounds=10 -> 5; advances Round 1 -> Round 2 where all visible tests pass; records lessons
    job = run_fake_improve(
        monkeypatch,
        tmp_path,
        rounds=10,
        round_outcomes=[
            {"visible": (2, 3), "held_out": (2, 2), "changes": [{"path": "instructions.md", "text": "v1"}]},
            {"visible": (3, 3), "held_out": (2, 2), "changes": [{"path": "tools.py", "text": "TOOLS = ['x']\n"}]},
            {"visible": (3, 3), "held_out": (2, 2), "changes": [{"path": "instructions.md", "text": "v3"}]},
        ],
    )
    assert job.rounds == 5
    assert job.round == 2
    assert job.best == "round-2"
    assert (tmp_path / "copy" / "instructions.md").read_text(encoding="utf-8") == "v1"
    assert (tmp_path / "copy" / "tools.py").read_text(encoding="utf-8") == "TOOLS = ['x']\n"
    lessons = (tmp_path / "copy" / "lessons.md").read_text(encoding="utf-8")
    assert lessons.count("## ") == 2
    assert len(job.history) == 2 and all(entry["accepted"] for entry in job.history)
    page = job.for_page()
    assert page["round"] == 2 and page["rounds"] == 5 and len(page["history"]) == 2


def test_multi_round_improve_stops_when_round2_does_not_improve(monkeypatch, tmp_path):
    job = run_fake_improve(
        monkeypatch,
        tmp_path,
        rounds=4,
        round_outcomes=[
            {"visible": (2, 3), "held_out": (2, 2), "changes": [{"path": "instructions.md", "text": "v1"}]},
            {"visible": (2, 3), "held_out": (2, 2), "changes": [{"path": "tools.py", "text": "TOOLS = ['noop']\n"}]},
        ],
    )
    assert job.round == 2
    assert job.best == "round-1"
    assert (tmp_path / "copy" / "instructions.md").read_text(encoding="utf-8") == "v1"
    assert (tmp_path / "copy" / "tools.py").read_text(encoding="utf-8") == "TOOLS = []\n"


def test_multi_round_improve_stops_when_round2_exceeds_budget_during_held_out(monkeypatch, tmp_path):
    # Round 1 succeeds; Round 2 improves visible tests (3/3) then exceeds budget during held-out checks
    job = run_fake_improve(
        monkeypatch,
        tmp_path,
        rounds=3,
        money=1.0,
        round_outcomes=[
            {"visible": (2, 3), "held_out": (2, 2), "coding_cost": 0.2, "test_cost": 0.02, "held_out_cost": 0.02, "changes": [{"path": "instructions.md", "text": "v1"}]},
            {"visible": (3, 3), "held_out": (2, 2), "coding_cost": 0.1, "test_cost": 0.02, "held_out_cost": 0.3, "changes": [{"path": "instructions.md", "text": "v2"}]},
        ],
    )
    assert job.round == 2
    assert job.best == "round-1"
    assert "limit of $1.00" in job.why
    assert (tmp_path / "copy" / "instructions.md").read_text(encoding="utf-8") == "v1"
    assert job.history[0]["accepted"] is True
    assert job.history[1]["accepted"] is False


def test_mcp_improve_agent_gated_by_edit(server):
    dock = server()
    assert "improve_agent" not in Client(dock).tools()


def test_mcp_improve_agent_start_and_status(new):
    dock = new([with_lookup, FRENCH])
    mcp = Client(dock)
    assert "improve_agent" in mcp.tools()
    before = (dock.folder / "instructions.md").read_text(encoding="utf-8")

    status = mcp.call("improve_agent", agent="helper", action="status")
    assert "running" in status and status["running"] is False

    started = mcp.call("improve_agent", agent="helper", action="start", rounds=1, money=1.0)
    assert "running" in started
    done = wait_until(lambda: (s := mcp.call("improve_agent", agent="helper", action="status")) and not s["running"] and s, 200)
    assert done["best"] == "both"
    assert (dock.folder / "instructions.md").read_text(encoding="utf-8") == before

    applied = mcp.call("improve_agent", agent="helper", action="apply")
    assert applied["applied"] is True and "instructions.md" in applied["files"]
    assert "Speak French." in (dock.folder / "instructions.md").read_text(encoding="utf-8")


def test_mcp_improve_agent_stop(new):
    dock = new(["spend 2 stay"])
    mcp = Client(dock)
    mcp.call("improve_agent", agent="helper", action="start", rounds=2, money=1.0)
    stopped = mcp.call("improve_agent", agent="helper", action="stop")
    assert stopped["running"] is False


def test_cli_improve_parses_rounds_and_money():
    args = cli.parser().parse_args(["improve", "helper", "--rounds", "3", "--money", "5"])
    assert args.agent == "helper" and args.rounds == 3 and args.money == 5.0 and args.apply is False
    args_apply = cli.parser().parse_args(["improve", "helper", "--apply"])
    assert args_apply.agent == "helper" and args_apply.rounds == 1 and args_apply.money == 2.0 and args_apply.apply is True


def test_cli_improve_polls_without_apply(new, monkeypatch, capsys):
    dock = new([with_lookup, FRENCH])
    before = (dock.folder / "instructions.md").read_text(encoding="utf-8")
    monkeypatch.setenv("DOCK_URL", str(dock.http.base_url))
    monkeypatch.setenv("DOCK_TOKEN", TOKEN)

    rc = cli.improve("helper", rounds=1, money=1.0, apply=False, poll_interval=0.05)
    out = capsys.readouterr().out
    assert rc == 0
    assert "Round 1" in out and "instructions.md" in out and "tools.py" in out
    assert (dock.folder / "instructions.md").read_text(encoding="utf-8") == before


def test_cli_improve_with_apply_saves_changes(new, monkeypatch, capsys):
    dock = new([with_lookup, FRENCH])
    monkeypatch.setenv("DOCK_URL", str(dock.http.base_url))
    monkeypatch.setenv("DOCK_TOKEN", TOKEN)

    rc = cli.improve("helper", rounds=1, money=1.0, apply=True, poll_interval=0.05)
    out = capsys.readouterr().out
    assert rc == 0
    assert "Applied" in out
    assert "Speak French." in (dock.folder / "instructions.md").read_text(encoding="utf-8")


def test_cli_improve_requires_token(monkeypatch, capsys):
    monkeypatch.delenv("DOCK_TOKEN", raising=False)
    assert cli.improve("helper") == 1
    assert "DOCK_TOKEN" in capsys.readouterr().err


def test_cli_improve_apply_uses_waiting_changes_without_new_run(new, monkeypatch, capsys):
    dock = new([with_lookup, FRENCH])
    monkeypatch.setenv("DOCK_URL", str(dock.http.base_url))
    monkeypatch.setenv("DOCK_TOKEN", TOKEN)

    assert cli.improve("helper", rounds=1, money=1.0, apply=False, poll_interval=0.05) == 0
    assert "Re-run with --apply" in capsys.readouterr().out
    asked_before = len(dock.asked())

    # Re-running with --apply saves the waiting changes without starting a new improve run.
    assert cli.improve("helper", rounds=1, money=1.0, apply=True, poll_interval=0.05) == 0
    assert "Applied" in capsys.readouterr().out
    assert len(dock.asked()) == asked_before
    assert "Speak French." in (dock.folder / "instructions.md").read_text(encoding="utf-8")


def test_improve_apply_refuses_lessons_only_when_no_winner(new, monkeypatch, capsys):
    dock = new(["write harness.yaml may: {commands: ask}\n", "write tools.py nonsense("])
    job = dock.improve()
    assert job["best"] is None
    assert set(dock.changes()) == {"lessons.md"}

    mcp = Client(dock)
    with pytest.raises(Exception, match="No winning improvement"):
        mcp.call("improve_agent", agent="helper", action="apply")

    monkeypatch.setenv("DOCK_URL", str(dock.http.base_url))
    monkeypatch.setenv("DOCK_TOKEN", TOKEN)
    assert cli.improve("helper", rounds=1, money=1.0, apply=True, poll_interval=0.05) == 0
    assert "No winning improvement" in capsys.readouterr().out
    assert not (dock.folder / "lessons.md").exists()

