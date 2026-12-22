"""How long an agent may work on one message, and how many tokens it may use in a day."""

import pytest

from dock.ledger import CUT_OFF
from dock.limits import Book, Limits, read
from fake_provider import KEY
from helpers import reply_of, said, state_of, wait_until
from samples import write_sample
from test_connections import FUNCTION, function, last_run, provider  # noqa: F401 - fixtures

OVER = "Sample has used its 25 tokens for today. It goes on tomorrow, or with a higher limit in its settings"


def limited(tmp_path, text: str) -> None:
    file = tmp_path / "agents/sample/agent.yaml"
    file.write_text(file.read_text(encoding="utf-8") + text, encoding="utf-8")


def test_two_calls_at_once_do_not_both_get_the_last_tokens(tmp_path):
    book = Book()
    book.open(tmp_path)
    budget = book.budget("a", 100)
    first = budget.reserve(60)
    first.settle(90)
    last = budget.reserve(20)
    assert last and budget.reserve(20) is None and book.budget("b", 100).reserve(20)
    last.settle(5)  # it took less than it could have
    last.settle(5)  # and counts once
    assert book.used("a") == 95 and budget.reserve(500)  # one that fits in part may still go
    again = Book()
    again.open(tmp_path)
    assert again.used("a") == 95 and again.used("b") == 0


def test_an_agent_in_a_loop_is_refused_at_its_next_call(function, provider, tmp_path):
    limited(tmp_path, "limits: {tokens: 25}\n")
    dock = function()
    looped = dock.send("sample", "c", "loop")
    assert (state_of(looped), said(looped)) == ("FAILED", OVER)
    assert len(provider.asked) == 3 and last_run(dock)["usage"]["input_tokens"] == 21  # 10 tokens each: the third began with 5 left
    refused = dock.send("sample", "c", "environment")
    assert (state_of(refused), said(refused)) == ("FAILED", OVER)
    limits = dock.http.get("/agents/sample/inside").json()["limits"]
    assert limits == {"minutes": None, "tokens": 25, "usual": {"minutes": None, "tokens": None}, "used": 30, "checked": "call"}
    dock.stop()

    dock = function()  # a restart does not give new tokens
    assert said(dock.send("sample", "c", "whole")) == OVER
    version = dock.http.get("/agents/sample/files/agent.yaml").json()["version"]
    assert dock.http.put("/agents/sample/settings", json={"version": version, "values": {"limits": {"tokens": 100}}}).status_code == 200
    assert reply_of(dock.send("sample", "c", "whole")) == "Hello there"


def test_an_answer_that_was_not_counted_costs_a_guess(function, tmp_path):
    limited(tmp_path, "limits: {tokens: 100000}\n")
    dock = function()
    dock.send("sample", "c", "secretly")
    assert 10 < dock.http.get("/agents/sample/inside").json()["limits"]["used"] < 1000


def test_limits_for_agents_that_have_none_of_their_own(function, tmp_path):
    dock = function(DOCK_DAY_TOKENS="5", DOCK_RUN_MINUTES="7")
    limits = dock.http.get("/agents/sample/inside").json()["limits"]
    assert (limits["minutes"], limits["tokens"], limits["usual"]) == (None, None, {"minutes": 7, "tokens": 5})
    dock.send("sample", "c", "whole")
    assert "used its 5 tokens" in said(dock.send("sample", "c", "whole"))
    limited(tmp_path, "limits: {tokens: 0}\n")
    assert reply_of(dock.send("sample", "c", "whole")) == "Hello there"


def test_what_agent_yaml_may_say():
    assert read({"minutes": 10, "tokens": 200000}) == Limits(10, 200000) and read(None) == Limits(None, None)
    for wrong in ([], 5, {"hours": 1}, {"minutes": -1}, {"tokens": 1.5}, {"tokens": True}, {"minutes": float("nan")}):
        with pytest.raises(ValueError, match="limits in agent.yaml"):
            read(wrong)


def test_a_run_cut_off_by_a_sudden_stop_says_so_and_does_not_start_again(server, tmp_path):
    directory = write_sample("python", tmp_path / "agents")
    dock = server()
    events = dock.stream("sample", "c", "hang", message_id="m")
    task = next(events)["task"]["id"]
    wait_until(lambda: (directory / "lines").exists())
    dock.process.kill()
    dock.process.wait(15)

    dock = server()
    [run] = dock.http.get("/recent").json()["runs"]
    assert (run["status"], run["output"], run["ended"]) == ("failed", CUT_OFF, None)
    assert said(dock.rpc("sample", "GetTask", {"id": task})["result"]) == CUT_OFF
    assert dock.http.get("/runs").json()["runs"] == [] and (directory / "lines").read_text().count("start") == 1
