"""`runs_in: sandbox`: the agent's process is in a sandbox, and all else is as for an agent on this computer."""

import json
import sys

import pytest

import fake_sandbox
from fake_provider import KEY, Provider
from helpers import reply_of, said, state_of, wait_until
from samples import write_sample
from test_connections import COUNTED, FUNCTION, last_run

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the stand-in for a sandbox needs a shell")


@pytest.fixture
def sandboxes(tmp_path):
    one = fake_sandbox.Sandboxes(tmp_path / "there")
    yield one
    one.close()


@pytest.fixture
def start(server, sandboxes):
    started = []

    def make(**more):
        if started:
            started[-1].stop()  # one service for each state folder
        started.append(server({"DOCK_SANDBOX_URL": sandboxes.url, "AGENTRY_SANDBOX_KEY": fake_sandbox.KEY, "DOCK_EDIT": "1", **more}))
        return started[-1]

    return make


def there(directory, **settings):
    path = directory / "agent.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "runs_in: sandbox\n" + "".join(f"{k}: {v}\n" for k, v in settings.items()), encoding="utf-8")
    return directory


@pytest.mark.parametrize("kind", ["python", "langgraph", "program"])
def test_an_agent_works_there(start, sandboxes, tmp_path, kind):
    here = there(write_sample(kind, tmp_path / "agents"))
    (here / ".env").write_text("SECRET=1", encoding="utf-8")
    dock = start()
    assert dock.http.get("/agents/sample/inside", timeout=90).json()["ok"]
    assert reply_of(dock.send("sample", "c", "one")) == "got one"
    assert said(dock.send("sample", "c", "boom")) == "it broke"
    assert said(dock.send("sample", "c", "crash")) == "The agent's process stopped"

    if kind != "langgraph":
        assert "1,2" in reply_of(dock.send("sample", "c", "look", files={"a.csv": b"1,2"}))
    file = dock.send("sample", "c", "give it")["artifacts"][0]["parts"][0]
    assert dock.http.get(file["url"]).content.startswith(b"\x89PNG")

    hanging = dock.stream("sample", "c", "hang")
    task_id = next(hanging)["task"]["id"]
    [folder] = (tmp_path / "there").glob("*/workspace/agent-dock/agent")
    wait_until(lambda: "start hang" in (folder / "lines").read_text(), 30)
    assert state_of(dock.rpc("sample", "CancelTask", {"id": task_id})["result"]) == "CANCELED"
    list(hanging)
    assert not (here / "lines").exists() and not (folder / ".env").exists()

    # Its code changes: the new files go there, one that is gone goes there too, and what it wrote stays.
    (here / "act.py").rename(here / "acting.py")
    code = here / {"python": "agent.py", "langgraph": "graph.py", "program": "agent.py"}[kind]
    code.write_text(code.read_text(encoding="utf-8").replace("from act import", "from acting import"), encoding="utf-8")
    assert reply_of(dock.send("sample", "c", "two")) == "got two"
    assert not (folder / "act.py").exists() and "start one" in (folder / "lines").read_text()

    code.write_text("\nimport nothing_like_it\n", encoding="utf-8")
    inside = dock.http.get("/agents/sample/inside").json()
    assert (inside["ok"], inside["where"]) == (False, {"file": code.name, "line": 2})
    assert len(sandboxes.made) == 1
    dock.stop()
    wait_until(lambda: not sandboxes.running(), 10)


def test_after_a_restart_it_goes_on_in_the_same_sandbox(start, sandboxes, tmp_path):
    there(write_sample("python", tmp_path / "agents"))
    dock = start()
    assert reply_of(dock.send("sample", "c", "one")) == "got one"
    dock.process.kill()  # so that nobody ends what runs there
    dock.process.wait()
    left = sandboxes.running()
    assert left
    sandboxes.made["sbx_1"]["state"] = "stopped"
    dock = start()
    assert reply_of(dock.send("sample", "c", "two")) == "got two"
    assert len(sandboxes.made) == 1 and sandboxes.made["sbx_1"]["state"] == "running"
    wait_until(lambda: not set(left) & set(sandboxes.running()), 10)


def test_the_key_of_its_model_stays_here(start, sandboxes, tmp_path):
    provider = Provider()
    folder = write_sample("python", tmp_path / "agents")
    (folder / "agent.py").write_text(FUNCTION, encoding="utf-8")
    there(folder, connection="deepseek")
    try:
        dock = start(DEEPSEEK_API_KEY=KEY, DOCK_DEEPSEEK_URL=provider.url)
        seen = json.loads(reply_of(dock.send("sample", "c", "environment")))
        assert KEY not in json.dumps(seen) and fake_sandbox.KEY not in json.dumps(seen)
        assert str(tmp_path / "there") in seen["HOME"] and "DOCK_TOKEN" not in seen
        for message in ("whole", "in pieces"):
            assert reply_of(dock.send("sample", "c", message)) == "Hello there"
            assert last_run(dock)["usage"] == COUNTED
        assert KEY.encode() not in b"".join(sandboxes.typed) and all(one["key"] == KEY for one in provider.asked)
    finally:
        provider.close()


