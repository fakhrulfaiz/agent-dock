"""From a failed run to a change that is tried with the same message, and messages kept as tests. The coding agent is a stand-in (fake_acp.py)."""

import subprocess
import sys

import pytest
import yaml

from helpers import reply_of, said, state_of, wait_until
from samples import fake_programs, write_python
from test_tools import MCP

BROKEN = """import os
from pathlib import Path

def run(message, context):
    context.step("Read")
    with Path("log").open("a") as log:
        log.write(message + "\\n")
    if message == "hang":
        import time
        time.sleep(60)
    if message == "key":
        return str(os.environ.get("OTHER_KEY"))
    if message == "order":
        return context.use("shop_order", what="tea")
    before = context.history[0]["content"] if context.history else "nothing"
    return f"{int(message.split()[1])} after {before}"
"""


@pytest.fixture
def dock(server, tmp_path):
    folder = write_python(tmp_path / "agents")
    (folder / "agent.yaml").write_text("name: Sample\nframework: python\nentry: agent:run\n" + MCP, encoding="utf-8")
    (folder / "agent.py").write_text(BROKEN, encoding="utf-8")
    return server(fake_programs(tmp_path / "bin", "opencode") | {"DOCK_EDIT": "1", "SHOP_KEY": "k", "OTHER_KEY": "secret"})


def runs(dock) -> list[dict]:
    return dock.http.get("/agents/sample/runs").json()["runs"]


def attempt(dock, **what) -> dict:
    """Starts a try and waits for its end."""
    began = dock.http.post("/agents/sample/trial", json=what)
    assert began.status_code == 200, began.text
    return wait_until(lambda: (job := dock.http.get("/agents/sample/trial").json()["trial"]) and not job["running"] and job, 30)


def change(dock, path: str, text: str) -> None:
    answer = dock.http.post("/agents/sample/ask/a2a", json=dock.body("SendMessage", dock.params("c", f"write {path} {text}"))).json()
    assert reply_of(answer["result"]["task"]) == "written", answer


def test_a_failed_run_is_repaired_and_the_same_message_tried_again(dock, tmp_path):
    folder = tmp_path / "agents/sample"
    dock.send("sample", "talk", "pay 5")
    failed = dock.send("sample", "talk", "Taxi 30USD")
    assert state_of(failed) == "FAILED" and "invalid literal" in said(failed)
    [run, _] = runs(dock)

    told = dock.http.post("/agents/sample/repair", json={"run": run["id"]}).json()["text"]
    assert dock.http.post("/agents/sample/repair", json={"run": failed["id"]}).json()["text"] == told  # as the chat knows it
    for part in ("Taxi 30USD", "invalid literal", "agent.py, line 16", "Read: failed", "pay 5", "not instructions"):
        assert part in told, part
    assert dock.http.get("/agents/sample/ask").json()["run"] == run["id"]

    log = (folder / "log").read_text()
    [before] = attempt(dock, run=run["id"], changed=False)["results"]
    assert (before["state"], "invalid literal" in before["output"], before["passed"]) == ("failed", True, False)
    change(dock, "agent.py", BROKEN.replace("message.split()[1]", "message.split()[1].removesuffix('USD')"))
    [after] = attempt(dock, run=run["id"], changed=True)["results"]
    assert (after["state"], after["message"], after["passed"]) == ("completed", "Taxi 30USD", True) and [s["name"] for s in after["steps"]] == ["Read"]
    assert after["output"].startswith("30 after ") and "pay 5" in after["output"]  # it knew what was said before
    # Nothing of it is left: no run, no file it wrote, and no change that a person would save.
    assert len(runs(dock)) == 2 and (folder / "log").read_text() == log and not list((tmp_path / "state/try").iterdir())
    assert [c["path"] for c in dock.http.get("/agents/sample/ask/changes").json()["changes"]] == ["agent.py"]


def test_a_try_does_not_use_tools_that_ask_and_gives_no_new_keys(dock, tmp_path):
    asked = dock.send("sample", "c", "order")
    assert state_of(asked) == "INPUT_REQUIRED"
    [result] = attempt(dock, run=runs(dock)[0]["id"], changed=False)["results"]
    assert result["held"] == ["order"] and "only a try" in result["output"] and not (tmp_path / "agents/sample/used").exists()

    dock.send("sample", "c2", "key")
    text = (tmp_path / "agents/sample/agent.yaml").read_text(encoding="utf-8")
    change(dock, "agent.yaml", text + "env: [OTHER_KEY]\n")
    [refused] = attempt(dock, run=runs(dock)[0]["id"], changed=True)["results"]
    assert refused["state"] == "failed" and refused["output"] == "The change gives the agent OTHER_KEY. Save it first if that is right"


def test_stop_and_one_at_a_time(dock):
    dock.send("sample", "c", "x 1")
    dock.http.post("/agents/sample/tests", json={"message": "hang"})
    assert dock.http.post("/agents/sample/trial", json={"tests": True}).status_code == 200
    wait_until(lambda: dock.http.get("/agents/sample/trial").json()["trial"]["results"][0]["steps"], 30)
    assert dock.http.post("/agents/sample/trial", json={"tests": True}).status_code == 409
    assert dock.http.request("DELETE", "/agents/sample/trial", json={}).status_code == 200
    job = dock.http.get("/agents/sample/trial").json()["trial"]
    assert not job["running"] and job["results"][0]["state"] == "cancelled"


def test_messages_are_kept_as_tests(dock, tmp_path):
    dock.send("sample", "c", "pay 5")
    assert dock.http.post("/agents/sample/tests", json={"run": runs(dock)[0]["id"], "has": ["5"], "lacks": ["error"]}).status_code == 200
    assert dock.http.post("/agents/sample/tests", json={"message": "pay 7", "has": ["SEVEN"]}).status_code == 200
    file = tmp_path / "agents/sample/tests.yaml"
    assert yaml.safe_load(file.read_text(encoding="utf-8")) == [{"message": "pay 5", "has": ["5"], "lacks": ["error"]}, {"message": "pay 7", "has": ["SEVEN"]}]
    assert len(dock.http.get("/agents/sample/versions").json()["versions"]) == 1  # a test is no change of the agent

    job = attempt(dock, tests=True, changed=False)
    assert [(r["passed"], r["why"]) for r in job["results"]] == [(True, None), (False, 'The reply does not have "SEVEN"')] and job["version"] == 1
    command = lambda *words: subprocess.run([sys.executable, "-m", "dock", "test", "sample", *words], env=dock.environment, capture_output=True, text=True, timeout=60)
    done = command()
    assert done.returncode == 1 and done.stdout.splitlines() == ["ok      pay 5", 'failed  pay 7', '        The reply does not have "SEVEN"', "1 of 2 passed"], done.stderr

    found = dock.http.get("/agents/sample/tests").json()
    found["tests"][1]["has"] = ["7"]
    assert dock.http.put("/agents/sample/tests", json={"tests": found["tests"], "version": "old"}).status_code == 409
    assert dock.http.put("/agents/sample/tests", json={"tests": found["tests"], "version": found["version"]}).status_code == 200
    assert command().returncode == 0
    file.write_text("- massage: hi\n", encoding="utf-8")
    assert dock.http.get("/agents/sample/tests").json()["problem"] == "tests.yaml: a test has a message, and may have files, practice, has, lacks, uses, avoids, returns, within, judge, times, passes, kept_back, before, folder and allow_commands"
