"""What differs between Linux and Windows: no process stays behind, and no name or path leads out of an agent."""

import subprocess
import sys

import psutil
import pytest

from dock import files
from dock.agents import allowed_variable
from dock.system.names import good_on_windows
from helpers import Server, link, reply_of, running, state_of, wait_until, write_agent

FAMILY = """
    import subprocess, sys, time
    from typing import TypedDict
    from langgraph.graph import END, START, StateGraph

    class State(TypedDict):
        text: str

    CHILD = "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)']); time.sleep(600)"

    def work(state):
        subprocess.Popen([sys.executable, "-c", CHILD])
        print("naïve ✓")
        if state["text"] == "block":
            time.sleep(600)
        return {"text": state["text"] + " ✓"}

    builder = StateGraph(State)
    builder.add_node("work", work)
    builder.add_edge(START, "work")
    builder.add_edge("work", END)
"""


@pytest.mark.parametrize("end", ["stop", "idle", "input ends", "killed"])
def test_no_process_is_left(tmp_path, end):
    root = tmp_path / "My agents é ✓"  # a path like this must work as well
    write_agent(root / "agents", "family", FAMILY)
    dock = Server(root, {"DOCK_IDLE_MINUTES": "0.02"} if end == "idle" else None).start()
    try:
        if end in ("idle", "input ends"):
            assert reply_of(dock.send("family", "c", "hi")) == "hi ✓"
            wait_until(lambda: "naïve ✓" in dock.log())
        else:
            stream = dock.stream("family", "c", "block")
            task = next(stream)["task"]["id"]
        if end != "idle":
            # The agent, its child and its grandchild. In Windows each Python of an environment is two processes.
            wait_until(lambda: sum("time.sleep(600)" in " ".join(command_of(p)) for p in psutil.Process(dock.process.pid).children(True)) >= 2)
        family = [p.pid for pid in dock.agent_processes() for p in [psutil.Process(pid), *psutil.Process(pid).children(True)]]
        assert family or end == "idle"
        if end == "stop":
            assert state_of(dock.rpc("family", "CancelTask", {"id": task})["result"]) == "CANCELED"
            assert not dock.agent_processes()
        elif end == "idle":
            wait_until(lambda: not dock.agent_processes())
        elif end == "input ends":
            dock.process.stdin.close()
            assert dock.process.wait(15) == 0
        else:
            dock.process.kill()
            dock.process.wait(15)
        wait_until(lambda: not [pid for pid in family if running(pid)], 5)
    finally:
        dock.stop()


def command_of(process) -> list[str]:
    try:
        return process.cmdline()
    except psutil.Error:
        return []


def test_names_that_mean_something_else_on_windows():
    for name in ("nul", "NUL.txt", "con", "COM1.py", "lpt9", "aux .txt", "com¹", "CONIN$", "a:b", "graph.py::$DATA", "C:", "x.", "x ", ".env.",
                 "a?b", "a\\b", "a/b", "a\tb", ""):
        assert not good_on_windows(name), name
    for name in ("graph.py", "console.py", "com10.txt", "null.py", "naïve ✓.md", "a b.txt", "agent.v2.yaml"):
        assert good_on_windows(name), name
    assert allowed_variable("MY_KEY") and not allowed_variable("DOCK_TOKEN") and not allowed_variable("dock_token")


@pytest.mark.skipif(sys.platform != "win32", reason="these paths exist only on Windows")
def test_windows_paths_do_not_lead_out(tmp_path):
    folder = write_agent(tmp_path / "agents", "one", FAMILY)
    (folder / ".env").write_text("no")
    (folder / "long secret name.key").write_text("no")
    (folder / "parts").mkdir()
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside/x.py").write_text("no")
    link(folder / "way-out", tmp_path / "outside")
    listed = subprocess.run(["cmd", "/c", "dir", "/x", "/a", str(folder)], capture_output=True, text=True).stdout
    short = [word for word in listed.split() if "~" in word]  # empty where the drive has no short names
    refused = [*short, ".ENV", ".env.", ".env ", ".env::$DATA", "GRAPH.PY", "graph.py.", "graph.py::$DATA", "Parts/new.py", "nul", "parts/NUL.txt",
               "way-out/x.py", "way-out/new.py", "C:/Windows/win.ini", "C:x.py", "//localhost/c$/x.py", "\\\\?\\C:\\x.py"]
    for path in refused:
        with pytest.raises(files.FileProblem):
            files.read(folder, path)
        with pytest.raises(files.FileProblem):
            files.write(folder, path, "x", None)
    assert [p.name for p in (tmp_path / "outside").iterdir()] == ["x.py"] and not list((folder / "parts").iterdir())

    # Saving works while others read the file, and says so when a program does not let go of it.
    before = files.read(folder, "graph.py")["version"]
    with open(folder / "graph.py"):
        with pytest.raises(files.FileProblem) as problem:
            files.write(folder, "graph.py", "x = 1\n", before)
        assert problem.value.status == 423
    files.write(folder, "graph.py", "x = 1\n", before)
    assert (folder / "graph.py").read_bytes() == b"x = 1\n" and not list(folder.glob(".dock-*"))
