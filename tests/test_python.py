"""Plain Python functions: what they may return, their history, and what is said about a wrong one."""

import json
import textwrap

from dock.kinds.python import KIND
from dock.ledger import HISTORY, MAX_MESSAGE, Ledger
from helpers import reply_of, said, state_of, wait_until, write_agent

# The first word of the message chooses the function.
CODE = """
    import json, time

    def plain(rest, context):
        return f"plain {rest}"

    async def waits(rest, context):
        return f"waits {rest}"

    def pieces(rest, context):
        context.step("One: 1")
        yield "a"
        context.step("Two")
        yield "b" + rest

    async def later(rest, context):
        yield "c"
        yield "d" + rest

    def breaks(rest, context):
        yield "half"
        raise ValueError("no more")

    def history(rest, context):
        return json.dumps([context.history, context.conversation_id, context.model])

    def hang(rest, context):
        open("hanging", "w").close()
        time.sleep(60)

    def nothing(rest, context):
        print("printed")

    def number(rest, context):
        return {"a": 1}

    def mixed(rest, context):
        yield "x"
        yield 5

    def leaves(rest, context):
        raise SystemExit

    def run(message, context):
        name, _, rest = message.partition(" ")
        return globals()[name](rest, context)

    def one(message): return message
    wrong = 5
"""


def write_function(tmp_path, agent_id="fun", entry="agent:run", extra=""):
    directory = write_agent(tmp_path / "agents", agent_id, "")
    (directory / "graph.py").unlink()
    (directory / "agent.yaml").write_text(f"framework: python\nentry: {entry}\n{extra}")
    (directory / "agent.py").write_text(textwrap.dedent(CODE))
    return directory


def pieces_of(events):
    return ["".join(p.get("text", "") for p in e["artifactUpdate"]["artifact"]["parts"]) for e in events if "artifactUpdate" in e]


def test_what_a_function_may_do(server, tmp_path):
    write_function(tmp_path)
    dock = server()
    assert reply_of(dock.send("fun", "c", "plain x")) == "plain x"
    assert reply_of(dock.send("fun", "c", "waits x")) == "waits x"
    events = list(dock.stream("fun", "c", "pieces x"))
    assert [p for p in pieces_of(events) if p] == ["a", "bx"]
    [run] = [r for r in dock.http.get("/agents/fun/runs").json()["runs"] if r["message"] == "pieces x"]
    steps = dock.http.get(f"/agents/fun/runs/{run['id']}").json()["steps"]
    assert [(s["name"], s["state"]) for s in steps] == [("One: 1", "done"), ("Two", "done")]
    assert [p for p in pieces_of(dock.stream("fun", "c", "later x")) if p] == ["c", "dx"]
    for message, problem in {
        "breaks": "no more", "leaves": "SystemExit",
        "nothing": "The function returned nothing. Return the reply as text, or yield it in pieces",
        "number": "The reply must be text, not dict", "mixed": "The reply must be text, not int",
    }.items():
        failed = dock.send("fun", "c", message)
        assert (state_of(failed), said(failed)) == ("FAILED", problem)
    assert "printed" in dock.log()

    for name, entry, problem in (
        ("one", "agent:one", "The function 'one' must take two arguments: message and context"),
        ("wrong", "agent:wrong", "entry 'agent:wrong' must be a function"),
        ("missing", "agent:nobody", "entry 'agent:nobody' must be a function"),
    ):
        write_function(tmp_path, name, entry)
        assert dock.http.get(f"/agents/{name}/inside").json()["problem"] == problem
    write_function(tmp_path, "input", extra="input: text\n")
    assert "input in agent.yaml" in dock.http.get("/agents/input/inside").json()["problem"]


def test_it_sees_the_conversation_and_only_what_was_answered(server, tmp_path):
    directory = write_function(tmp_path, extra="model: small\nmodels: [big]\n")
    dock = server()
    assert reply_of(dock.send("fun", "c", "plain one", history="We spoke before")) == "plain one"
    dock.send("fun", "other", "plain not here")
    dock.send("fun", "c", "breaks")
    stream = dock.stream("fun", "c", "hang")
    task_id = next(stream)["task"]["id"]
    wait_until((directory / "hanging").exists)
    dock.rpc("fun", "CancelTask", {"id": task_id})
    list(stream)
    dock.send("fun", "c", "plain two", message_id="m2")
    dock.stop()

    dock = server()
    dock.send("fun", "c", "plain two", message_id="m2")  # a repeat is not said twice
    history, conversation, model = json.loads(reply_of(dock.send("fun", "c", "history", model="big")))
    assert history == [
        {"role": "user", "content": "Earlier in this conversation:\nWe spoke before"},
        {"role": "user", "content": "plain one"}, {"role": "assistant", "content": "plain one"},
        {"role": "user", "content": "plain two"}, {"role": "assistant", "content": "plain two"},
    ]
    assert (conversation, model) == ("c", "big")


def test_a_conversation_is_kept_whole(tmp_path):
    ledger = Ledger(tmp_path / "l.sqlite3")
    long = "x" * (MAX_MESSAGE + 1)
    for i in range(HISTORY + 3):
        ledger.accept(f"r{i}", "a" if i == 0 else "b", f"t{i}", [f"m{i}"], long)
        ledger.finish(f"r{i}", "completed", str(i), said=(long, str(i)))
    assert ledger.details("r0") is None
    assert ledger.conversation("a") == [{"role": "user", "content": long}, {"role": "assistant", "content": "0"}]
    latest = ledger.conversation("b")
    assert len(latest) == 100 and latest[0]["role"] == "user" and latest[-1]["content"] == str(HISTORY + 2)


def test_the_starter_loads(server, tmp_path):
    dock = server({"DOCK_EDIT": "1"})
    [starter] = KIND.starters
    made = dock.http.post("/agents", json={"kind": starter.id, "id": "mine", "name": "Mine"})
    assert made.status_code == 200, made.text
    assert dock.http.get("/agents/mine/inside").json()["ok"]
    assert reply_of(dock.send("mine", "c", "hi")) == "You said: hi"
