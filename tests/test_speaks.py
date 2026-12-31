"""ACP server tests: host-provided MCP servers and image attachments."""

import asyncio
import contextlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from dock import kinds, speaks
from dock.agents import load_agent
from dock.keys import keys
from fake_provider import KEY, Provider
from helpers import wait_until
from mcp_server import PNG

FORM = {
    "name": "Reviewer",
    "description": "",
    "provider": "compatible",
    "model": "small",
    "key": "MODEL_KEY",
    "prompt": "You help.",
    "tools": ["calculator"],
}


@pytest.fixture
def acp_env(tmp_path, monkeypatch):
    """A harness, a project folder, and a stand-in OpenAI-compatible provider."""
    provider = Provider()
    for name, text in kinds.files_for("harness", "helper", FORM | {"address": provider.url}).items():
        (tmp_path / "agents/helper" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "agents/helper" / name).write_text(text, encoding="utf-8")
    monkeypatch.setenv("DOCK_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("MODEL_KEY", KEY)
    keys.__init__()
    (tmp_path / "project").mkdir()
    (tmp_path / "project/list.txt").write_text("coffee\n", encoding="utf-8")
    provider.agent = lambda: load_agent(tmp_path / "agents", "helper")
    provider.told = lambda: str(provider.asked[-1]["body"]["messages"][-1]["content"])
    yield provider
    provider.close()


def _unused_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_parse_host_mcp_accepts_stdio_and_http_and_rejects_bad(caplog):
    with caplog.at_level("WARNING", logger="dock"):
        servers = speaks.parse_host_mcp([
            {"name": "docs", "command": "npx", "args": ["-y", "docs-mcp"], "env": [{"name": "API_KEY", "value": "k"}]},
            {"name": "remote", "url": "https://example.com/mcp", "headers": [{"name": "Authorization", "value": "Bearer t"}]},
            {"name": "sse_srv", "type": "sse", "url": "http://127.0.0.1:9000/sse"},
            {"name": "broken"},  # neither command nor url
            {"name": "both", "command": "npx", "url": "https://example.com/mcp"},
            {"name": "bad_url", "url": "ftp://example.com/mcp"},
            {"name": "", "command": "npx"},
            "not-a-dict",
        ])
    assert [s["name"] for s in servers] == ["docs", "remote", "sse_srv"]
    assert servers[0]["command"] == ["npx", "-y", "docs-mcp"]
    assert servers[0]["env"] == {"API_KEY": "k"}
    assert servers[1]["url"] == "https://example.com/mcp"
    assert servers[1]["headers"] == {"Authorization": "Bearer t"}
    assert servers[2]["type"] == "sse"
    assert "ignoring" in caplog.text.lower() or "malformed" in caplog.text.lower()


def test_extract_acp_attachments_decodes_image_blocks(caplog):
    with caplog.at_level("WARNING", logger="dock"):
        text, files = speaks.extract_acp_attachments([
            {"type": "text", "text": "What is this?"},
            {"type": "image", "mimeType": "image/png", "data": "iVBORw0KGgo="},
            {"type": "image", "mimeType": "image/png", "data": "not-valid-base64!!!"},
            {"type": "image", "mimeType": "text/plain", "data": "aGVsbG8="},
        ])
    assert text == "What is this?"
    assert len(files) == 1
    assert files[0]["mime"] == "image/png" and files[0]["data"] == "iVBORw0KGgo="


def test_acp_session_new_forwards_host_mcp_without_mutating_agent_yaml(acp_env, tmp_path):
    project = tmp_path / "project"
    agent_yaml = tmp_path / "agents/helper/agent.yaml"
    before_yaml = agent_yaml.read_text(encoding="utf-8")
    dead_port = _unused_port()
    shop = Path(__file__).with_name("mcp_server.py")
    said: asyncio.Queue = asyncio.Queue()

    async def play() -> None:
        about = {"id": "helper", "command": "helper", "name": "Helper", "version": "1"}
        server = speaks.Server(about, tmp_path / "agents", tmp_path / "state", lambda line: said.put_nowait(json.loads(line)))
        count = iter(range(1, 50))

        async def ask(method: str, **params) -> dict:
            number = next(count)
            server.take(json.dumps({"id": number, "method": method, "params": params}))
            while True:
                msg = await asyncio.wait_for(said.get(), 90)
                if msg.get("method") == "session/request_permission":
                    server.take(json.dumps({"id": msg["id"], "result": {"outcome": {"outcome": "selected", "optionId": "yes"}}}))
                elif msg.get("id") == number:
                    return msg["error"] if "error" in msg else msg["result"]

        try:
            init = await ask("initialize", protocolVersion=1)
            assert init["agentCapabilities"]["promptCapabilities"]["image"] is True
            opened = await ask(
                "session/new",
                cwd=str(project),
                mcpServers=[
                    {"name": "broken"},
                    {"name": "dead", "url": f"http://127.0.0.1:{dead_port}/mcp"},
                    {"name": "hostshop", "command": sys.executable, "args": [str(shop), "stdio"], "env": [{"name": "SHOP_KEY", "value": "secret-123"}]},
                ],
            )
            session_id = opened["sessionId"]
            assert agent_yaml.read_text(encoding="utf-8") == before_yaml

            res = await ask(
                "session/prompt",
                sessionId=session_id,
                prompt=[{"type": "text", "text": 'use hostshop_look {"word": "jasmine"}'}],
            )
            assert res == {"stopReason": "end_turn"}
            assert "found jasmine" in acp_env.told()

            res_env = await ask(
                "session/prompt",
                sessionId=session_id,
                prompt=[{"type": "text", "text": 'use hostshop_order {"what": "tea", "count": 2}'}],
            )
            assert res_env == {"stopReason": "end_turn"}
            assert "ordered 2 tea with a key" in acp_env.told()
            assert agent_yaml.read_text(encoding="utf-8") == before_yaml
        finally:
            await server.close()

    asyncio.run(play())


def test_acp_session_prompt_forwards_image_attachments(acp_env, tmp_path):
    project = tmp_path / "project"
    said: asyncio.Queue = asyncio.Queue()

    async def play() -> None:
        about = {"id": "helper", "command": "helper", "name": "Helper", "version": "1"}
        server = speaks.Server(about, tmp_path / "agents", tmp_path / "state", lambda line: said.put_nowait(json.loads(line)))
        count = iter(range(1, 50))

        async def ask(method: str, **params) -> dict:
            number = next(count)
            server.take(json.dumps({"id": number, "method": method, "params": params}))
            while True:
                msg = await asyncio.wait_for(said.get(), 90)
                if msg.get("id") == number:
                    return msg["error"] if "error" in msg else msg["result"]

        try:
            await ask("initialize", protocolVersion=1)
            session_id = (await ask("session/new", cwd=str(project), mcpServers=[]))["sessionId"]

            res = await ask(
                "session/prompt",
                sessionId=session_id,
                prompt=[
                    {"type": "text", "text": "Describe this picture"},
                    {"type": "image", "mimeType": "image/png", "data": PNG},
                ],
            )
            assert res == {"stopReason": "end_turn"}
            sent_messages = json.dumps(acp_env.asked[-1]["body"]["messages"])
            assert f"data:image/png;base64,{PNG}" in sent_messages
            assert "Describe this picture" in sent_messages

            # Image-only prompt (no text block) also works
            res_img = await ask(
                "session/prompt",
                sessionId=session_id,
                prompt=[{"type": "image", "mimeType": "image/png", "data": PNG}],
            )
            assert res_img == {"stopReason": "end_turn"}
            assert f"data:image/png;base64,{PNG}" in json.dumps(acp_env.asked[-1]["body"]["messages"])
        finally:
            await server.close()

    asyncio.run(play())


def test_acp_session_new_forwards_http_host_mcp_with_headers(acp_env, tmp_path):
    project = tmp_path / "project"
    shop = Path(__file__).with_name("mcp_server.py")
    port = _unused_port()
    proc = subprocess.Popen(
        [sys.executable, str(shop), "http", str(port)],
        env=os.environ | {"USED": str(tmp_path / "used")},
    )
    try:
        def up() -> bool:
            with contextlib.suppress(httpx.TransportError):
                return httpx.get(f"http://127.0.0.1:{port}/mcp").status_code == 401
            return False

        wait_until(up)
        said: asyncio.Queue = asyncio.Queue()

        async def play() -> None:
            about = {"id": "helper", "command": "helper", "name": "Helper", "version": "1"}
            server = speaks.Server(about, tmp_path / "agents", tmp_path / "state", lambda line: said.put_nowait(json.loads(line)))
            count = iter(range(1, 20))

            async def ask(method: str, **params) -> dict:
                number = next(count)
                server.take(json.dumps({"id": number, "method": method, "params": params}))
                while True:
                    msg = await asyncio.wait_for(said.get(), 90)
                    if msg.get("id") == number:
                        return msg["error"] if "error" in msg else msg["result"]

            try:
                opened = await ask(
                    "session/new",
                    cwd=str(project),
                    mcpServers=[{
                        "name": "httpmcp",
                        "url": f"http://127.0.0.1:{port}/mcp",
                        "headers": [{"name": "Authorization", "value": "Bearer right-token"}],
                    }],
                )
                res = await ask(
                    "session/prompt",
                    sessionId=opened["sessionId"],
                    prompt=[{"type": "text", "text": 'use httpmcp_look {"word": "orchid"}'}],
                )
                assert res == {"stopReason": "end_turn"}
                assert "found orchid" in acp_env.told()
            finally:
                await server.close()

        asyncio.run(play())
    finally:
        proc.kill()
        proc.wait()
