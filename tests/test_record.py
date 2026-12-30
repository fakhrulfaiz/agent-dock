"""What went in and out of steps, models and tools is kept unless record in agent.yaml says no, is shown while a run goes on, and can be deleted."""

import ast
import json
import sqlite3
import subprocess
import textwrap
import threading

import pytest

from dock.kinds import KINDS
from dock.process import uv_path
from helpers import EXAMPLES, reply_of, wait_until, write_agent
from samples import ENVIRONMENTS, WRITE, write_sample

MODELS = ("crewai", "adk", "pydantic-ai", "openai-agents")  # whose sample asks a model
CODE = sorted(name for name, kind in KINDS.items() if kind.code and name in WRITE)


@pytest.mark.parametrize("kind", CODE)
def test_steps_are_kept_unless_turned_off_and_reach_no_app(kind, server, tmp_path, request):
    if fixture := ENVIRONMENTS.get(kind):
        request.getfixturevalue(fixture)
    directory = write_sample(kind, tmp_path / "agents")
    dock = server({"DOCK_EDIT": "1", "SECRET_KEY": "sesame-open"})
    settings = directory / "agent.yaml"
    plain = settings.read_text(encoding="utf-8")
    settings.write_text(plain + "\nrecord: false\n", encoding="utf-8")
    assert reply_of(dock.send("sample", "c1", "first")) == "got first"

    def steps(number: int) -> list[dict]:
        runs = dock.http.get("/agents/sample/runs").json()["runs"]
        return dock.http.get(f"/agents/sample/runs/{runs[number]['id']}").json()["steps"]

    def trace(number: int) -> dict:
        return dock.http.get(f"/agents/sample/runs/{dock.http.get('/agents/sample/runs').json()['runs'][number]['id']}/trace").json()

    assert steps(0) and not any({"got", "gave"} & set(step) for step in steps(0))
    assert [one["kind"] for one in trace(0)["items"]] == ["step"] and not trace(0)["items"][0]["has"]

    settings.write_text(plain + "\n" + ("env: [SECRET_KEY]\n" if kind != "program" else ""), encoding="utf-8")
    word = "sesame-open" if kind != "program" else "word"
    events = list(dock.stream("sample", "c2", f"say {word}"))
    [step] = steps(0)
    shown = "say ***" if kind != "program" else "say word"
    assert shown in step["got"] and f"got {shown}" in step["gave"], step
    assert not any(name in json.dumps(events) for name in ('"got"', '"gave"', '"trace"'))
    found = trace(0)
    assert not found["live"] and "sesame-open" not in json.dumps(found) and {"got", "gave"} <= set(found["items"][0]["has"])
    if kind in MODELS:
        [asked] = [one for one in found["items"] if one["kind"] == "model"]
        assert asked["parent"] == step["id"] and asked["state"] == "done" and asked["seconds"] >= 0, asked
        run = dock.http.get("/agents/sample/runs").json()["runs"][0]["id"]
        whole = dock.http.get(f"/agents/sample/runs/{run}/trace/{asked['id']}").json()
        assert whole["got"][-1]["role"] == "user" and shown in whole["got"][-1]["text"] and f"got {shown}" in whole["gave"][0]["text"], whole
    wanted = dock.http.post(f"/agents/sample/repair", json={"run": dock.http.get("/agents/sample/runs").json()["runs"][0]["id"], "wrong": "It should sing"}).json()
    assert f"got {shown}" in json.dumps(wanted)

    assert dock.http.request("DELETE", "/agents/sample/recorded", json={}).json() == {"runs": 1}
    assert not {"got", "gave"} & set(steps(0)[0]) and steps(0)[0]["name"] == "Work"
    assert [one["kind"] for one in trace(0)["items"]] == ["step"]


def test_what_was_kept_goes_after_some_days(server, tmp_path):
    write_sample("python", tmp_path / "agents")
    dock = server({"DOCK_RECORD_DAYS": "7"})
    dock.send("sample", "c", "old")
    dock.send("sample", "c", "new")
    dock.stop()
    [file] = tmp_path.glob("**/sample.dock.sqlite3")
    with sqlite3.connect(file) as db:
        db.execute("UPDATE runs SET started = started - 8 * 86400 WHERE message = 'old'")
    db.close()
    dock.start()
    runs = {r["message"]: r["id"] for r in dock.http.get("/agents/sample/runs").json()["runs"]}
    step = lambda message: dock.http.get(f"/agents/sample/runs/{runs[message]}").json()["steps"][0]  # noqa: E731
    wait_until(lambda: "got" not in step("old"))
    assert step("old")["name"] == "Work" and "got" in step("new")


