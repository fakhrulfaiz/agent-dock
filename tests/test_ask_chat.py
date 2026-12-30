"""What the chat with a coding agent has beside words: commands, subagents, questions with choices, plans. The program is a stand-in (fake_acp.py)."""

import json

import pytest

from helpers import reply_of, said, state_of
from samples import fake_programs
from test_helper import helped  # noqa: F401


def steps_of(dock, context):
    return dock.http.get(f"/agents/repo/conversations/{context}").json()["runs"][-1]["steps"]


def with_settings(dock, context, text, **settings):
    params = dock.params(context, text)
    params["message"]["metadata"] = {"settings": settings}
    return dock.rpc("repo", "SendMessage", params)


def test_commands_come_first_in_the_message(helped, tmp_path):  # noqa: F811
    dock, _, ask = helped
    before = dock.http.get("/agents/talk/ask").json()
    assert (before["commands"], before["offered"]) == ([], False)
    found = dock.http.post("/agents/talk/ask/look", json={}).json()
    assert found["commands"] == [{"name": "tidy", "about": "Tidies up", "hint": "what"}, {"name": "compact", "about": "Makes room", "hint": ""}]
    assert [m["id"] for m in found["models"]] == ["small", "big"] and found["offered"] and not found["plans"]
    assert dock.http.get("/agents/talk/ask").json() == found  # remembered

    assert reply_of(ask("/compact")) == "command /compact"  # one of its own gets nothing of ours
    assert not (tmp_path / "state/ask/talk/told").exists()
    ask("hi")
    assert "agent-dock" in (tmp_path / "state/ask/talk/told").read_text(encoding="utf-8")  # so the rules came with the next message
    other = dock.http.post("/agents/talk/ask/a2a", json=dock.body("SendMessage", dock.params("d", "/tidy all"))).json()["result"]["task"]
    assert reply_of(other).startswith("command /tidy all\n\nWhat holds for all of your work here:\nYou are changing an agent")

    talks = dock.http.get("/agents/talk/ask/conversations").json()["conversations"]
    assert [(t["id"], t["message"], t["messages"]) for t in talks] == [("d", "/tidy all", 1), ("c", "/compact", 2)]


@pytest.mark.parametrize("way", ["helpers", "children"])
def test_a_subagent_has_its_own_place(coding, way):
    dock = coding[0]()
    assert reply_of(dock.send("repo", "c", way)) == "First. \n\nThen."  # nothing that the subagent said
    helper, read = steps_of(dock, "c")
    assert (helper["name"], helper["at"], helper["work"]["said"], helper["work"]["output"]) == ("Look around", 7, "I am the helper", "found it")
    assert (read["name"], read["parent"], read["path"], read["state"]) == ("Read notes.txt", "h1", "tool:inside", "done")


def test_questions_with_choices(coding):
    dock = coding[0]()
    first = dock.send("repo", "c", "form")
    assert state_of(first) == "INPUT_REQUIRED" and said(first) == "Which tea?\n\n1. Green: mild\n2. Black"
    ask = first["status"]["message"] and dock.http.get("/agents/repo/conversations/c").json()["runs"][-1]["ask"]
    assert ask == {"text": "Which tea?", "many": False, "own": True, "choices": [{"name": "Green", "kind": None, "about": "mild"}, {"name": "Black", "kind": None, "about": ""}]}
    second = dock.send("repo", "c", "Black")
    assert state_of(second) == "INPUT_REQUIRED" and said(second).startswith("With what?")
    done = dock.send("repo", "c", "1, 2")
    assert json.loads(reply_of(done)) == {"action": "accept", "content": {"question_0": "b", "question_1": ["milk", "honey"]}}
    dock.send("repo", "d", "form")
    dock.send("repo", "d", "Oolong")
    assert json.loads(reply_of(dock.send("repo", "d", "lemon")))["content"] == {"question_0_custom": "Oolong", "question_1_custom": "lemon"}


def test_effort_and_plan_are_checked(coding):
    dock = coding[0]()
    refused = with_settings(dock, "c", "hi", plan=True)["result"]["task"]
    assert state_of(refused) == "FAILED" and "no way to plan first" in said(refused)
    refused = with_settings(dock, "d", "hi", other=1)["result"]["task"]
    assert state_of(refused) == "FAILED" and "metadata.settings must be" in said(refused)


def test_a_step_that_goes_on_after_a_question_begins_the_reply(coding):
    dock = coding[0]()
    assert state_of(dock.send("repo", "c", "late")) == "INPUT_REQUIRED"
    dock.send("repo", "c", "Allow once")
    [step] = steps_of(dock, "c")
    assert step["at"] == 0  # not where it was in the reply before the question
