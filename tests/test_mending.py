"""Set up that repairs: the coding agent works in its copy until the agent loads, within limits. The program is a stand-in (fake_acp.py)."""

import json

import psutil
import pytest

from dock import waiting
from dock.mending import still_needed
from helpers import reply_of, wait_until, write_agent
from samples import fake_programs
from test_connect import TALK

BROKEN = "import nothing_like_this\n"


@pytest.fixture
def new(server, tmp_path):
    """Starts the service with one agent that is not set up yet. Returns it, its folder, and the folder of its coding agent."""
    def make(code=BROKEN, script=(), extra=""):
        folder = write_agent(tmp_path / "agents", "talk", code, extra)
        waiting.hold(tmp_path / "state", "talk")
        place = tmp_path / "state/ask/talk"
        place.mkdir(parents=True)
        (place / "script").write_text(json.dumps(list(script)), encoding="utf-8")
        return server(fake_programs(tmp_path / "bin", "opencode", "claude-agent-acp") | {"DOCK_EDIT": "1"}), folder, place

    return make


def press(dock, **body):
    return dock.http.post("/agents/talk/set-up", json={"repair": True, **body})


def job(dock):
    return dock.http.get("/agents/talk/set-up").json()["job"]


def ended(dock):
    wait_until(lambda: job(dock)["end"], 60)
    return job(dock)


def asked(place):
    return [json.loads(line) for line in (place / "asked").read_text(encoding="utf-8").splitlines()]


def hangs(place):
    wait_until(lambda: (place / "lines").exists() and "start hang" in (place / "lines").read_text(), 60)


def programs(dock):
    return [p for p in psutil.Process(dock.process.pid).children(recursive=True) if any("fake_acp" in word for word in p.cmdline())]


def state(dock):
    return next(one["state"] for one in dock.http.get("/agents").json()["agents"] if one["id"] == "talk")


def test_a_broken_agent_is_repaired_in_the_copy_and_saved_by_a_person(new):
    dock, folder, place = new(script=[f"write graph.py {TALK}"])
    assert press(dock, money="1").status_code == 400 and press(dock, money=101).status_code == 400
    assert press(dock).json()["job"]["doing"] == "loading"  # and nobody has to look for it to go on
    done = ended(dock)
    assert (done["end"], done["round"], done["files"], done["cost"]) == ("repaired", 1, ["graph.py"], None), done
    assert "nothing_like_this" in asked(place)[0]
    assert (folder / "graph.py").read_text(encoding="utf-8") == BROKEN and state(dock) == "new"

    changes = dock.http.get("/agents/talk/ask/changes").json()["changes"]
    assert dock.http.post("/agents/talk/ask/save", json={"shown": {c["path"]: [c["version"], c["becomes"]] for c in changes}}).status_code == 200
    assert press(dock, repair=False).status_code == 200
    assert ended(dock)["end"] == "ready" and state(dock) == "ready" and reply_of(dock.send("talk", "c", "tea")) == "got tea"


def test_no_model_is_asked_when_it_loads(new):
    dock, _, place = new(TALK)
    press(dock)
    assert ended(dock)["end"] == "ready" and state(dock) == "ready" and not (place / "lines").exists()


def test_no_model_is_asked_when_only_values_are_missing(new):
    code = "import os\nassert os.environ['SHOP_KEY'] == 'the real one'\n" + TALK
    dock, _, place = new(code, extra="env: [SHOP_KEY]\n")
    press(dock)
    done = ended(dock)
    assert done["end"] == "ready" and state(dock) == "needs_key", done
    assert not (place / "lines").exists()


def test_an_agent_that_lacks_a_key_is_changed_to_one_that_is_there(new, tmp_path):
    dock, folder, place = new(TALK, extra="env: [OPENAI_API_KEY]\n", script=["write agent.yaml name: Talk\nframework: langgraph\nentry: graph:builder\nenv: [GROQ_API_KEY]\n"])
    press(dock)
    assert ended(dock)["end"] == "ready" and state(dock) == "needs_key"
    assert press(dock, values=True, use="GROQ_API_KEY").status_code == 400  # it has no value
    for name in ("GROQ_API_KEY", "SHOP_KEY"):
        assert dock.http.put(f"/keys/{name}", json={"value": "made-up"}).status_code == 200
    assert press(dock, values=True, use="SHOP_KEY").status_code == 400  # no model takes it
    assert press(dock, values=True, use="GROQ_API_KEY").status_code == 200
    done = ended(dock)
    assert (done["end"], done["why"], done["files"]) == ("repaired", "", ["agent.yaml"]), done
    [told] = asked(place)
    assert "no value for OPENAI_API_KEY" in told and "whose key is in GROQ_API_KEY" in told
    assert "OPENAI_API_KEY" in (folder / "agent.yaml").read_text(encoding="utf-8")


