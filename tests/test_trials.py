"""Trials: isolated folder copies and command-running tests."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
import yaml

from dock import cases, kinds, trials
from dock.agents import Agent, load_agent
from dock.files import FileProblem
from dock.process import AgentError, Worker
from dock.servers import Server, ServerProblem
from fake_provider import KEY, Provider
from helpers import wait_until
from samples import write_python
from test_harness import FORM


def make_harness_agent(root: Path, folder: str | None = None) -> Agent:
    directory = root / "helper"
    for name, text in kinds.files_for("harness", "helper", FORM).items():
        (directory / name).parent.mkdir(parents=True, exist_ok=True)
        (directory / name).write_text(text, encoding="utf-8")
    if folder is not None:
        with (directory / "agent.yaml").open("a", encoding="utf-8") as file:
            file.write(f"folder: {folder}\n")
    agent = load_agent(root, "helper")
    assert agent is not None and agent.problem is None
    return agent


def test_only_in_copy_allows_commands_when_opted_in(tmp_path):
    agent = make_harness_agent(tmp_path)
    execute_event = {"actions": [{"name": "execute", "args": {"command": "pytest"}}]}
    delete_event = {"actions": [{"name": "delete", "args": {"file_path": "/a.txt"}}]}
    write_event = {"actions": [{"name": "write_file", "args": {"file_path": "/a.txt", "content": "hi"}}]}

    assert trials.only_in_copy(agent, execute_event, allow_commands=False) is False
    assert trials.only_in_copy(agent, execute_event, allow_commands=True) is True
    assert trials.only_in_copy(agent, delete_event, allow_commands=False) is False
    assert trials.only_in_copy(agent, delete_event, allow_commands=True) is True
    assert trials.only_in_copy(agent, write_event, allow_commands=False) is True

    outside = tmp_path / "outside"
    outside.mkdir()
    outside_agent = make_harness_agent(tmp_path / "other", folder=str(outside))
    assert trials.only_in_copy(outside_agent, execute_event, allow_commands=True) is False
    assert trials.only_in_copy(outside_agent, write_event, allow_commands=True) is False


def test_case_roundtrip_preserves_folder_and_allow_commands():
    raw = {"message": "run tests", "folder": "/tmp/sample-proj", "allow_commands": True}
    parsed = cases.case(raw)
    assert parsed.folder == "/tmp/sample-proj"
    assert parsed.allow_commands is True

    dumped = cases.dumped([parsed])
    reloaded = [cases.case(item) for item in yaml.safe_load(dumped)]
    assert reloaded == [parsed]

    plain = cases.case({"message": "hi"})
    assert plain.folder is None
    assert plain.allow_commands is False
    assert "folder" not in plain.written() and "allow_commands" not in plain.written()

    with pytest.raises(FileProblem):
        cases.case({"message": "hi", "allow_commands": "yes"})
    with pytest.raises(FileProblem):
        cases.case({"message": "hi", "folder": 123})


def test_worker_start_with_extra_env_does_not_swallow_server_problem(tmp_path):
    folder = write_python(tmp_path / "agents")
    (folder / "agent.py").write_text("def run(message, context):\n    return message\n", encoding="utf-8")
    agent = load_agent(tmp_path / "agents", folder.name)
    assert agent is not None
    agent.mcp = [Server("shop", command=("missing-mcp",))]

    class FailingServers:
        load = staticmethod(lambda _id: None)

        async def tools_for(self, code, servers):
            raise ServerProblem("shop could not be started")

    async def run():
        worker = Worker(agent, FailingServers())
        try:
            with pytest.raises(AgentError, match="shop could not be started"):
                await worker.start(tmp_path / "cp.sqlite3", extra_env={"DOCK_FOLDER": str(tmp_path)})
        finally:
            await worker.stop()

        tolerant = Worker(agent, FailingServers())
        await tolerant.start(tmp_path / "cp2.sqlite3", extra_env={"DOCK_FOLDER": str(tmp_path)}, allow_gone_servers=True)
        try:
            assert tolerant.gone == ["shop could not be started"]
        finally:
            await tolerant.stop()

    asyncio.run(run())


def test_harness_command_test_runs_in_isolated_folder_copy(server, tmp_path):
    provider = Provider()
    try:
        dock = server({"DOCK_EDIT": "1", "MODEL_KEY": KEY})
        made = dock.http.post("/agents", json={**FORM, "id": "helper", "kind": "harness", "address": provider.url})
        assert made.status_code == 200, made.text
        agent_dir = tmp_path / "agents/helper"
        assert dock.http.put("/agents/helper/harness", json={"changes": [{"part": "commands", "level": "ask"}]}).status_code == 200

        proj = tmp_path / "sample-proj"
        proj.mkdir()
        (proj / "note.txt").write_text("original", encoding="utf-8")
        (proj / ".git").mkdir()
        (proj / ".git/HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (proj / "node_modules").mkdir()
        (proj / "node_modules/pkg.js").write_text("x", encoding="utf-8")
        (proj / "__pycache__").mkdir()
        (proj / "__pycache__/mod.pyc").write_bytes(b"pyc")

        # Without allow_commands, execute interrupts and stops at input_required.
        tests_payload = [
            {
                "message": f"use execute {json.dumps({'command': 'echo updated > note.txt'})}",
                "folder": str(proj),
                "has": ["Hello there"],
            }
        ]
        (agent_dir / "tests.yaml").write_text(yaml.safe_dump(tests_payload, sort_keys=False), encoding="utf-8")
        assert dock.http.post("/agents/helper/trial", json={"tests": True}).status_code == 200
        job = wait_until(lambda: (t := dock.http.get("/agents/helper/trial").json()["trial"]) and not t["running"] and t, 90)
        assert job["results"][0]["state"] == "input_required"
        assert job["results"][0]["passed"] is False
        assert (proj / "note.txt").read_text(encoding="utf-8") == "original"

        # With allow_commands=True and folder set, execute & delete run inside an isolated copy without touching proj.
        cmd = (
            'python3 -c "from pathlib import Path; '
            "assert Path('note.txt').read_text() == 'original'; "
            "assert not Path('.git').exists() and not Path('node_modules').exists() and not Path('__pycache__').exists(); "
            "Path('note.txt').write_text('mutated')\""
        )
        tests_payload = [
            {
                "message": f"use execute {json.dumps({'command': cmd})}",
                "folder": str(proj),
                "allow_commands": True,
                "has": ["Hello there"],
            },
            {
                "message": f"use delete {json.dumps({'file_path': '/note.txt'})}",
                "folder": str(proj),
                "allow_commands": True,
                "has": ["Hello there"],
            },
        ]
        (agent_dir / "tests.yaml").write_text(yaml.safe_dump(tests_payload, sort_keys=False), encoding="utf-8")
        assert dock.http.post("/agents/helper/trial", json={"tests": True}).status_code == 200
        job = wait_until(lambda: (t := dock.http.get("/agents/helper/trial").json()["trial"]) and not t["running"] and t, 90)
        assert [r["passed"] for r in job["results"]] == [True, True], job
        assert (proj / "note.txt").read_text(encoding="utf-8") == "original"

        # Missing folder fails cleanly.
        (agent_dir / "tests.yaml").write_text(
            yaml.safe_dump([{"message": "hi", "folder": str(tmp_path / "missing-proj"), "allow_commands": True}], sort_keys=False),
            encoding="utf-8",
        )
        assert dock.http.post("/agents/helper/trial", json={"tests": True}).status_code == 200
        job = wait_until(lambda: (t := dock.http.get("/agents/helper/trial").json()["trial"]) and not t["running"] and t, 90)
        assert job["results"][0]["state"] == "failed" and "There is no folder" in job["results"][0]["why"]
    finally:
        provider.close()
