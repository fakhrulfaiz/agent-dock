"""A coding agent changes a copy of an agent, and an agent is made from a folder. The program is a stand-in (fake_acp.py)."""

import pytest

from helpers import reply_of, state_of, write_agent
from samples import fake_programs
from test_connect import TALK


@pytest.fixture
def helped(server, tmp_path):
    """(the service, the agent's folder, a request to its coding agent)"""
    folder = write_agent(tmp_path / "agents", "talk", TALK)
    (folder / "notes.md").write_bytes(b"one\n")
    (folder / ".env").write_text("SECRET=1")
    dock = server(fake_programs(tmp_path / "bin", "opencode") | {"DOCK_EDIT": "1"})

    def ask(text):
        answer = dock.http.post("/agents/talk/ask/a2a", json=dock.body("SendMessage", dock.params("c", text))).json()
        return answer["result"]["task"]

    return dock, folder, ask


def shown(changes):
    return {"shown": {c["path"]: [c["version"], c["becomes"]] for c in changes}}


def test_its_changes_count_when_they_are_saved(helped, tmp_path):
    dock, folder, ask = helped
    assert dock.http.get("/agents/talk/ask").json()["choice"] == "program:opencode"
    assert reply_of(ask("write new/idea.py x = 1")) == "written"
    ask("write notes.md two")
    ask("delete graph.py")
    copy = tmp_path / "state/ask/talk/work"
    assert not (copy / ".env").exists() and (folder / "notes.md").read_text() == "one\n" and (folder / "graph.py").exists()

    changes = dock.http.get("/agents/talk/ask/changes").json()["changes"]
    assert [(c["path"], c["before"].replace("\r\n", "\n")[:3], c["after"]) for c in changes] == [("graph.py", "\nim", None), ("new/idea.py", "", "x = 1"), ("notes.md", "one", "two")]
    assert not dock.http.post("/agents/talk/ask/check", json={}).json()["ok"]
    ask("write notes.md three")
    assert dock.http.post("/agents/talk/ask/save", json=shown(changes)).status_code == 409  # not what was shown
    changes = dock.http.get("/agents/talk/ask/changes").json()["changes"]
    saved = dock.http.post("/agents/talk/ask/save", json=shown(changes))
    assert saved.status_code == 200, saved.text
    assert (folder / "notes.md").read_text() == "three" and (folder / "new/idea.py").exists() and not (folder / "graph.py").exists()
    assert dock.http.get("/agents/talk/ask/changes").json() == {"changes": [], "clash": None}
    assert len(dock.http.get("/agents/talk/ask/conversations/c").json()["runs"]) == 4
    assert dock.http.get("/agents/talk/runs").json()["runs"] == []  # they are not runs of the agent itself


def test_a_change_of_a_person_is_not_lost(helped):
    dock, folder, ask = helped
    ask("write notes.md theirs")
    (folder / "notes.md").write_bytes(b"mine")
    (folder / "more.md").write_bytes(b"new")
    ask("write other.md x")
    found = dock.http.get("/agents/talk/ask/changes").json()
    assert found["clash"] == "notes.md" and [c["path"] for c in found["changes"]] == ["notes.md", "other.md"]
    refused = dock.http.post("/agents/talk/ask/save", json=shown(found["changes"]))
    assert refused.status_code == 409 and (folder / "notes.md").read_text() == "mine" and not (folder / "other.md").exists()
    assert dock.http.request("DELETE", "/agents/talk/ask", json={}).status_code == 200
    assert dock.http.get("/agents/talk/ask/changes").json()["changes"] == []


def test_it_still_asks_before_a_command(helped):
    dock, _, ask = helped
    assert state_of(ask("ask")) == "INPUT_REQUIRED"
    assert reply_of(ask("reject")) != "a"
    other = dock.http.post("/agents/talk/ask/a2a", json={}, headers={"Origin": "http://elsewhere.example"})
    assert other.status_code == 403


def test_an_agent_from_a_folder(server, tmp_path):
    project = tmp_path / "project"
    (project / "app").mkdir(parents=True)
    (project / "app/__init__.py").touch()
    (project / "app/flow.py").write_text(TALK.replace("builder = ", 'import os\nKEY = os.getenv("SHOP_API_KEY")\nbuilder = ') + "graph = builder.compile()\n", encoding="utf-8")
    (project / "requirements.txt").write_text("httpx>=0.27  # calls\n-r more.txt\n", encoding="utf-8")
    (project / ".env").write_text("SHOP_API_KEY=1", encoding="utf-8")
    dock = server({"DOCK_EDIT": "1", "SHOP_API_KEY": "k"})
    made = dock.http.post("/bring", json={"path": str(project), "id": "shop", "name": "Shop"})
    assert made.status_code == 200, made.text
    folder = tmp_path / "agents/shop"
    about = (folder / "agent.yaml").read_text(encoding="utf-8")
    assert "framework: langgraph\nentry: 'app.flow:builder'\nenv: [SHOP_API_KEY]" in about and not (folder / ".env").exists()
    packages = (folder / "pyproject.toml").read_text(encoding="utf-8")
    assert '"httpx>=0.27"' in packages and '"langgraph==' in packages
    assert dock.http.post("/bring", json={"path": str(tmp_path), "id": "all", "name": "All"}).status_code == 400  # holds the agents
    web = tmp_path / "web"
    web.mkdir()
    (web / "package.json").write_text('{"main": "app.js", "dependencies": {"x": "1.0.0"}}', encoding="utf-8")
    assert dock.http.post("/bring", json={"path": str(web), "id": "web", "name": "Web"}).status_code == 200
    about = (tmp_path / "agents/web/agent.yaml").read_text(encoding="utf-8")
    assert "command: node app.js" in about and "build: npm install" in about and (tmp_path / "agents/web/dock.mjs").is_file()
    assert dock.http.post("/bring", json={"path": "project", "id": "x", "name": "X"}).status_code == 400

    (project / "app/flow.py").write_text("def main():\n    print(input())\n", encoding="utf-8")
    assert dock.http.post("/bring", json={"path": str(project), "id": "plain", "name": "Plain"}).status_code == 200
    assert "framework: python" in (tmp_path / "agents/plain/agent.yaml").read_text(encoding="utf-8")