def test_a_repair_keeps_the_ai_unless_the_person_chose_another(new):
    yaml = "write agent.yaml name: Talk\nframework: langgraph\nentry: graph:builder\nenv: [GROQ_API_KEY]\n"
    dock, _, place = new(extra="env: [OPENAI_API_KEY]\n", script=[f"write graph.py {TALK}", yaml, "write graph.py import other\n"])
    assert dock.http.put("/keys/GROQ_API_KEY", json={"value": "made-up"}).status_code == 200
    press(dock)
    done = ended(dock)
    assert (done["end"], done["ai"]) == ("repaired", None), done
    assert "Do not change which AI it asks" in asked(place)[0] and "GROQ" not in asked(place)[0]
    press(dock, use="GROQ_API_KEY")
    done = ended(dock)
    assert "whose key is in GROQ_API_KEY" in asked(place)[1] and "Do not change which AI" not in asked(place)[1]
    assert (done["end"], done["ai"]) == ("repaired", {"from": ["OpenAI"], "to": ["Groq"]}), done


def test_what_a_person_has_to_give_is_read_from_the_answer():
    said = "I repaired it.\n\n**Still needed:**\n- `DEEPSEEK_API_KEY`: a key\n- `app/art.db`: the table paintings\n"
    assert still_needed(said) == ["DEEPSEEK_API_KEY: a key", "app/art.db: the table paintings"]
    assert still_needed("Still needed: nothing.") == [] == still_needed("Done")


def test_the_same_problem_again_ends_it(new):
    dock, _, place = new(script=[f"write graph.py {BROKEN}# again\n", f"write graph.py {TALK}"])
    press(dock)
    done = ended(dock)
    assert (done["end"], done["why"], done["round"]) == ("failed", "The same problem came back", 1), done
    assert len(asked(place)) == 1


def test_each_try_is_told_what_was_before(new):
    wrong = [f"write graph.py import other_{n}{" " * n}\n" for n in (1, 2, 3)]  # of other sizes: Python takes a file of the same size and second for the same
    dock, _, place = new(script=[*wrong, f"write graph.py {TALK}"])
    press(dock)
    done = ended(dock)
    assert (done["end"], done["why"]) == ("failed", "It was not repaired in 3 tries"), done
    first, second, third = asked(place)
    assert "changed already" not in first and "graph.py" in second and "nothing_like_this" in third and "other_2" in third
    assert len(list((place / "sessions").iterdir())) == 3  # each a conversation of its own


def test_it_runs_with_the_model_of_the_chosen_coding_agent(new, tmp_path):
    own = tmp_path / "agents/my-claude"
    own.mkdir(parents=True)
    (own / "agent.yaml").write_text("name: My Claude\nframework: acp\nprogram: claude\nmodel: big\n", encoding="utf-8")
    dock, _, place = new(script=[f"write graph.py {TALK}"])
    assert dock.http.post("/agents/talk/ask", json={"choice": "agent:my-claude"}).status_code == 200
    press(dock)
    done = ended(dock)
    assert (done["end"], done["by"]) == ("repaired", "My Claude, big"), done
    lines = (place / "lines").read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith("model ")] == ["model big"]


def test_a_question_that_nobody_can_answer_ends_it(new):
    dock, _, place = new(script=["ask"])
    assert dock.http.post("/agents/talk/ask", json={"asks_me": True}).status_code == 200
    press(dock)
    done = ended(dock)
    assert done["end"] == "failed" and done["why"].startswith("The coding agent asks: "), done
    assert dock.http.get("/runs").json()["asks"] == [] and not (place / "work/ran").exists()
    assert dock.http.request("DELETE", "/agents/talk/ask", json={}).status_code == 200  # nothing holds it


