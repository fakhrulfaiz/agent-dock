"""`check` in agent.yaml: an answer that is not right goes back to the agent before anybody gets it."""

import json
import subprocess
import sys
import threading

import pytest
import yaml

from fake_provider import KEY, Provider
from helpers import reply_of, said, state_of, wait_until, write_agent
from samples import fake_programs, write_python
from test_checks import keep, whys
from test_repair import attempt, change
from test_tools import MCP

AGENT = """
import json, os, time, urllib.request
from pathlib import Path

def model():
    asked = urllib.request.Request(
        os.environ["DEEPSEEK_BASE_URL"] + "/chat/completions", method="POST", data=json.dumps({"model": "small", "messages": [{"role": "user", "content": "whole"}]}).encode(),
        headers={"Authorization": "Bearer " + os.environ["DEEPSEEK_API_KEY"], "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(asked))["choices"][0]["message"]["content"]

def run(message, context):
    with Path(__file__).with_name("log.jsonl").open("a") as log:
        log.write(json.dumps([message, [one["content"] for one in context.history]]) + "\\n")
    again = message.startswith("Your last answer")
    first = message.split("The message:\\n<<<\\n")[1].split("\\n>>>")[0] if again else message
    said = message.split("Your last answer:\\n<<<\\n")[1].split()[1] if again else "0"
    round = int(said) + 1 if said.isdecimal() else 9
    if first == "model":
        model()
    if first == "boom" and again:
        raise ValueError("it broke")
    if first == "look" and not again:
        context.use("shop_look", word="cup")
    if first == "order":
        context.use("shop_order", what="tea")
    if first == "hang" and again:
        time.sleep(60)
    answer = "try same" if first == "same" else f"try {round} {'good' if round >= {'good': 1, 'second': 2, 'look': 2, 'model': 2, 'order': 2}.get(first, 9) else 'bad'}"
    yield answer[:4]
    yield answer[4:]
"""
ABOUT = "name: Sample\nframework: python\nentry: agent:run\nconnection: deepseek\nmodel: small\n" + MCP
NO = '{"answer": "no", "reason": "It names no source"}'


@pytest.fixture
def provider():
    one = Provider()
    yield one
    one.close()


@pytest.fixture
def dock(server, provider, tmp_path):
    folder = write_python(tmp_path / "agents")
    (folder / "agent.py").write_text(AGENT, encoding="utf-8")
    checked(folder, "{has: [good]}")
    return server(fake_programs(tmp_path / "bin", "opencode") | {"DOCK_EDIT": "1", "SHOP_KEY": "k", "DEEPSEEK_API_KEY": KEY, "DOCK_DEEPSEEK_URL": provider.url, "DOCK_PRICES": "small=1/2"})


def checked(folder, check: str) -> None:
    (folder / "agent.yaml").write_text(ABOUT + (f"check: {check}\n" if check else ""), encoding="utf-8")


def heard(folder) -> list:
    return [json.loads(line) for line in (folder / "log.jsonl").read_text(encoding="utf-8").splitlines()]


def last_run(dock, agent="sample") -> dict:
    run = dock.http.get(f"/agents/{agent}/runs").json()["runs"][0]
    return dock.http.get(f"/agents/{agent}/runs/{run['id']}").json()


def test_an_answer_goes_back_until_it_is_right(dock, tmp_path):
    folder = tmp_path / "agents/sample"
    events = list(dock.stream("sample", "a", "second"))
    texts = [p["text"] for e in events if "artifactUpdate" in e for p in e["artifactUpdate"]["artifact"]["parts"]]
    assert texts == ["try 2 good"]  # nothing of the draft was sent
    end = events[-1]["statusUpdate"]
    assert end["status"]["state"] == "TASK_STATE_COMPLETED" and end["metadata"]["check"] == {"answers": 2, "right": True, "wrong": [], "why": None}
    [first, second] = heard(folder)
    assert first[0] == "second" and 'The reply does not have "good"' in second[0] and "try 1 bad" in second[0]

    run = last_run(dock)
    checks = [s for s in run["steps"] if s["path"] == "check"]
    assert [(s["name"], s["state"], s["about"]) for s in checks] == [("Check 1", "failed", 'The reply does not have "good"'), ("Check 2", "done", "The answer is right")]
    assert checks[0]["got"] == "try 1 bad" and len(dock.http.get("/agents/sample/runs").json()["runs"]) == 1

    assert reply_of(dock.send("sample", "a", "good")) == "try 1 good"
    assert heard(folder)[-1] == ["good", ["second", "try 2 good"]]  # the draft is not part of the conversation


