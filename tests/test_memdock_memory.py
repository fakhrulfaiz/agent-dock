"""Tests for optional memdock memory provider in Agent Dock (agent.yaml, auto-MCP, Data -> Memory)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from dock import agents, data


def _load_agent(tmp_path: Path, name: str, memory_yaml: str, extra_yaml: str = "") -> agents.Agent:
    folder = tmp_path / name
    folder.mkdir()
    (folder / "agent.py").write_text("def run(text: str) -> str:\n    return text\n", encoding="utf-8")
    (folder / "agent.yaml").write_text(
        f"name: {name}\nframework: python\nentry: agent.py:run\n{memory_yaml}\n{extra_yaml}",
        encoding="utf-8",
    )
    loaded = agents.load_agent(tmp_path, name)
    assert loaded is not None
    return loaded


def test_agent_yaml_memory_modes_and_auto_mcp(tmp_path: Path) -> None:
    a_off = _load_agent(tmp_path, "none-mem", "memory: false")
    assert not a_off.problem
    assert a_off.memory is False
    assert a_off.memory_backend == ""
    assert a_off.memory_setting is False
    assert all(s.name != "memdock" for s in a_off.servers)

    a_sql = _load_agent(tmp_path, "sql", "memory: true")
    assert not a_sql.problem
    assert a_sql.memory is True
    assert a_sql.memory_backend == "sqlite"
    assert a_sql.memory_setting is True
    assert all(s.name != "memdock" for s in a_sql.servers)

    a_md = _load_agent(tmp_path, "md", "memory: memdock")
    assert not a_md.problem
    assert a_md.memory is True
    assert a_md.memory_backend == "memdock"
    assert a_md.memory_url == agents.DEFAULT_MEMDOCK_URL
    assert a_md.memory_namespace == "md"
    assert a_md.memory_setting == "memdock"
    srv = next((s for s in a_md.servers if s.name == "memdock"), None)
    assert srv is not None
    assert srv.url == "http://127.0.0.1:8765/mcp"
    assert srv.all_tools is True

    a_cfg = _load_agent(
        tmp_path,
        "cfg",
        "memory:\n  backend: memdock\n  url: http://127.0.0.1:9999/\n  namespace: shared\n  token: MEMDOCK_API_KEY\n",
    )
    assert not a_cfg.problem
    assert a_cfg.memory_url == "http://127.0.0.1:9999"
    assert a_cfg.memory_namespace == "shared"
    assert a_cfg.memory_token == "MEMDOCK_API_KEY"
    assert a_cfg.memory_setting == {
        "backend": "memdock",
        "url": "http://127.0.0.1:9999",
        "namespace": "shared",
        "token": "MEMDOCK_API_KEY",
    }
    srv_cfg = next(s for s in a_cfg.servers if s.name == "memdock")
    assert srv_cfg.url == "http://127.0.0.1:9999/mcp"
    assert srv_cfg.token == "MEMDOCK_API_KEY"

    # Manual mcp.memdock entry overrides auto-attached server.
    a_override = _load_agent(
        tmp_path,
        "ovr",
        "memory: memdock",
        "mcp:\n  memdock:\n    url: http://127.0.0.1:7777/mcp\n    tools: [recall]\n",
    )
    assert not a_override.problem
    md_srvs = [s for s in a_override.servers if s.name == "memdock"]
    assert len(md_srvs) == 1
    assert md_srvs[0].url == "http://127.0.0.1:7777/mcp"

    # Invalid backend surfaces a clean problem string.
    a_bad = _load_agent(tmp_path, "bad", "memory:\n  backend: unknown\n")
    assert a_bad.problem and "sqlite or memdock" in a_bad.problem


class _FakeMemdockHandler(BaseHTTPRequestHandler):
    store: dict[str, dict] = {}
    seq: int = 0

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(n).decode("utf-8")) if n > 0 else {}

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        ns = (parse_qs(parsed.query).get("namespace") or ["default"])[0]
        mems = [m for m in self.store.values() if m["scope"]["namespace"] == ns]
        self._send(200, {"memories": mems})

    def do_POST(self) -> None:  # noqa: N802
        body = self._body()
        type(self).seq += 1
        mid = f"mem_{type(self).seq}"
        m = {
            "id": mid,
            "content": body["content"],
            "scope": body.get("scope") or {"namespace": "default"},
            "created_at": "2027-01-01T00:00:00Z",
        }
        self.store[mid] = m
        self._send(201, {"memory": m})

    def do_PATCH(self) -> None:  # noqa: N802
        mid = self.path.rsplit("/", 1)[-1]
        body = self._body()
        self.store[mid]["content"] = body["content"]
        self._send(200, {"memory": self.store[mid]})

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/v1/memories":
            ns = (parse_qs(parsed.query).get("namespace") or ["default"])[0]
            for k in [k for k, v in self.store.items() if v["scope"]["namespace"] == ns]:
                del self.store[k]
            self._send(200, {"deleted_count": 1})
            return
        mid = parsed.path.rsplit("/", 1)[-1]
        self.store.pop(mid, None)
        self._send(200, {"forgotten": mid})


def test_data_memory_crud_with_memdock(tmp_path: Path) -> None:
    _FakeMemdockHandler.store = {}
    _FakeMemdockHandler.seq = 0
    srv = HTTPServer(("127.0.0.1", 0), _FakeMemdockHandler)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        agent = _load_agent(
            tmp_path,
            "my-agent",
            f"memory:\n  backend: memdock\n  url: http://127.0.0.1:{port}\n",
        )
        assert not agent.problem
        state = tmp_path / "state"
        state.mkdir()

        # Add
        data.put_memory(state, agent, "my-agent", "", "Prefers dark mode", source="memdock")
        listed = data.memory(state, agent)
        assert len(listed) == 1
        assert listed[0]["source"] == "memdock"
        assert listed[0]["value"] == "Prefers dark mode"
        mid = listed[0]["key"]
        assert mid.startswith("mem_")

        # Update
        data.put_memory(state, agent, "my-agent", mid, "Prefers solarized dark", source="memdock")
        listed = data.memory(state, agent)
        assert listed[0]["value"] == "Prefers solarized dark"

        # Delete single
        data.forget(state, agent, "my-agent", mid, source="memdock")
        assert data.memory(state, agent) == []

        # Clear all
        data.put_memory(state, agent, "my-agent", "", "One", source="memdock")
        data.put_memory(state, agent, "my-agent", "", "Two", source="memdock")
        assert len(data.memory(state, agent)) == 2
        data.forget(state, agent)
        assert data.memory(state, agent) == []
    finally:
        srv.shutdown()
        srv.server_close()
