"""How long an agent may work on one message, how many tokens it may use in a day, and how much money in a month."""

import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest

from dock.ledger import CUT_OFF
from dock.limits import Book, Full, Gate, Limits, read
from dock.prices import AS_OF, SHIPPED, Price, Prices, typed
from fake_provider import KEY
from helpers import reply_of, said, state_of, wait_until, write_agent
from samples import write_sample
from test_connections import FUNCTION, function, last_run, provider  # noqa: F401 - fixtures

COUNTS = """
from typing import TypedDict
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.graph import END, START, StateGraph

class Counting(BaseChatModel):
    @property
    def _llm_type(self):
        return "counting"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        usage = {"input_tokens": 20, "output_tokens": 3, "total_tokens": 23}
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="ok", usage_metadata=usage))])

class State(TypedDict):
    text: str

async def work(state):
    return {"text": (await Counting().ainvoke("count me")).content}

builder = StateGraph(State)
builder.add_node("Work", work)
builder.add_edge(START, "Work")
builder.add_edge("Work", END)
"""


def write_with_usage(agents) -> None:
    write_agent(agents, "sample", COUNTS, "model: m\n")


OVER = "Sample has used its 25 tokens for today. It goes on tomorrow, or with a higher limit in its settings"


def limited(tmp_path, text: str) -> None:
    file = tmp_path / "agents/sample/agent.yaml"
    file.write_text(file.read_text(encoding="utf-8") + text, encoding="utf-8")


def test_two_calls_at_once_do_not_both_get_the_last_tokens(tmp_path):
    book = Book()
    book.open(tmp_path)
    budget = book.budget("a", Limits(tokens=100))
    ask = lambda tokens, of=budget: of.reserve({"input_tokens": tokens, "output_tokens": 0}, "m")  # noqa: E731
    took = lambda tokens: {"input_tokens": tokens, "output_tokens": 0}  # noqa: E731
    first = ask(60)
    first.settle(took(90))
    last = ask(20)
    assert last and budget.problem() and ask(20, book.budget("b", Limits(tokens=100)))
    last.settle(took(5))  # it took less than it could have
    last.settle(took(5))  # and counts once
    assert book.used("a") == 95 and not budget.problem() and ask(500)  # one that fits in part may still go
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
    assert limits == {"minutes": None, "tokens": 25, "money": None, "at_once": None, "waiting": None, "usual": {"minutes": None, "tokens": None, "money": None, "at_once": 4, "waiting": None}, "used": 30, "paid": 0, "checked": "call"}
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
    assert (limits["minutes"], limits["tokens"], limits["usual"]) == (None, None, {"minutes": 7, "tokens": 5, "money": None, "at_once": 4, "waiting": None})
    dock.send("sample", "c", "whole")
    assert "used its 5 tokens" in said(dock.send("sample", "c", "whole"))
    limited(tmp_path, "limits: {tokens: 0}\n")
    assert reply_of(dock.send("sample", "c", "whole")) == "Hello there"


def test_a_budget_in_money(function, provider, tmp_path):
    limited(tmp_path, "limits: {money: 0.05}\n")
    dock = function()
    warning = lambda: dock.http.get("/agents").json()["agents"][0]["warning"]  # noqa: E731
    unknown = dock.send("sample", "c", "whole")
    assert said(unknown) == "There is no price for the model m, so the limit in money of Sample cannot be checked. Set the price under Keys and accounts"
    assert provider.asked == []
    listed = dock.http.get("/prices").json()
    assert (listed["prices"], listed["unknown"], listed["as_of"]) == ([], ["m"], AS_OF)
    assert any(one["model"] == "deepseek-flash" for one in listed["shipped"])

    # Of 7 tokens asked 2 were known already. 5 × 1000 + 2 × 100 + 3 × 5000, for a million.
    price = {"model": "m", "input": 1000, "output": 5000, "cached": 100}
    assert dock.http.put("/prices", json=price).status_code == 200
    listed = dock.http.get("/prices").json()
    assert (listed["prices"], listed["unknown"]) == ([{**price, "from": "page"}], [])
    assert reply_of(dock.send("sample", "c", "whole")) == "Hello there"
    assert last_run(dock)["spent"]["cost"] == {"amount": 0.0202, "currency": "USD"}
    assert round(dock.http.get("/agents/sample/inside").json()["limits"]["paid"], 6) == 0.0202 and warning() is None
    dock.send("sample", "c", "whole")
    assert warning() == "Sample has used 81% of its 0.05 US dollars for this month"
    over = "Sample has used its 0.05 US dollars for this month. It goes on next month, or with a higher limit in its settings"
    looped = dock.send("sample", "c", "loop")
    assert (state_of(looped), said(looped), len(provider.asked), warning()) == ("FAILED", over, 3, over)
    dock.stop()
    dock = function()  # neither the prices nor what was spent goes with a restart
    assert said(dock.send("sample", "c", "whole")) == over
    assert dock.http.request("DELETE", "/prices", json={"model": "m"}).status_code == 200
    assert dock.http.put("/prices", json={**price, "input": -1}).status_code == 400