def test_what_can_be_wrong_is_said_in_one_sentence(start, server, sandboxes, tmp_path):
    folder = there(write_sample("python", tmp_path / "agents"))
    dock = server({"DOCK_SANDBOX_URL": sandboxes.url, "DOCK_EDIT": "1"})
    [listed] = dock.http.get("/agents").json()["agents"]
    assert (listed["state"], listed["problem"]) == ("needs_key", "sample needs AGENTRY_SANDBOX_KEY")
    dock.stop()
    assert said(start(AGENTRY_SANDBOX_KEY="wrong").send("sample", "c", "hi")) == "The sandbox service does not accept AGENTRY_SANDBOX_KEY"
    assert said(start(DOCK_SANDBOX_URL="http://127.0.0.1:9").send("sample", "c", "hi")) == "The sandbox service at http://127.0.0.1:9 does not answer"
    text = (folder / "agent.yaml").read_text(encoding="utf-8")
    (folder / "agent.yaml").write_text(text.replace("sandbox", "moon"), encoding="utf-8")
    assert "runs_in in agent.yaml must be" in start().http.get("/agents").json()["agents"][0]["problem"]


def test_an_agent_with_a_screen_can_use_it(start, sandboxes, tmp_path):
    here = there(write_sample("python", tmp_path / "agents"))
    yaml = here / "agent.yaml"
    yaml.write_text(yaml.read_text(encoding="utf-8").replace("runs_in: sandbox", "runs_in: desktop"), encoding="utf-8")
    (here / "agent.py").write_text("""
def run(message, context):
    if message == "tools":
        return " ".join(tool["name"] for tool in context.tools)
    text, pictures = context.look(message)
    return f"{text} saw {len(pictures)}"
""", encoding="utf-8")
    dock = start()
    assert reply_of(dock.send("sample", "c", "tools")).split() == [f"screen_{name}" for name in ("screenshot", "click", "move", "drag", "scroll", "type", "key", "open_app")]
    assert reply_of(dock.send("sample", "c", "screen_screenshot")).endswith("saw 1")
    assert dock.http.get("/agents/sample/mcp").json()["screen"] is True
    for pid in sandboxes.running():  # as when the sandbox stops
        sandboxes.programs[pid].kill()
    wait_until(lambda: not sandboxes.running(), 10)
    assert reply_of(dock.send("sample", "c", "screen_click")) == "Done saw 0"
    yaml.write_text(yaml.read_text(encoding="utf-8").replace("runs_in: desktop", "runs_in: sandbox"), encoding="utf-8")
    assert dock.http.get("/agents/sample/mcp").json()["screen"] is False
    dock.stop()
    wait_until(lambda: not sandboxes.running(), 10)


def test_what_it_can_reach(start, sandboxes, tmp_path):
    """The internet is there while its packages are installed. The agent itself never starts before it is closed."""
    folder = there(write_sample("python", tmp_path / "agents"), network="none")
    dock = start()
    programs = lambda what: [network for network, does in sandboxes.started if does == what]  # noqa: E731
    assert reply_of(dock.send("sample", "c", "one")) == "got one"
    assert set(programs("setup")) == {"open"} and set(programs("run")) == {"off"}

    # Nothing is new, so nothing is opened again.
    sandboxes.started.clear()
    dock.http.get("/agents/sample/inside", params={"fresh": "1"}, timeout=90)
    assert {network for network, _ in sandboxes.started} == {"off"}

    version = dock.http.get("/agents/sample/files/agent.yaml").json()["version"]
    save = lambda **values: dock.http.put("/agents/sample/settings", json={"version": version, "values": values})  # noqa: E731
    wrong = save(network=["https://example.com/x"])
    assert wrong.status_code == 400 and "https://example.com/x is no address" in wrong.json()["error"]
    assert save(network=["api.example.com", "*.example.org:8443"]).status_code == 200
    sandboxes.started.clear()
    assert reply_of(dock.send("sample", "c", "two")) == "got two"
    assert programs("run")[-1] == ["api.example.com", "*.example.org:8443"]
    assert dock.http.get("/agents/sample/inside").json()["network"] == ["api.example.com", "*.example.org:8443"]

    # What is no longer in agent.yaml is undone.
    text = (folder / "agent.yaml").read_text(encoding="utf-8").split("network:")[0]
    (folder / "agent.yaml").write_text(text, encoding="utf-8")
    sandboxes.started.clear()
    assert reply_of(dock.send("sample", "c", "open")) == "got open" and programs("run")[-1] == "open"

    # When it cannot be closed the agent does not start.
    sandboxes.network_problem = "place 'here' does not offer the network mode 'off'"
    (folder / "agent.yaml").write_text(text + "network: none\n", encoding="utf-8")
    assert "does not offer the network mode 'off'" in said(dock.send("sample", "c", "three"))
    assert "start three" not in "".join(p.read_text() for p in (tmp_path / "there").glob("*/workspace/agent-dock/agent/lines"))


def test_what_a_person_set_in_the_service_stays(start, sandboxes, tmp_path):
    there(write_sample("python", tmp_path / "agents"))
    assert reply_of(start().send("sample", "c", "one")) == "got one"
    sandboxes.made["sbx_1"]["network"] = {"network": "off"}
    assert reply_of(start().send("sample", "c", "two")) == "got two"
    assert sandboxes.made["sbx_1"]["network"] == {"network": "off"}


def test_a_network_needs_a_sandbox(server, tmp_path):
    folder = write_sample("python", tmp_path / "agents")
    with (folder / "agent.yaml").open("a", encoding="utf-8") as about:
        about.write("network: none\n")
    [agent] = server().http.get("/agents").json()["agents"]
    assert agent["problem"] == "network in agent.yaml needs runs_in: on this computer an agent can reach whatever you can"
