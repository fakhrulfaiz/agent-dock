"""Conversations over A2A: resume, repeats, stopping, dropped connections, errors, secrets."""

import re
import time
from concurrent.futures import ThreadPoolExecutor

from helpers import TOKEN, reply_of, running, said, state_of, wait_until, write_agent

# Writes a line per node run; the message says how the node behaves.
RECORDER = """
    import asyncio, os, time
    from typing import TypedDict
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt

    class State(TypedDict):
        text: str
        answer: str

    def note(line):
        with open("lines", "a") as f:
            f.write(line + "\\n")

    async def work(state):
        text = state["text"]
        note(f"start {text}")
        if text.startswith("slow"):
            await asyncio.sleep(2)
        if text.startswith("hang"):
            await asyncio.sleep(60)
        if text.startswith("block"):
            await asyncio.to_thread(time.sleep, 60)
        if text == "boom":
            raise ValueError(f"bad {os.environ['SECRET_KEY']}\\nsecond line")
        answer = text
        if text.startswith("ask"):
            answer = "you said " + interrupt("Sure?")
        note(f"end {text}")
        return {"answer": answer}

    builder = StateGraph(State)
    builder.add_node("work", work)
    builder.add_edge(START, "work")
    builder.add_edge("work", END)
"""
SECRET = {"SECRET_KEY": "sk-very-secret-value"}


def recorder(tmp_path):
    directory = write_agent(tmp_path / "agents", "rec", RECORDER, "input: text\noutput: answer\nenv: [SECRET_KEY]\n")
    lines = directory / "lines"
    return lambda: lines.read_text(encoding="utf-8").splitlines() if lines.exists() else []


def test_token_and_health(server, tmp_path):
    recorder(tmp_path)
    dock = server()
    card = "/agents/rec/.well-known/agent-card.json"
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer " + "x" * 40}, {"Authorization": TOKEN}):
        for path in ("/agents", "/runs", "/errors", card, "/agents/rec/contexts/c"):
            assert dock.http.get(path, headers=headers).status_code == 401
        assert dock.http.post("/agents/rec/a2a", headers=headers, json={}).status_code == 401
    assert dock.http.get("/healthz", headers={"Authorization": ""}).status_code == 200
    page = dock.http.get("/", headers={"Authorization": ""})
    assert page.status_code == 200 and "unsafe" not in page.headers["content-security-policy"]
    for path in re.findall(r'(?:src|href)="(/[^"]+)"', page.text):
        assert dock.http.get(path, headers={"Authorization": ""}).status_code == 200, path
    assert dock.http.get(card).json()["supportedInterfaces"][0]["url"] == f"{dock.url}/agents/rec/a2a"
    assert dock.http.get("/agents").json()["agents"][0]["state"] == "needs_key"
    assert said(dock.send("rec", "c", "hi")) == "Rec needs SECRET_KEY"


def test_interrupt_survives_a_restart_and_a_repeat_runs_nothing(server, tmp_path):
    lines = recorder(tmp_path)
    dock = server(SECRET)
    asked = dock.send("rec", "c1", "ask", message_id="m1")
    assert state_of(asked) == "INPUT_REQUIRED" and said(asked) == "Sure?"
    assert dock.context("rec", "c1") == {"known": True, "waiting": True}
    second = dock.send("rec", "c2", "ask", message_id="m1")
    dock.stop()

    dock = server(SECRET)
    done = dock.send("rec", "c1", "yes", message_id="m2", task_id=asked["id"])
    assert (state_of(done), reply_of(done), done["id"]) == ("COMPLETED", "you said yes", asked["id"])
    assert state_of(second) == "INPUT_REQUIRED"
    assert reply_of(dock.send("rec", "c2", "no")) == "you said no"  # without the task id

    before = lines()
    repeat = dock.send("rec", "c1", "yes", message_id="m2")
    assert (state_of(repeat), reply_of(repeat)) == ("COMPLETED", "you said yes")
    assert lines() == before
    partly = dock.send("rec", "c1", "x", message_id="m3", messages=[{"id": "m2", "text": "yes"}, {"id": "m3", "text": "x"}])
    assert reply_of(partly) == "x"
    assert dock.context("rec", "nobody") == {"known": False, "waiting": False}


def test_disconnect_does_not_stop_the_run(server, tmp_path):
    lines = recorder(tmp_path)
    dock = server(SECRET)
    for event in dock.stream("rec", "c1", "slow", message_id="m1"):
        if "statusUpdate" in event:
            break
    busy = dock.send("rec", "c1", "other")
    assert state_of(busy) == "REJECTED" and "busy" in said(busy)
    assert reply_of(dock.send("rec", "c2", "parallel")) == "parallel"
    wait_until(lambda: "end slow" in lines())
    again = wait_until(lambda: (t := dock.send("rec", "c1", "slow", message_id="m1")) and state_of(t) != "REJECTED" and t)
    assert reply_of(again) == "slow"
    assert lines().count("start slow") == 1


def cancel_midway(dock, lines, text):
    stream = dock.stream("rec", "c1", text, message_id=f"id-{text}")
    task_id = next(stream)["task"]["id"]
    wait_until(lambda: f"start {text}" in lines())
    started = time.monotonic()
    cancelled = dock.rpc("rec", "CancelTask", {"id": task_id})["result"]
    took = time.monotonic() - started
    rest = list(stream)
    assert state_of(cancelled) == "CANCELED"
    assert state_of(rest[-1]["statusUpdate"]) == "CANCELED"
    return took


