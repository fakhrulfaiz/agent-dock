"""dock build: what goes into an image. That the image works is in test_docker.py."""

import json
from dataclasses import replace

import pytest

from dock import packing
from dock.agents import load_agent
from dock.config import Settings
from dock.files import FileProblem

CODE = "def run(message, context): return 'hi'"


def write(agents, agent_id, more="", about="framework: python\nentry: agent:run\n"):
    (agents / agent_id).mkdir(parents=True)
    (agents / agent_id / "agent.yaml").write_text(about + more)
    (agents / agent_id / "agent.py").write_text(CODE)
    return agents / agent_id


def test_the_files_of_agents_go_in_and_secrets_stay_out(tmp_path):
    agents, put = tmp_path / "agents", tmp_path / "put"
    desk = write(agents, "desk", "agents: [writer]\n")
    write(agents, "writer")
    write(agents, "other")
    (desk / "data").mkdir()
    (desk / "data/large.csv").write_bytes(b"1,2\n" * 300_000)
    (desk / "uv.lock").write_text("version = 1\n")
    for name in (".env", "prod.env", "my.key", ".venv/python", "node_modules/a.js", ".git/config"):
        (desk / name).parent.mkdir(exist_ok=True)
        (desk / name).write_text("SECRET")
    (desk / "data/link").symlink_to(tmp_path)

    packed = packing.collect(agents, ["desk"], put)
    assert packed.ids == ["desk", "writer"] and packed.base == "plain"  # those it asks come too
    assert {p.relative_to(put).as_posix() for p in put.rglob("*") if p.is_file()} == {
        "desk/agent.yaml", "desk/agent.py", "desk/data/large.csv", "desk/uv.lock", "writer/agent.yaml", "writer/agent.py"}
    assert packed.left_out == ["desk/.env", "desk/data/link", "desk/my.key", "desk/prod.env"]


def test_what_cannot_go_into_an_image_is_said(tmp_path):
    agents = tmp_path / "agents"
    write(agents, "there", "runs_in: sandbox\n")
    write(agents, "broken", "takes: 5\n")
    write(agents, "coder", about="framework: acp\nprogram: opencode\nfolder: /home/me/project\n")
    for agent, said in (("there", "runs in a sandbox"), ("broken", "takes"), ("coder", "folder of this computer"), ("nobody", "There is no agent nobody")):
        with pytest.raises(FileProblem, match=said):
            packing.collect(agents, [agent], tmp_path / agent)


def test_agents_that_need_node_get_the_image_with_it(tmp_path):
    agents = tmp_path / "agents"
    write(agents, "plain", "mcp: {files: {command: 'npx -y some-server'}}\n")
    assert packing.collect(agents, ["plain"], tmp_path / "a").base == "node"
    write(agents, "script", about="framework: program\ncommand: node agent.mjs\n")
    assert packing.collect(agents, ["script"], tmp_path / "b").base == "node"


def test_the_port_of_a_host_that_chooses_it(monkeypatch):
    for name in ("DOCK_PORT", "PORT"):
        monkeypatch.delenv(name, raising=False)
    assert Settings.from_env().port == 8790
    monkeypatch.setenv("PORT", "8080")
    assert Settings.from_env().port == 8080
    monkeypatch.setenv("DOCK_PORT", "9000")
    assert Settings.from_env().port == 9000


def test_a_graph_can_be_taken_to_another_server(tmp_path):
    agents, target = tmp_path / "agents", tmp_path / "out"
    about = "entry: agent:builder\nenv: [MY_KEY, OPENAI_API_KEY=WORK_KEY]\n"
    folder = write(agents, "desk", about=about)
    (folder / ".env").write_text("SECRET")
    notes = packing.export(agents, "desk", target)
    assert json.loads((target / "langgraph.json").read_text()) == {"python_version": "3.12", "dependencies": ["."], "graphs": {"desk": "./agent.py:builder"}, "env": ".env"}
    assert (target / ".env").read_text() == "MY_KEY=\nOPENAI_API_KEY=\n" and (target / "agent.py").read_text() == CODE
    assert not any("dock_tools" in note for note in notes)
    (folder / "agent.py").write_text("from dock_tools import mcp_tools\n")
    assert any("agent.py" in note and "dock_tools" in note for note in packing.export(agents, "desk", tmp_path / "again"))
    with pytest.raises(FileProblem, match="not empty"):
        packing.export(agents, "desk", target)
    write(agents, "other")
    with pytest.raises(FileProblem, match="Only LangGraph agents"):
        packing.export(agents, "other", tmp_path / "third")


def test_the_page_is_told_how_an_agent_gets_out(tmp_path):
    agents = tmp_path / "agents"
    desk = write(agents, "desk", "agents: [writer]\nenv: [MY_KEY]\n", about="entry: agent:builder\n")
    write(agents, "writer", "env: [OPENAI_API_KEY=WORK_KEY]\n")
    (desk / ".env").write_text("SECRET")
    settings = replace(Settings.from_env(), agents_dir=agents, port=8790)

    found = packing.plan(settings, load_agent(agents, "desk"))
    assert found["problem"] is None and found["with"] == ["writer"] and found["left_out"] == ["desk/.env"] and found["keys"] == ["MY_KEY", "WORK_KEY"]
    assert "dock build desk --tag desk" in found["build"] and str(agents) in found["build"] and "dock export desk" in found["export"]
    assert "-p 127.0.0.1:8791:8790" in found["start"] and "-e MY_KEY -e WORK_KEY desk" in found["start"]  # 8790 is taken by this one
    assert found["address"] == "http://127.0.0.1:8791/agents/desk"

    write(agents, "there", "runs_in: sandbox\n")
    found = packing.plan(settings, load_agent(agents, "there"))
    assert "runs in a sandbox" in found["problem"] and "build" not in found and found["export"] is None