def test_a_model_is_found_by_its_other_names(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCK_PRICES", "deepseek-flash=0.3/0.5/0.03, gpt-x=1/2")
    prices = Prices()
    prices.open(tmp_path)
    flash = Price(0.3, 0.5, 0.03)
    assert [prices.of(name) for name in ("deepseek-flash", "deepseek/deepseek-flash", "deepseek:deepseek-flash", "Deepseek-Flash-2026-08-01")] == [flash] * 4
    assert prices.of("deepseek-flash-lite") is None and prices.of(None) is None
    prices.put("gpt-x", {"input": 3, "output": 4})
    assert prices.of("models/gpt-x") == Price(3, 4) and prices.of("gpt-x").cost({"input_tokens": 1_000_000, "output_tokens": 500_000, "cached_tokens": 400_000}) == 5
    with pytest.raises(ValueError, match="DOCK_PRICES"):
        typed("deepseek-flash=cheap")


def test_shipped_prices_and_precedence(tmp_path, monkeypatch):
    monkeypatch.delenv("DOCK_PRICES", raising=False)
    book = Prices()
    book.open(tmp_path)
    shipped = SHIPPED["deepseek-flash"]
    assert [book.of(name) for name in ("deepseek-flash", "deepseek/deepseek-flash", "deepseek-flash-2026-08-01")] == [shipped] * 3
    assert book.custom("deepseek-flash") is None
    assert "deepseek-flash" in {one["model"] for one in book.listed()["shipped"]}

    monkeypatch.setenv("DOCK_PRICES", "deepseek-flash=0.15/0.6/0.003")
    book.open(tmp_path)
    assert book.of("deepseek-flash-2026-08-01") == Price(0.15, 0.6, 0.003)
    assert book.custom("deepseek-flash") == Price(0.15, 0.6, 0.003)
    assert "deepseek-flash" not in {one["model"] for one in book.listed()["shipped"]}

    book.put("deepseek-flash", {"input": 0.2, "output": 0.8, "cached": 0.004})
    assert book.of("deepseek/deepseek-flash") == Price(0.2, 0.8, 0.004)
    book.remove("deepseek-flash")
    assert book.of("deepseek-flash") == Price(0.15, 0.6, 0.003)


def test_money_without_a_connection(server, tmp_path):
    """An agent that asks its model itself is counted after each message, with the price of the model it was given."""
    write_with_usage(tmp_path / "agents")
    dock = server({"DOCK_EDIT": "1", "DOCK_PRICES": "m=1000/5000", "DOCK_MONTH_MONEY": "0.03"})
    assert state_of(dock.send("sample", "c", "hi")) == "COMPLETED"
    assert last_run(dock)["spent"]["cost"] == {"amount": 0.035, "currency": "USD"}
    assert said(dock.send("sample", "c", "hi")).startswith("Sample has used its 0.03 US dollars")
    limited(tmp_path, "limits: {money: 1}\n")
    text = (tmp_path / "agents/sample/agent.yaml").read_text(encoding="utf-8")
    (tmp_path / "agents/sample/agent.yaml").write_text(text.replace("model: m\n", "model: other\n"), encoding="utf-8")
    assert dock.http.get("/agents").json()["agents"][0]["warning"] == "There is no price for the model other, so the limit in money of Sample has no effect. Set the price under Keys and accounts"


def test_what_agent_yaml_may_say():
    assert read({"minutes": 10, "tokens": 200000, "money": 2.5}) == Limits(10, 200000, 2.5) and read(None) == Limits(None, None, None)
    for wrong in ([], 5, {"hours": 1}, {"minutes": -1}, {"tokens": 1.5}, {"tokens": True}, {"money": -1}, {"money": "5 USD"}, {"minutes": float("nan")}):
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


TOGETHER = """
import time
from pathlib import Path

def work(message):
    # How many work at the same time as this one. `meet` waits for two others.
    here = Path("here")
    here.mkdir(exist_ok=True)
    me, most = here / message.replace(" ", "-"), 1
    me.touch()
    until = time.monotonic() + (20 if "meet" in message else 1)
    while time.monotonic() < until and most < 3:
        time.sleep(0.05)
        most = max(most, len(list(here.iterdir())))
    time.sleep(0.3)
    me.unlink()
    return str(most)
"""


@pytest.mark.parametrize("kind", ["function", "langgraph"])
def test_messages_that_wait_for_their_turn(server, tmp_path, kind):
    """The same for a kind with a process for each run and for one where they share it."""
    if kind == "function":
        folder = tmp_path / "agents/slow"
        folder.mkdir(parents=True)
        (folder / "agent.yaml").write_text("name: Slow\nframework: python\nentry: agent:run\n", encoding="utf-8")
        (folder / "agent.py").write_text(TOGETHER + "\ndef run(message, context):\n    return work(message)\n", encoding="utf-8")
    else:
        code = COUNTS.replace('async def work(state):\n    return {"text": (await Counting().ainvoke("count me")).content}', 'def step(state):\n    return {"text": work(state["text"])}')
        folder = write_agent(tmp_path / "agents", "slow", TOGETHER + code.replace('"Work", work', '"Work", step'))
    about = folder / "agent.yaml"
    about.write_text(about.read_text(encoding="utf-8") + "limits: {at_once: 1, waiting: 1}\n", encoding="utf-8")
    dock = server({"DOCK_EDIT": "1"})
    dock.send("slow", "warm", "up")

    def together(word):
        with ThreadPoolExecutor(3) as crowd:
            return list(crowd.map(lambda i: dock.send("slow", f"{word}-{i}", f"{word} {i}"), range(3)))

    found = together("alone")
    assert sorted(state_of(one) for one in found) == ["COMPLETED", "COMPLETED", "FAILED"]
    assert [reply_of(one) for one in found if state_of(one) == "COMPLETED"] == ["1", "1"]
    assert said(next(one for one in found if state_of(one) == "FAILED")) == "Slow has enough to do: it works on 1 message, and 1 waits already. Try again later"

    # A new number counts at once.
    version = dock.http.get("/agents/slow/files/agent.yaml").json()["version"]
    assert dock.http.put("/agents/slow/settings", json={"version": version, "values": {"limits": {"at_once": 3}}}).status_code == 200
    assert "3" in [reply_of(one) for one in together("meet")]
    assert dock.http.get("/agents/slow/inside").json()["limits"]["at_once"] == 3


def test_the_line_of_waiting_messages():
    async def scene():
        gate, order = Gate(), []
        await gate.enter(1, None)
        second, third = (asyncio.create_task(gate.enter(1, None)) for _ in range(2))
        await asyncio.sleep(0)
        assert gate.waiting == 2
        third.add_done_callback(lambda _: order.append("third"))
        second.cancel()
        await asyncio.gather(second, return_exceptions=True)
        gate.leave()
        await third
        assert gate.working == 1 and gate.waiting == 0 and order == ["third"]
        with pytest.raises(Full):
            await gate.enter(1, 0)
        await gate.enter(None, 0)  # no limit
        gate.leave()
        gate.leave()
        assert gate.working == 0

    asyncio.run(scene())


@pytest.mark.parametrize("wrong", [{"at_once": 0}, {"at_once": 1.5}, {"at_once": True}, {"waiting": -1}, {"more": 1}])
def test_numbers_that_make_no_sense(wrong):
    with pytest.raises(ValueError, match="limits"):
        read(wrong)