def test_a_coding_agent_has_nothing_to_record(server, tmp_path):
    settings = write_sample("acp", tmp_path / "agents") / "agent.yaml"
    settings.write_text(settings.read_text(encoding="utf-8") + "\nrecord: true\n", encoding="utf-8")
    dock = server()
    wait_until(lambda: dock.http.get("/agents").json()["agents"])
    assert "always kept" in dock.http.get("/agents").json()["agents"][0]["problem"]


GRAPH = """
    from typing import TypedDict
    from langchain_core.language_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage, SystemMessage, HumanMessage
    from langchain_core.tools import tool
    from langgraph.graph import END, START, StateGraph

    class State(TypedDict):
        text: str

    @tool
    def count(word: str) -> int:
        "Counts letters."
        return len(word)

    def work(state):
        wants = AIMessage("Counting", tool_calls=[{"name": "count", "args": {"word": state["text"]}, "id": "1"}], usage_metadata={"input_tokens": 7, "output_tokens": 3, "total_tokens": 10})
        GenericFakeChatModel(messages=iter([wants]), disable_streaming=True).invoke([SystemMessage("Be short"), HumanMessage(state["text"])])
        return {"text": str(count.invoke({"word": state["text"]}))}

    builder = StateGraph(State)
    builder.add_node("Work", work)
    builder.add_edge(START, "Work")
    builder.add_edge("Work", END)
"""
# As in the package of OpenAI, with an answer that comes in pieces when it is asked for that.
COMPLETIONS = """
    import time
    from types import SimpleNamespace as Some

    class Message(Some):
        def model_dump(self, **_):
            return {"role": "assistant", "content": self.content}

    class Stream:
        def __init__(self, words):
            self._iterator = (Some(choices=[Some(delta=Some(content=word, tool_calls=None))], usage=None) for word in words)

        def __iter__(self):
            yield from self._iterator

    class Completions:
        def create(self, **more):
            text = more["messages"][-1]["content"]
            if text.startswith("slow"):
                time.sleep(3)
            if text.startswith("boom"):
                raise ValueError("no such model")
            if more.get("stream"):
                return Stream(["got ", text])
            return Some(choices=[Some(message=Message(content="got " + text))], usage=Some(prompt_tokens=5, completion_tokens=2))

    class AsyncCompletions:
        async def create(self, **more):
            return Completions().create(**more)
"""


def asked_of(dock, agent: str) -> tuple[dict, list[dict]]:
    run = dock.http.get(f"/agents/{agent}/runs").json()["runs"][0]["id"]
    found = dock.http.get(f"/agents/{agent}/runs/{run}/trace").json()
    return found, [dock.http.get(f"/agents/{agent}/runs/{run}/trace/{one['id']}").json() for one in found["items"]]


def test_models_and_tools_of_a_graph(server, tmp_path):
    write_agent(tmp_path / "agents", "one", GRAPH)
    dock = server()
    assert reply_of(dock.send("one", "c", "hello")) == "5"
    step, model, tool = asked_of(dock, "one")[1]
    assert (step["name"], model["parent"], tool["parent"]) == ("Work", step["id"], step["id"])
    assert model["got"] == [{"role": "system", "text": "Be short"}, {"role": "user", "text": "hello"}]
    assert model["gave"] == [{"role": "assistant", "text": "Counting", "calls": [{"name": "count", "arguments": {"word": "hello"}}]}] and model["usage"]["input_tokens"] == 7
    assert (tool["kind"], tool["name"], json.loads(tool["got"]), tool["gave"]) == ("tool", "count", {"word": "hello"}, "5")


