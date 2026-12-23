"""Everything of a person in one file, and back again."""

import os
import subprocess
import sys
import zipfile

import pytest

from dock.backup import restore, save, what
from dock.config import Settings
from dock.files import FileProblem
from helpers import reply_of, write_agent
from test_connect import TALK


def settings(root):
    return Settings(agents_dir=root / "agents", state_dir=root / "state", host="", port=0, idle_seconds=1)


def test_to_another_computer(server, tmp_path):
    old, new = tmp_path, tmp_path / "new"
    folder = write_agent(old / "agents", "talk", TALK)
    (folder / ".venv/lib").mkdir(parents=True)
    (folder / ".venv/lib/big.py").write_text("x", encoding="utf-8")
    (folder / "own.db").write_bytes(b"\0data")
    (folder / "run.sh").write_text("true", encoding="utf-8")
    (folder / "run.sh").chmod(0o755)
    dock = server({"DOCK_EDIT": "1"})
    assert reply_of(dock.send("talk", "c", "tea")) == "got tea"
    assert dock.http.put("/keys/SHOP_KEY", json={"value": "very-secret"}).status_code == 200

    file = tmp_path / "all.zip"
    save(settings(old), file)  # while it runs
    dock.stop()
    with zipfile.ZipFile(file) as packed:
        names = packed.namelist()
        assert {"agents/talk/graph.py", "agents/talk/own.db", "state/talk.dock.sqlite3"} <= set(names)
        assert not [n for n in names if ".venv" in n or n.endswith(("-wal", "-shm")) or "in-use" in n]
        assert b"very-secret" not in b"".join(map(packed.read, names))
    with pytest.raises(FileProblem, match="already"):
        save(settings(old), file)

    # The new one has an agent and conversations of its own, which are kept aside.
    write_agent(new / "agents", "talk", TALK.replace("got ", "other "))
    write_agent(new / "agents", "stays", TALK)
    (new / "state").mkdir()
    (new / "state/talk.dock.sqlite3").write_bytes(b"other")
    about = what(settings(new), file)
    assert (about["agents"], about["replaced"]) == (["talk"], ["talk"]) and about["conversations"]
    aside = restore(settings(new), file)
    assert "other " in (aside / "agents/talk/graph.py").read_text(encoding="utf-8") and (aside / "state/talk.dock.sqlite3").read_bytes() == b"other"
    assert (new / "agents/stays/graph.py").exists() and (new / "agents/talk/own.db").read_bytes() == b"\0data"
    if os.name == "posix":
        assert os.access(new / "agents/talk/run.sh", os.X_OK) and (new / "state/talk.dock.sqlite3").stat().st_mode & 0o077 == 0

    dock = server({"DOCK_EDIT": "1", "DOCK_AGENTS_DIR": str(new / "agents"), "DOCK_STATE_DIR": str(new / "state")})
    assert [r["reply"] if "reply" in r else r["output"] for r in dock.http.get("/agents/talk/conversations/c").json()["runs"]] == ["got tea"]
    assert reply_of(dock.send("talk", "c", "milk")) == "got milk"
    assert {k["name"]: k["from"] for k in dock.http.get("/keys").json()["keys"]}.get("SHOP_KEY", "page") == "page"
    env = os.environ | {"DOCK_AGENTS_DIR": str(new / "agents"), "DOCK_STATE_DIR": str(new / "state")}
    busy = subprocess.run([sys.executable, "-c", "from dock.cli import main; main()", "restore", str(file), "--yes"], env=env, capture_output=True, text=True)
    assert busy.returncode and "Stop it first" in busy.stderr


@pytest.mark.parametrize("name", ["agents/../../out.py", "/out.py", "agents/a/../../../out", "elsewhere/x", "agents\\..\\out"])
def test_a_file_that_was_made_to_do_harm(tmp_path, name):
    file = tmp_path / "bad.zip"
    with zipfile.ZipFile(file, "w") as packed:
        packed.writestr("about.json", '{"backup": 1}')
        packed.writestr(zipfile.ZipInfo(name), "x")
    with pytest.raises(FileProblem):
        restore(settings(tmp_path / "here"), file)
    assert not list(tmp_path.rglob("out*")) and not (tmp_path / "here/agents").exists()


def test_from_the_terminal(tmp_path):
    write_agent(tmp_path / "agents", "talk", TALK)
    env = os.environ | {"DOCK_AGENTS_DIR": str(tmp_path / "agents"), "DOCK_STATE_DIR": str(tmp_path / "state")}
    dock = lambda *w, answer="": subprocess.run([sys.executable, "-c", "from dock.cli import main; main()", *w], env=env, input=answer, capture_output=True, text=True, cwd=tmp_path)  # noqa: E731
    made = dock("backup")
    file = next(tmp_path.glob("agent-dock-*.zip"))
    assert made.returncode == 0 and str(file) in made.stdout and "DOCK_TOKEN" in made.stdout
    (tmp_path / "agents/talk/graph.py").write_text("broken", encoding="utf-8")
    assert dock("restore", str(file), answer="n\n").returncode == 1 and (tmp_path / "agents/talk/graph.py").read_text(encoding="utf-8") == "broken"
    assert dock("restore", str(file), answer="y\n").returncode == 0 and "StateGraph" in (tmp_path / "agents/talk/graph.py").read_text(encoding="utf-8")
