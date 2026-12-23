"""compose.yaml as in docs/docker.md: start, update, backup and restore, a sudden stop. Only with an image:

    docker build -t agent-dock . && DOCK_TEST_IMAGE=agent-dock uv run pytest -n 0 tests/test_docker.py
"""

import json
import os
import subprocess
import uuid
from pathlib import Path

import httpx
import pytest

from dock.ledger import CUT_OFF
from helpers import TOKEN, Server, reply_of, wait_until
from test_server_setup import PROJECT

pytestmark = pytest.mark.skipif("DOCK_TEST_IMAGE" not in os.environ, reason="needs Docker and DOCK_TEST_IMAGE")
ROOT = Path(__file__).parents[1]
CODE = """
import os, sys, time

def run(message, context):
    context.step("Work")
    if message == "hang":
        time.sleep(600)
    return f"{message} {os.getuid()} {sys.prefix} {len(context.history)}"
"""


class Compose(Server):
    def __init__(self, root: Path, name: str) -> None:
        super().__init__(root)
        self.name, self.port = name, 18790 + int(name[-2:], 16)
        lines = [line for line in (ROOT / "compose.yaml").read_text().splitlines() if not line.strip().startswith("build:")]
        (root / "compose.yaml").write_text("\n".join(lines).replace("image: agent-dock", f"image: {os.environ['DOCK_TEST_IMAGE']}"))
        self.settings(DOCK_TOKEN=TOKEN)

    def settings(self, **values) -> None:
        (self.root / ".env").write_text("".join(f"{k}={v}\n" for k, v in {"DOCK_PORT": self.port, "MY_KEY": "from-env", **values}.items()))

    def compose(self, *words, ok: bool = True, **more) -> subprocess.CompletedProcess:
        done = subprocess.run(["docker", "compose", "-p", self.name, *words], cwd=self.root, capture_output=True, timeout=120, **more)
        assert not ok or done.returncode == 0, done.stderr.decode()
        return done

    def up(self) -> "Compose":
        self.compose("up", "-d", "--force-recreate")  # as after an update: a new container
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", timeout=60, headers={"Authorization": f"Bearer {TOKEN}", "A2A-Version": "1.0"})
        wait_until(self.answers, 40)
        return self

    def answers(self) -> bool:
        try:
            return self.http.get("/healthz").status_code == 200
        except httpx.TransportError:
            return False


@pytest.fixture
def make(tmp_path):
    made = []

    def one(folder: str) -> Compose:
        root = tmp_path / folder
        (root / "agents/sample").mkdir(parents=True)
        (root / "agents/sample/agent.yaml").write_text("framework: python\nentry: agent:run\nenv: [MY_KEY]\n")
        (root / "agents/sample/agent.py").write_text(CODE)
        (root / "agents/sample/pyproject.toml").write_text(PROJECT)
        for path in (root / "agents", root / "agents/sample"):
            path.chmod(0o777)  # the container is user 1000, whoever runs this test
        made.append(Compose(root, f"dock-try-{uuid.uuid4().hex[:8]}"))
        return made[-1]

    yield one
    for one in made:
        one.settings(DOCK_TOKEN=TOKEN)
        one.compose("down", "--volumes", "--timeout", "2", ok=False)


def test_it_refuses_to_start_without_a_token(make):
    dock = make("a")
    dock.settings()
    refused = dock.compose("up", "-d", ok=False)
    assert refused.returncode and b"Put DOCK_TOKEN in the file .env" in refused.stderr
    done = subprocess.run(["docker", "run", "--rm", os.environ["DOCK_TEST_IMAGE"]], capture_output=True, text=True, timeout=60)
    assert done.returncode == 1 and "DOCK_TOKEN must be set" in done.stderr


def test_an_update_a_backup_and_a_sudden_stop(make, tmp_path):
    dock = make("a")
    dock.settings(DOCK_TOKEN=TOKEN, DOCK_EDIT="1")
    dock.up()
    first = reply_of(dock.send("sample", "c", "one", message_id="m1")).split()
    assert first[:2] == ["one", "1000"] and first[2].startswith("/data/packages/sample-") and not (dock.root / "agents/sample/.venv").exists()
    assert dock.http.put("/keys/OTHER_KEY", json={"value": "saved-on-the-page"}).status_code == 200
    assert "Agent dock" in dock.http.get("/").text
    ports = json.loads(dock.compose("ps", "--format", "json").stdout.splitlines()[0])["Publishers"]
    assert {p["URL"] for p in ports if p["PublishedPort"]} == {"127.0.0.1"}

    # A sudden stop, and then an update: a new container.
    events = dock.stream("sample", "c2", "hang")
    next(events)
    wait_until(lambda: any(r["steps"] for r in dock.http.get("/runs").json()["runs"]))
    dock.compose("kill")
    dock.up()
    assert reply_of(dock.send("sample", "c", "one", message_id="m1")).split() == first  # known, so not run again
    kept = lambda dock: {k["name"]: k["from"] for k in dock.http.get("/keys").json()["keys"]}
    assert kept(dock) == {"MY_KEY": "start", "OTHER_KEY": "page"}
    [cut] = [r for r in dock.http.get("/recent").json()["runs"] if r["message"] == "hang"]
    assert (cut["status"], cut["output"]) == ("failed", CUT_OFF)

    # A backup, put back on another computer.
    dock.compose("stop")
    saved = dock.compose("run", "--rm", "-T", "--no-deps", "--entrypoint", "tar", "dock", "-C", "/data", "-cz", "--exclude=./uv", "--exclude=./packages", ".").stdout
    other = make("b")
    other.compose("run", "--rm", "-T", "--no-deps", "--entrypoint", "tar", "dock", "-C", "/data", "-xz", input=saved)
    other.up()
    assert other.context("sample", "c") == {"known": True, "waiting": False} and "OTHER_KEY" in kept(other)
    assert reply_of(other.send("sample", "c", "two")).split()[-1] == "2"  # it knows the conversation


def test_agents_packed_into_an_image_run_without_a_network(tmp_path):
    folder, tag = tmp_path / "agents/sample", f"dock-try-{uuid.uuid4().hex[:8]}"
    folder.mkdir(parents=True)
    (folder / "agent.yaml").write_text("framework: python\nentry: agent:run\n")
    (folder / "agent.py").write_text(CODE)
    (folder / "pyproject.toml").write_text(PROJECT)
    (folder / ".env").write_text("SECRET=1")
    env = os.environ | {"DOCK_AGENTS_DIR": str(tmp_path / "agents"), "DOCK_TOKEN": TOKEN}
    try:
        built = subprocess.run(["uv", "run", "dock", "build", "sample", "--tag", tag, "--base", os.environ["DOCK_TEST_IMAGE"]], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
        assert built.returncode == 0 and "sample/.env" in built.stdout, built.stdout + built.stderr
        subprocess.run(["docker", "run", "-d", "--name", tag, "--network", "none", "--read-only", "--tmpfs", "/tmp", "-e", "DOCK_TOKEN", "-e", "PORT=8080", tag], env=env, check=True, capture_output=True)
        said = lambda *words: subprocess.run(["docker", "exec", tag, *words], capture_output=True, text=True, timeout=60)
        wait_until(lambda: said("dock", "send", "sample", "hello").stdout.startswith("hello 1000 /opt/dock/packages/sample-"), 40)
        assert said("ls", "-A", "/agents/sample").stdout.split().count(".env") == 0
    finally:
        subprocess.run(["docker", "rm", "-fv", tag], capture_output=True)
        subprocess.run(["docker", "rmi", "-f", tag], capture_output=True)