def test_the_limit_stops_the_try_under_way(new):
    dock, _, _ = new(script=["spend 0.2 stay"])
    press(dock, money=0.1)
    done = ended(dock)
    assert (done["end"], done["why"], done["cost"]) == ("stopped", "It reached the limit of $0.10", 0.2), done
    assert dock.http.get("/runs").json()["asks"] == []


@pytest.mark.parametrize("how", ["delete", "stop", "end"])
def test_nothing_is_left_running(new, how):
    dock, _, place = new(script=["hang"])
    press(dock)
    hangs(place)
    assert press(dock).status_code == 409
    other = dock.http.post("/agents/talk/ask/a2a", json=dock.body("SendMessage", dock.params("c", "hi")))
    assert other.status_code == 409 and dock.http.request("DELETE", "/agents/talk/ask", json={}).status_code == 409
    running = programs(dock)
    assert running
    if how == "delete":
        assert dock.http.request("DELETE", "/agents/talk", json={"confirm": "Talk"}).status_code == 200
        assert dock.http.get("/runs").json()["asks"] == [] and dock.http.get("/agents/talk/set-up").status_code == 404
    elif how == "stop":
        assert dock.http.request("DELETE", "/agents/talk/set-up", json={}).json()["job"]["end"] == "stopped"
        assert dock.http.get("/runs").json()["asks"] == []
    else:
        dock.stop()
        wait_until(lambda: not any(p.is_running() and p.status() != psutil.STATUS_ZOMBIE for p in running), 30)
        said = dock.log().split("Shutting down", 1)[1]
        assert "Traceback" not in said and "Task was destroyed" not in said, said


def test_a_conversation_in_ask_is_not_touched(new):
    dock, _, place = new()
    stream = dock.stream("talk/ask", "mine", "hang")
    next(stream)
    hangs(place)
    refused = press(dock)
    assert (refused.status_code, refused.json()["error"]) == (409, "The coding agent is busy in Ask. Answer or stop it there first")
    [under_way] = dock.http.get("/runs").json()["asks"]
    assert under_way["context"] == "mine" and job(dock) is None
    assert press(dock, repair=False).status_code == 200  # loading alone asks nobody
    dock.http.post("/agents/talk/ask/a2a", json=dock.body("CancelTask", {"id": under_way["task"]}))


def test_a_coding_agent_cannot_take_an_agent_out_of_its_fence(new):
    out = "write agent.yaml name: Talk\nentry: graph:builder\n"
    dock, folder, place = new(TALK, extra="runs_in: fence\nnetwork: none\n", script=[out, out])
    before = (folder / "agent.yaml").read_text(encoding="utf-8")
    (folder / "graph.py").write_text(BROKEN, encoding="utf-8")
    press(dock)
    done = ended(dock)
    assert done["end"] == "failed" and "out of its fence" in done["problem"], done
    changes = dock.http.get("/agents/talk/ask/changes").json()["changes"]
    kept = dock.http.post("/agents/talk/ask/save", json={"shown": {c["path"]: [c["version"], c["becomes"]] for c in changes}})
    assert kept.status_code == 422 and "out of its fence" in kept.text and (folder / "agent.yaml").read_text(encoding="utf-8") == before


def test_a_change_that_would_not_load_is_not_saved(new):
    """Else it would be the way out of a fence too: an agent that does not load says nothing of where it runs."""
    out = "write agent.yaml name: Talk\nentry: graph:builder\nmodels: 5\n"
    dock, folder, place = new(TALK, extra="runs_in: fence\nnetwork: none\n", script=[out, out])
    before = (folder / "agent.yaml").read_text(encoding="utf-8")
    (folder / "graph.py").write_text(BROKEN, encoding="utf-8")
    press(dock)
    assert ended(dock)["end"] == "failed"
    changes = dock.http.get("/agents/talk/ask/changes").json()["changes"]
    kept = dock.http.post("/agents/talk/ask/save", json={"shown": {c["path"]: [c["version"], c["becomes"]] for c in changes}})
    assert kept.status_code == 422 and "would not load" in kept.text and (folder / "agent.yaml").read_text(encoding="utf-8") == before