def test_it_ends_without_a_right_answer(dock, tmp_path):
    folder = tmp_path / "agents/sample"
    assert reply_of(dock.send("sample", "a", "never")) == 'try 3 bad\n\n---\n**Still not right after 3 answers:**\n- The reply does not have "good"'
    assert reply_of(dock.send("sample", "b", "same")).startswith("try same\n\n---\n**The same answer came twice, and it is not right:**")
    after_error = dock.send("sample", "c", "boom")
    assert state_of(after_error) == "COMPLETED" and "there is no better one: it broke" in reply_of(after_error) and reply_of(after_error).startswith("try 1 bad")
    assert heard(folder)[-1][0] != "boom" and len(heard(folder)) == 3 + 2 + 2

    checked(folder, "")
    texts = [p["text"] for e in dock.stream("sample", "d", "never") if "artifactUpdate" in e for p in e["artifactUpdate"]["artifact"]["parts"]]
    assert texts[:2] == ["try ", "1 bad"]  # without a check all is as before


def test_a_judge_is_asked_last_and_all_of_it_counts(dock, provider, tmp_path):
    folder = tmp_path / "agents/sample"
    checked(folder, "{judge: It names a source, has: [good], rounds: 4}")
    provider.first = [NO]
    assert reply_of(dock.send("sample", "a", "model")) == "try 3 good"
    assert "- It names no source" in heard(folder)[-1][0]
    judged = [one["body"]["messages"][-1]["content"] for one in provider.asked if "What a good reply does" in str(one["body"])]
    assert len(judged) == 2 and "try 1 bad" not in "".join(judged)  # code said no to that one
    run = last_run(dock)
    assert run["usage"]["input_tokens"] == 5 * 7 and run["usage"]["output_tokens"] == 5 * 3  # three answers and two judges
    assert run["spent"]["cost"] == {"amount": round(5 * 0.000013, 9), "currency": "USD"}

    provider.judges = "Sure"
    reply = reply_of(dock.send("sample", "b", "good"))
    assert reply == "try 1 good\n\n---\nThis answer could not be checked: The answer of the judge could not be read"


def test_tools_questions_and_stop(dock, tmp_path):
    folder = tmp_path / "agents/sample"
    checked(folder, "{has: [good], uses: [look]}")
    assert reply_of(dock.send("sample", "a", "look")) == "try 2 good"  # what the first answer looked up still counts

    checked(folder, "{has: [good], uses: [order]}")
    for _ in range(2):  # a person is asked in each round, and the count goes on
        assert state_of(asked := dock.send("sample", "b", "order" if _ == 0 else "1")) == "INPUT_REQUIRED" and "wants to use **order**" in said(asked)
    done = dock.send("sample", "b", "1")
    assert reply_of(done) == "try 2 good"

    checked(folder, "{has: [good]}")
    found = {}

    def listen() -> None:
        for event in dock.stream("sample", "c", "hang"):
            found.setdefault("task", event.get("task", {}).get("id") or found.get("task"))
            found["last"] = event
    talk = threading.Thread(target=listen)
    before = len(heard(folder))
    talk.start()
    wait_until(lambda: len(heard(folder)) == before + 2)
    dock.rpc("sample", "CancelTask", {"id": found["task"]})
    talk.join(20)
    assert found["last"]["statusUpdate"]["status"]["state"] == "TASK_STATE_CANCELED" and last_run(dock)["status"] == "cancelled"


