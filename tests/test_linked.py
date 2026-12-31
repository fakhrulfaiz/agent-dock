"""An agent whose code stays in a folder of the person."""

import json
import os

from helpers import reply_of, wait_until
from samples import fake_programs

CODE = "def run(message, context):\n    return f'one {message}'\n"


def all_files(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def linked(server, tmp_path, agent="mine", **more):
    theirs = tmp_path / "my project"
    (theirs / "src").mkdir(parents=True)
    (theirs / "agent.py").write_text(CODE, encoding="utf-8")
    (theirs / "src/more.py").write_text("MORE = 1\n", encoding="utf-8")
    (theirs / "requirements.txt").write_text("", encoding="utf-8")
    (theirs / ".env").write_text("KEY=1", encoding="utf-8")
    dock = server({"DOCK_EDIT": "1", **more})
    before = all_files(theirs)
    dock.http.post("/bring", json={"path": str(theirs), "id": agent, "name": "Mine", "stays": True}).raise_for_status()
    dock.http.post(f"/agents/{agent}/set-up", json={}).raise_for_status()
    ready = lambda: next(a for a in dock.http.get("/agents").json()["agents"] if a["id"] == agent)  # noqa: E731
    assert wait_until(lambda: ready()["state"] in ("ready", "failed"), 60) and ready()["state"] == "ready", ready()
    assert ready()["linked"] == str(theirs) and all_files(theirs) == before
    return dock, theirs, before, ready


def test_the_code_stays_where_it_is(server, tmp_path):
    dock, theirs, before, about = linked(server, tmp_path)
    assert reply_of(dock.send("mine", "c1", "hello")) == "one hello"
    assert all_files(theirs) == before  # no agent.yaml, packages or lock file in it
    shown = [f["path"] for f in dock.http.get("/agents/mine/files").json()["files"]]
    assert shown[0] == "agent.yaml" and {"agent.py", "src/more.py"} <= set(shown) and not any(".env" in p or "dock-code" in p for p in shown)

    (theirs / "agent.py").write_text(CODE.replace("one", "two"), encoding="utf-8")  # in another editor
    assert reply_of(dock.send("mine", "c1", "hello")) == "two hello"
    now = dock.http.get("/agents/mine/files/agent.py").json()
    dock.http.put("/agents/mine/files/agent.py", json={"text": CODE.replace("one", "three"), "version": now["version"]}).raise_for_status()
    assert "three" in (theirs / "agent.py").read_text(encoding="utf-8")
    assert len(dock.http.get("/agents/mine/versions").json()["versions"]) == 3
    # Its settings and tests are ours, and nobody can point it at another folder with a file.
    dock.http.post("/agents/mine/tests", json={"message": "hi", "contains": ["hi"]})
    assert not (theirs / "agent.yaml").exists() and not (theirs / "tests.yaml").exists()
    assert dock.http.put("/agents/mine/files/.dock-code", json={"text": str(tmp_path), "version": None}).status_code == 403

    import subprocess, sys as s_, time as t_
    try:
        moved = theirs.rename(tmp_path / "elsewhere")
    except OSError as problem:
        first = t_.monotonic()
        told = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python|uv|git' } | ForEach-Object { \"$($_.ProcessId) $($_.ParentProcessId) $($_.CreationDate.ToString('HH:mm:ss.fff')) $($_.CommandLine)\" }"], capture_output=True, text=True).stdout
        waited = None
        for _ in range(200):
            try:
                theirs.rename(tmp_path / "elsewhere"); waited = t_.monotonic() - first; break
            except OSError:
                t_.sleep(.1)
        raise AssertionError(f"LOOK {problem} free after {waited}\n{told[:3500]}")
    assert "is not there any more" in about()["problem"]
    moved.rename(theirs)
    dock.http.request("DELETE", "/agents/mine", json={"confirm": "Mine"}).raise_for_status()
    assert (theirs / "agent.py").is_file() and (theirs / ".env").is_file() and not (tmp_path / "agents/mine").exists()


def test_it_can_be_tried_and_copied(server, tmp_path):
    dock, theirs, before, about = linked(server, tmp_path)
    kept = dock.http.post("/agents/mine/tests", json={"message": "hey", "contains": ["hey"]})
    assert kept.status_code == 200, kept.text
    assert "hey" in (tmp_path / "agents/mine/tests.yaml").read_text(encoding="utf-8")
    dock.http.post("/agents/mine/trial", json={"tests": True}).raise_for_status()
    found = wait_until(lambda: (one := dock.http.get("/agents/mine/trial").json()["trial"]) and not one["running"] and one, 60)
    assert found["results"][0]["output"] == "one hey", json.dumps(found)[:600]
    dock.http.post("/agents/mine/copy-in", json={}).raise_for_status()
    assert about()["linked"] is None and all_files(theirs) == before
    (theirs / "agent.py").write_text("broken(", encoding="utf-8")
    assert reply_of(dock.send("mine", "c2", "hello")) == "one hello"
    assert not os.path.exists(tmp_path / "agents/mine/.env")


def test_ask_changes_the_folder_only_when_it_is_saved(server, tmp_path):
    dock, theirs, before, _ = linked(server, tmp_path, **fake_programs(tmp_path / "bin", "opencode"))
    dock.http.put("/agents/mine/ask/choice", json={"choice": "program:opencode"})
    dock.http.post("/agents/mine/ask/a2a", json=dock.body("SendMessage", dock.params("c", "hello"))).raise_for_status()
    copy = tmp_path / "state/ask/mine/work"
    (copy / "agent.py").write_text(CODE.replace("one", "asked"), encoding="utf-8")
    assert all_files(theirs) == before
    checked = dock.http.post("/agents/mine/ask/check", json={}).json()
    assert checked["ok"], checked  # with the packages of the copy
    changes = dock.http.get("/agents/mine/ask/changes").json()["changes"]
    assert [c["path"] for c in changes] == ["agent.py"]
    dock.http.post("/agents/mine/ask/save", json={"shown": {c["path"]: [c["version"], c["becomes"]] for c in changes}}).raise_for_status()
    assert {path for path, data in all_files(theirs).items() if before.get(path) != data} == {"agent.py"}
    assert reply_of(dock.send("mine", "c1", "hello")) == "asked hello"


def test_packages_are_those_of_the_folder(tmp_path):
    from dock import linked as links
    from dock.kinds import KINDS

    home, theirs = tmp_path / "home", tmp_path / "theirs"
    home.mkdir(), theirs.mkdir()
    links.link(home, theirs)
    (theirs / "pyproject.toml").write_text('[project]\nname = "shop"\nversion = "1"\ndependencies = ["langgraph==1.0"]\n', encoding="utf-8")
    links.derive(home, KINDS["langgraph"])
    made = (home / "pyproject.toml").read_text(encoding="utf-8")
    assert '"shop"' in made and "package = false" in made and '"langgraph"' not in made and json.dumps(str(theirs)) in made
    (theirs / "pyproject.toml").unlink()
    (theirs / "requirements.txt").write_text("httpx==0.28.1\n", encoding="utf-8")
    links.derive(home, KINDS["langgraph"])
    assert "httpx==0.28.1" in (home / "pyproject.toml").read_text(encoding="utf-8")
