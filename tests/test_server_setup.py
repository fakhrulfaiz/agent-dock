"""What agent-dock needs to run on a server: packages outside the agents folder, and one service for one state folder."""

import subprocess
import sys

from helpers import reply_of
from samples import write_sample

PROJECT = '[project]\nname = "sample"\nversion = "0.1.0"\nrequires-python = ">=3.12,<3.13"\ndependencies = []\n\n[tool.uv]\npackage = false\n'


def test_packages_can_be_kept_outside_the_agents_folder(server, tmp_path):
    directory = write_sample("python", tmp_path / "agents")
    (directory / "pyproject.toml").write_text(PROJECT, encoding="utf-8")
    (directory / "agent.py").write_text("import sys\n\ndef run(message, context):\n    return sys.prefix\n", encoding="utf-8")
    packages = tmp_path / "packages"
    dock = server({"DOCK_PACKAGES_DIR": str(packages), "DOCK_EDIT": "1"})
    prefix = reply_of(dock.send("sample", "c", "hi"))
    [own] = packages.iterdir()
    assert prefix == str(own) and own.name.startswith("sample-") and not (directory / ".venv").exists()
    assert dock.http.request("DELETE", "/agents/sample", json={"confirm": "sample"}).status_code == 200
    assert not list(packages.iterdir())


def test_a_second_service_with_the_same_state_does_not_start(server, tmp_path):
    first = server()
    env = {**first.environment, "DOCK_PORT": "0"}
    second = subprocess.run([sys.executable, "-m", "dock", "serve"], env=env, capture_output=True, text=True, timeout=40)
    assert second.returncode == 1 and "Another agent-dock already uses" in second.stderr and "Traceback" not in second.stderr
    first.process.kill()  # it cannot tidy up
    first.process.wait(15)
    assert server().http.get("/healthz").status_code == 200


def test_a_timer_can_send_a_message(server, tmp_path):
    write_sample("python", tmp_path / "agents")
    dock = server()

    def send(*words, **env):
        return subprocess.run([sys.executable, "-m", "dock", "send", *words], env={**dock.environment, **env}, capture_output=True, text=True, timeout=40)

    done = send("sample", "report", "--conversation", "daily")
    assert (done.returncode, done.stdout, done.stderr) == (0, "got report\n", "")
    assert [r["context"] for r in dock.http.get("/agents/sample/runs").json()["runs"]] == ["daily"]
    failed = send("sample", "boom")
    assert (failed.returncode, failed.stdout, failed.stderr) == (1, "", "it broke\n")
    assert send("nobody", "hi").stderr == "No agent 'nobody' there\n"
    assert send("sample", "hi", DOCK_TOKEN="w" * 40).stderr == "The token in DOCK_TOKEN is not the one of that agent-dock\n"
    away = send("sample", "hi", DOCK_URL="http://127.0.0.1:1")
    assert away.returncode == 1 and away.stderr == "agent-dock does not answer at http://127.0.0.1:1\n"
