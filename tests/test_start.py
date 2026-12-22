"""start.py: the way people start agent-dock on their own computer."""

import os
import socket
import subprocess
import sys
from pathlib import Path

import httpx

from helpers import wait_until

START = Path(__file__).parents[1] / "start.py"


def free_port() -> int:
    with socket.socket() as one:
        one.bind(("127.0.0.1", 0))
        return one.getsockname()[1]


def answers(port: int) -> bool:
    try:
        return httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


def test_it_starts_with_the_same_token_and_leaves_nothing_behind(tmp_path):
    port, home = free_port(), tmp_path / "home"
    env = {k: v for k, v in os.environ.items() if not k.startswith("DOCK_")} | {
        "DOCK_AGENTS_DIR": str(tmp_path / "agents"), "DOCK_STATE_DIR": str(tmp_path / "state"),
        "XDG_CONFIG_HOME": str(home), "APPDATA": str(home), "PYTHONUNBUFFERED": "1"}
    file = home / "agent-dock" / "token"
    file.parent.mkdir(parents=True)
    (file.parent / "env").write_text(f"# mine\nexport DOCK_PORT='{port}'\n")
    kept = set()
    for more, status in ((), 400), (("--no-edit",), 403):
        with (tmp_path / "said").open("w") as said:
            started = subprocess.Popen([sys.executable, str(START), *more], env=env, stdout=said, stderr=said)
        try:
            wait_until(lambda: answers(port), 40)
            kept.add(token := file.read_text().strip())
            assert token in (tmp_path / "said").read_text()
            new = httpx.post(f"http://127.0.0.1:{port}/agents", json={}, headers={"Authorization": f"Bearer {token}"})
            assert new.status_code == status, new.text
            again = subprocess.run([sys.executable, str(START)], env=env, capture_output=True, text=True, timeout=30)
            assert again.returncode == 1 and f"Port {port} is in use" in again.stderr
        finally:
            started.terminate()
            started.wait(30)
        wait_until(lambda: not answers(port), 30)
    assert len(kept) == 1 and len(token) == 64
    if sys.platform != "win32":
        assert file.stat().st_mode & 0o777 == 0o600