def test_models_of_a_python_function_also_while_they_work(server, tmp_path):
    folder = tmp_path / "agents/one"
    package = folder / "openai/resources/chat/completions"
    package.mkdir(parents=True)
    for one in (folder / "openai", folder / "openai/resources", folder / "openai/resources/chat", package):
        (one / "__init__.py").write_text("", encoding="utf-8")
    (package / "completions.py").write_text(textwrap.dedent(COMPLETIONS), encoding="utf-8")
    (folder / "agent.yaml").write_text("name: One\nframework: python\nentry: agent:run\n", encoding="utf-8")
    (folder / "agent.py").write_text(textwrap.dedent("""
        from openai.resources.chat.completions.completions import Completions

        def run(message, context):
            context.step("Think")
            answer = Completions().create(model="m", messages=[{"role": "user", "content": message}], stream=message == "pieces")
            return "".join(one.choices[0].delta.content for one in answer) if message == "pieces" else answer.choices[0].message.content
    """), encoding="utf-8")
    dock = server()
    for message in ("hello", "pieces"):
        assert reply_of(dock.send("one", message, message)) == f"got {message}"
        step, model = asked_of(dock, "one")[1]
        assert (model["name"], model["parent"], model["got"][0]["text"], model["gave"][0]["text"], model["state"]) == ("m", step["id"], message, f"got {message}", "done"), model
    dock.send("one", "b", "boom")
    assert [(one["state"], one["gave"]) for one in asked_of(dock, "one")[1][1:]] == [("failed", "no such model")]
    waiting = threading.Thread(target=dock.send, args=("one", "s", "slow one"))
    waiting.start()
    wait_until(lambda: (found := asked_of(dock, "one")[0])["live"] and any(one["kind"] == "model" for one in found["items"]))
    found, [_, model] = asked_of(dock, "one")
    assert found["live"] and model["state"] == "running" and model["got"][0]["text"] == "slow one" and "gave" not in model
    waiting.join()


def test_a_message_of_pydantic_ai_without_a_text(pydantic_ai_environment):
    code = """
import sys; sys.path.insert(0, "src/dock/worker")
from types import SimpleNamespace as Some
from _dock_pydantic_ai import told_of
parts = [Some(part_kind="model-settings-delta"), Some(part_kind="user-prompt", content="hello")]
print(told_of(Some(kind="request", instructions="Be short", parts=parts)))
"""
    said = subprocess.run([uv_path(), "run", "--quiet", "--no-sync", "--project", EXAMPLES / "reminders", "python", "-c", code], capture_output=True, text=True, cwd=EXAMPLES.parent, check=True).stdout
    assert ast.literal_eval(said.strip().splitlines()[-1]) == [{"role": "system", "text": "Be short"}, {"role": "user", "text": "hello"}]


STATES = """
    import operator
    import os
    from typing import Annotated, TypedDict
    from langgraph.graph import END, START, StateGraph

    class Inner(TypedDict):
        text: str
        loud: str

    class State(TypedDict):
        text: str
        notes: Annotated[list, operator.add]
        loud: str

    inner = StateGraph(Inner)
    inner.add_node("Shout", lambda state: {"loud": state["text"].upper()})
    inner.add_edge(START, "Shout")
    inner.add_edge("Shout", END)

    builder = StateGraph(State)
    builder.add_node("One", lambda state: {"notes": ["one", os.environ["SHOP_KEY"]]})
    builder.add_node("Two", lambda state: {"notes": ["two"]})
    builder.add_node("Three", lambda state: {"text": "x" * 50_000})
    builder.add_node("Inner", inner.compile())
    builder.add_edge(START, "One")
    builder.add_edge("One", "Two")
    builder.add_edge("One", "Inner")
    builder.add_edge(["Two", "Inner"], "Three")
    builder.add_edge("Three", END)
"""


def test_the_state_after_each_step(server, tmp_path):
    write_agent(tmp_path / "agents", "one", STATES, "env: [SHOP_KEY]\ninput: text\noutput: loud\n")
    dock = server({"SHOP_KEY": "very-secret-key", "DOCK_EDIT": "1"})
    dock.send("one", "c", "hello")
    found, items = asked_of(dock, "one")
    after = {one["name"]: one["state_after"] for one in items}
    assert found["state"] is True
    assert (after["One"]["values"]["notes"], after["One"]["changed"]) == (["one", "***"], {"notes": 2})
    # Both ended together, so each has what came of both.
    assert after["Two"] == after["Inner"]
    assert after["Two"]["values"]["notes"] == ["one", "***", "two"] and after["Two"]["changed"] == {"notes": 1, "loud": None}
    assert after["Shout"]["values"]["loud"] == "HELLO" and "notes" not in after["Shout"]["values"]
    assert after["Three"]["changed"] == {"text": None} and len(after["Three"]["values"]["text"]) < 21_000
    last = dock.http.get(f"/agents/one/runs/{found['run']}/state").json()["state"]
    assert last["values"] == after["Three"]["values"] and last["changed"] == {}
    assert dock.http.get("/agents/one/recorded").json()["size"] > 20_000
    assert dock.http.request("DELETE", "/agents/one/recorded", json={}).json() == {"runs": 1}
    assert dock.http.get(f"/agents/one/runs/{found['run']}/state").json() == {"state": None}