GRAPH = """
from langchain_core.messages import AIMessage
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.types import interrupt

def answer(state):
    said = [m.content for m in state["messages"] if m.type == "human"]
    if said[-1] == "ask":
        interrupt("Which one?")
    return {"messages": [AIMessage(f"{len(said)} heard, {'good' if len(said) > 1 else 'bad'}")]}

builder = StateGraph(MessagesState)
builder.add_node("answer", answer)
builder.add_edge(START, "answer")
builder.add_edge("answer", END)
"""


def test_an_agent_that_remembers(server, tmp_path):
    write_agent(tmp_path / "agents", "graph", GRAPH, "check: {has: [good], uses: [answer]}\n")
    dock = server()
    assert reply_of(dock.send("graph", "a", "hello")) == "2 heard, good"
    assert state_of(dock.send("graph", "b", "ask")) == "INPUT_REQUIRED"
    assert reply_of(dock.send("graph", "b", "the red one")) == "2 heard, good"


def test_tests_measure_the_agent_with_its_check(dock, tmp_path):
    folder = tmp_path / "agents/sample"
    other = tmp_path / "agents/other"
    other.mkdir()
    (other / "agent.yaml").write_text("name: Other\nframework: python\nentry: agent:run\n", encoding="utf-8")
    (other / "agent.py").write_text("def run(message, context):\n    return 'always good'\n", encoding="utf-8")
    keep(folder, {"message": "model", "has": ["good"]}, {"message": "never", "has": ["good"], "lacks": ["not right"]})
    job = attempt(dock, tests=True)
    assert whys(job) == [None, 'The reply does not have "good"'] and "Still not right" in job["results"][1]["output"]
    assert job["results"][0]["usage"]["input_tokens"] == 14

    job = attempt(dock, tests=True, sides=[{"unchecked": True}, {}])
    assert [side["passed"] for side in job["sides"]] == [0, 1] and [side["unchecked"] for side in job["sides"]] == [True, False]

    job = attempt(dock, tests=True, agents=["other"])
    assert [(side["agent"] and side["agent"]["name"], side["passed"], side["of"]) for side in job["sides"]] == [(None, 1, 2), ("Other", 2, 2)]
    assert dock.http.post("/agents/sample/trial", json={"tests": True, "agents": ["nobody"]}).json()["error"] == "There is no agent nobody"
    shown = subprocess.run([sys.executable, "-m", "dock", "test", "sample", "--agents", "other"], env=dock.environment, capture_output=True, text=True, timeout=60)
    assert [line.split()[:4] for line in shown.stdout.splitlines()[-2:]] == [["Sample", "1", "of", "2"], ["Other", "2", "of", "2"]], shown.stdout + shown.stderr


def test_what_agent_yaml_can_say(dock, tmp_path):
    folder = tmp_path / "agents/sample"
    inside = dock.http.get("/agents/sample/inside").json()
    assert inside["check"] == {"has": ["good"], "rounds": 3} and inside["judge"]["model"] == "small"
    version = dock.http.get("/agents/sample/files/agent.yaml").json()["version"]
    put = lambda check, version: dock.http.put("/agents/sample/settings", json={"version": version, "values": {"check": check}})  # noqa: E731
    for wrong, why in (({"rounds": 9, "judge": "x"}, "rounds under check"), ({"rounds": 3}, "says nothing about the answer"), ({"within": {"seconds": 1}}, "check in agent.yaml takes"), ({"returns": {"a": 1}}, "returns under check needs")):
        assert why in put(wrong, version).json()["error"]
    assert put({"judge": "It greets", "rounds": 2}, version).status_code == 200
    assert yaml.safe_load((folder / "agent.yaml").read_text(encoding="utf-8"))["check"] == {"judge": "It greets", "rounds": 2}

    change(dock, "agent.yaml", ABOUT)
    found = dock.http.get("/agents/sample/ask/changes").json()
    assert found["check"] == {"before": {"judge": "It greets", "rounds": 2}, "after": None}
