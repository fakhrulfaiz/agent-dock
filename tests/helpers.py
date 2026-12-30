"""A real `dock serve` process, a small A2A client, and throwaway agents (plain functions, no model)."""

from __future__ import annotations

import base64
import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import textwrap
import time
import uuid
from pathlib import Path

import httpx
import psutil

TOKEN = "t" * 40
SLOW = 3 if os.name == "nt" else 1  # on Windows the first message, which loads a framework, can take over 30 seconds when other tests run beside it
EXAMPLES = Path(__file__).parents[1] / "agents"
CREW_PROJECT = EXAMPLES / "research-crew"


def write_agent(agents: Path, agent_id: str, code: str, extra: str = "") -> Path:
    # No pyproject.toml: the agent runs in the service's own environment, so no network is needed.
    directory = agents / agent_id
    directory.mkdir(parents=True)
    (directory / "agent.yaml").write_text(f"name: {agent_id.title()}\nentry: graph:builder\n{extra}", encoding="utf-8")
    (directory / "graph.py").write_text(textwrap.dedent(code), encoding="utf-8")
    return directory


def write_crew(agents: Path, agent_id: str, code: str, entry: str = "crew:build", extra: str = "") -> Path:
    """A CrewAI agent. All of them share the environment of agents/research-crew, which is big."""
    directory = agents / agent_id
    directory.mkdir(parents=True)
    (directory / "agent.yaml").write_text(f"name: {agent_id.title()}\nframework: crewai\nentry: {entry}\n{extra}", encoding="utf-8")
    (directory / "crew.py").write_text(textwrap.dedent(code), encoding="utf-8")
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copy(CREW_PROJECT / name, directory)
    link(directory / ".venv", CREW_PROJECT / ".venv")
    return directory


def write_with(agents: Path, agent_id: str, code: str, example: str, framework: str, extra: str = "") -> Path:
    """An agent that shares the environment of an example."""
    directory = agents / agent_id
    directory.mkdir(parents=True)
    (directory / "agent.yaml").write_text(f"name: {agent_id.title()}\nframework: {framework}\nentry: agent:build\n{extra}", encoding="utf-8")
    (directory / "agent.py").write_text(textwrap.dedent(code), encoding="utf-8")
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copy(EXAMPLES / example / name, directory)
    link(directory / ".venv", EXAMPLES / example / ".venv")
    return directory


def link(path: Path, target: Path) -> None:
    """A link to a folder. On Windows a junction, which needs no special rights."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(path))
    else:
        path.symlink_to(target)


class Server:
    def __init__(self, root: Path, env: dict | None = None) -> None:
        self.root, self.extra = root, env or {}
        self.process = None

    def start(self) -> "Server":
        for _ in range(5):
            if self._started():
                return self
        raise RuntimeError(self.log())

    def _started(self) -> bool:
        """False when another test took the port meanwhile. That one answers there too, so only what our own process says counts."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        env = self.environment = {
            **os.environ, "DOCK_TOKEN": TOKEN, "DOCK_PORT": str(port), "DOCK_WEB_PORT": "0",
            "DOCK_AGENTS_DIR": str(self.root / "agents"), "DOCK_STATE_DIR": str(self.root / "state"), **self.extra,
        }
        with open(self.root / "server.log", "a") as log:
            before = log.tell()
            self.process = subprocess.Popen(
                [sys.executable, "-m", "dock", "serve", "--until-input-ends"], env=env, stdin=subprocess.PIPE, stdout=log, stderr=log
            )
        said = lambda: (self.root / "server.log").read_bytes()[before:]  # noqa: E731
        self.url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if f":{port} (Press".encode() in said():
                self.http = httpx.Client(
                    base_url=self.url, timeout=30 * SLOW, headers={"Authorization": f"Bearer {TOKEN}", "A2A-Version": "1.0"}
                )
                return True
            if self.process.poll() is not None:
                if b"Uvicorn" in said() or b"address" not in said():
                    break
                return False
            time.sleep(0.05)
        raise RuntimeError(self.log())

    def log(self) -> str:
        return (self.root / "server.log").read_text(encoding="utf-8")

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.http.close()
            if sys.platform == "win32":  # there, terminate() ends it as suddenly as kill()
                self.process.stdin.close()
            else:
                self.process.terminate()
            try:
                self.process.wait(15)
            except subprocess.TimeoutExpired:
                self.process.kill()

    def agent_processes(self) -> list[int]:
        found = []
        for process in psutil.Process(self.process.pid).children(recursive=True):
            with contextlib.suppress(psutil.Error):
                if any("_dock_worker" in part for part in process.cmdline()):
                    found.append(process.pid)
        return sorted(found)

    def body(self, method: str, params: dict) -> dict:
        return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}

    def params(self, context: str, text: str, message_id=None, task_id=None, files: dict | None = None, **metadata) -> dict:
        message = {
            "messageId": message_id or str(uuid.uuid4()), "contextId": context,
            "role": "ROLE_USER", "parts": [{"text": text}],
        }
        for name, data in (files or {}).items():
            message["parts"].append({"raw": base64.b64encode(data).decode(), "filename": name})
        if task_id:
            message["taskId"] = task_id
        if metadata:
            message["metadata"] = metadata
        return {"message": message}

    def rpc(self, agent: str, method: str, params: dict) -> dict:
        return self.http.post(f"/agents/{agent}/a2a", json=self.body(method, params)).json()

    def send(self, agent: str, context: str, text: str, **more) -> dict:
        """SendMessage; returns the finished task."""
        response = self.rpc(agent, "SendMessage", self.params(context, text, **more))
        assert "result" in response, response
        return response["result"]["task"]

    def stream(self, agent: str, context: str, text: str, **more):
        """SendStreamingMessage; yields each event's result."""
        body = self.body("SendStreamingMessage", self.params(context, text, **more))
        with self.http.stream("POST", f"/agents/{agent}/a2a", json=body) as response:
            for line in response.iter_lines():
                if line.startswith("data:"):
                    data = json.loads(line[5:])
                    assert "result" in data, data
                    yield data["result"]

    def context(self, agent: str, context: str) -> dict:
        return self.http.get(f"/agents/{agent}/contexts/{context}").json()


def state_of(task: dict) -> str:
    return task["status"]["state"].removeprefix("TASK_STATE_")


def reply_of(task: dict) -> str:
    return "".join(p.get("text", "") for a in task.get("artifacts", []) for p in a["parts"])


def said(task: dict) -> str:
    return task["status"]["message"]["parts"][0]["text"]


def running(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def visitor(**more) -> httpx.Client:
    """Somebody in a browser. The first answer loads a framework, for which the five seconds of httpx can be too short."""
    return httpx.Client(timeout=30 * SLOW, follow_redirects=True, **more)


def fetch(method: str, url: str, **more) -> httpx.Response:
    return httpx.request(method, url, timeout=30 * SLOW, **more)


def wait_until(condition, seconds: float = 15):
    deadline = time.monotonic() + seconds * SLOW
    while time.monotonic() < deadline:
        if value := condition():
            return value
        time.sleep(0.05)
    raise AssertionError("timed out")
