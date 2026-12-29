"""aiohttp and httpx behind a fence. Small packages of those names take their place."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

WORKER = Path(__file__).parents[1] / "src/dock/worker"
CLIENT = "class ClientSession:\n    def __init__(self, base=None, *, trust_env=False):\n        self.base, self.trust_env = base, trust_env\n"


@pytest.mark.parametrize("fenced", ["1", ""])
def test_aiohttp_uses_the_way_out_of_a_fence(tmp_path, fenced):
    (tmp_path / "aiohttp").mkdir()
    (tmp_path / "aiohttp/__init__.py").write_text("from .client import ClientSession\n", encoding="utf-8")
    (tmp_path / "aiohttp/client.py").write_text(CLIENT, encoding="utf-8")
    code = "import _dock_way_out\n_dock_way_out.use()\nimport aiohttp\nprint(aiohttp.ClientSession('x').base, aiohttp.ClientSession().trust_env, aiohttp.ClientSession(trust_env=False).trust_env)"
    said = subprocess.run([sys.executable, "-c", code], env=os.environ | {"PYTHONPATH": f"{WORKER}{os.pathsep}{tmp_path}", "DOCK_FENCED": fenced, "HTTPS_PROXY": "http://127.0.0.1:1"}, capture_output=True, text=True, timeout=30)
    assert said.stdout.split() == ["x", *[str(bool(fenced))] * 2], said.stderr


TRANSPORTS = """
class HTTPTransport:
    def __init__(self, verify=True, proxy=None):
        self.proxy = proxy

    def handle_request(self, request):
        return self.proxy

    def close(self):
        pass


class AsyncHTTPTransport(HTTPTransport):
    async def handle_async_request(self, request):
        return self.proxy

    async def aclose(self):
        pass
"""
ASKED = """
import asyncio, types
import _dock_way_out
_dock_way_out.use()
from httpx._transports.default import AsyncHTTPTransport, HTTPTransport

def to(host):
    return types.SimpleNamespace(url=types.SimpleNamespace(host=host))

async def main():
    one, other = AsyncHTTPTransport(), AsyncHTTPTransport(proxy="own")
    print(await one.handle_async_request(to("far.example")), await one.handle_async_request(to("127.0.0.1")), await other.handle_async_request(to("far.example")))
    await one.aclose()

asyncio.run(main())
print(HTTPTransport().handle_request(to("far.example")))
"""


@pytest.mark.parametrize("fenced, out", [("1", "http://127.0.0.1:1"), ("", "None")])
def test_a_transport_of_its_own_uses_the_way_out_too(tmp_path, fenced, out):
    (tmp_path / "httpx/_transports").mkdir(parents=True)
    for name, text in (("__init__", ""), ("_transports/__init__", ""), ("_transports/default", TRANSPORTS)):
        (tmp_path / f"httpx/{name}.py").write_text(text, encoding="utf-8")
    said = subprocess.run([sys.executable, "-c", ASKED], env=os.environ | {"PYTHONPATH": f"{WORKER}{os.pathsep}{tmp_path}", "DOCK_FENCED": fenced, "HTTPS_PROXY": "http://127.0.0.1:1"}, capture_output=True, text=True, timeout=30)
    assert said.stdout.split() == [out, "None", "own", out], said.stderr