def test_cancel_stops_work_and_the_next_message_works(server, tmp_path):
    lines = recorder(tmp_path)
    dock = server(SECRET)
    assert cancel_midway(dock, lines, "hang") < 4
    process = dock.agent_processes()
    after = dock.send("rec", "c1", "next")
    assert reply_of(after) == "next" and dock.agent_processes() == process
    assert lines()[-2:] == ["start next", "end next"]  # the stopped work was not run again
    again = dock.send("rec", "c1", "hang", message_id="id-hang")
    assert state_of(again) == "FAILED" and "did not finish" in said(again)

    # Blocking code cannot be cancelled: the agent's process is killed after 5 s.
    assert 4.5 < cancel_midway(dock, lines, "block") < 12
    assert not any(running(pid) for pid in process)
    assert reply_of(dock.send("rec", "c1", "back")) == "back"


def test_a_message_waits_for_the_stop_before_it(server, tmp_path):
    lines = recorder(tmp_path)
    dock = server(SECRET)
    stream = dock.stream("rec", "c1", "block")
    task_id = next(stream)["task"]["id"]
    wait_until(lambda: "start block" in lines())
    assert state_of(dock.send("rec", "c1", "early")) == "REJECTED"  # nobody has stopped it yet
    with ThreadPoolExecutor() as pool:
        stopped = pool.submit(dock.rpc, "rec", "CancelTask", {"id": task_id})
        wait_until(lambda: [r["state"] for r in dock.http.get("/runs").json()["runs"]] == ["stopping"])
        assert reply_of(dock.send("rec", "c1", "next")) == "next"
        assert state_of(stopped.result()["result"]) == "CANCELED"
    assert dock.http.get("/runs").json() == {"runs": [], "questions": [], "asks": []}


def test_failure_shows_one_line_without_secrets_and_the_thread_recovers(server, tmp_path):
    lines = recorder(tmp_path)
    dock = server(SECRET)
    failed = dock.send("rec", "c1", "boom")
    assert state_of(failed) == "FAILED" and said(failed) == "bad ***"
    assert reply_of(dock.send("rec", "c1", "fine")) == "fine"
    assert lines().count("start boom") == 1
    [error] = dock.http.get("/errors").json()["errors"]
    assert (error["agent"], error["message"]) == ("rec", "bad ***")
    # The page brings a conversation back after a reload, and an error leads to its run and its line.
    dock.send("rec", "c1", "ask")
    found = dock.http.get("/agents/rec/conversations/c1").json()
    assert [(r["message"], r["status"]) for r in found["runs"]] == [("boom", "failed"), ("fine", "completed"), ("ask", "input_required")]
    assert found["waiting"] and found["runs"][0]["where"] == error["where"] and error["where"]["file"] == "graph.py"
    assert dock.http.get(f"/agents/rec/runs/{error['run']}").json()["message"] == "boom"


def test_steps_side_by_side_say_what_they_got_and_a_second_try_is_seen(server, tmp_path):
    write_agent(tmp_path / "agents", "fan", """
        import os
        from typing import TypedDict
        from langgraph.graph import END, START, StateGraph
        from langgraph.types import RetryPolicy, Send

        class State(TypedDict):
            text: str

        tried = []

        def shaky(state):
            tried.append(1)
            if len(tried) == 1:
                raise ConnectionError(f"no answer for {os.environ['SECRET_KEY']}")

        builder = StateGraph(State)
        builder.add_node("part", lambda state: {})
        builder.add_node("shaky", shaky, retry_policy=RetryPolicy(initial_interval=0.01))
        builder.add_conditional_edges(START, lambda s: [Send("part", {"city": "Paris", "topic": t}) for t in ("food", "music")] + ["shaky"])
        builder.add_edge("part", END)
        builder.add_edge("shaky", END)
    """, "env: [SECRET_KEY]\n")
    dock = server(SECRET)
    assert state_of(dock.send("fan", "c", "go")) == "COMPLETED"
    [run] = dock.http.get("/agents/fan/conversations/c").json()["runs"]
    assert sorted(s["about"] for s in run["steps"] if s["name"] == "part") == ["Paris, food", "Paris, music"]
    assert not any("parent" in s for s in run["steps"])
    [shaky] = [s for s in run["steps"] if s["name"] == "shaky"]
    assert (shaky["state"], shaky["tries"]) == ("done", ["ConnectionError: no answer for ***"])


def test_environment_does_not_leak(server, tmp_path):
    write_agent(tmp_path / "agents", "env", """
        import os
        from typing import TypedDict
        from langgraph.graph import END, START, StateGraph

        class State(TypedDict):
            text: str

        builder = StateGraph(State)
        builder.add_node("n", lambda s: {"text": " ".join(sorted(os.environ))})
        builder.add_edge(START, "n")
        builder.add_edge("n", END)
    """, "env: [ALLOWED]\n")
    dock = server({"ALLOWED": "yes", "OTHER_SECRET": "no"})
    names = reply_of(dock.send("env", "c1", "show")).split()
    assert "ALLOWED" in names and "PATH" in names
    assert "OTHER_SECRET" not in names and not [n for n in names if n.startswith("DOCK_")]
