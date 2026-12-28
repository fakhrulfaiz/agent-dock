"""The web server of an agent: a person starts it, it gets the listed variables and a port of this computer, and it ends."""

import socket
import sys

import pytest

from dock import fence, web
from helpers import running, wait_until, write_agent
from test_variables import CODE

SITE = '''
import http.server, os, sys

class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(f"{os.environ.get('SITE_NAME')} {os.environ.get('DOCK_TOKEN')}".encode())

server = http.server.ThreadingHTTPServer((os.environ.get("BIND", "127.0.0.1"), int(os.environ["PORT"])), Page)
print("serving", os.getpid(), flush=True)
server.serve_forever()
'''
PLACES = ["", pytest.param("runs_in: fence\n", id="fenced", marks=pytest.mark.skipif(fence.unavailable() is not None, reason="no fence here"))]


def site(tmp_path, extra=""):
    folder = write_agent(tmp_path / "agents", "shop", CODE.replace("POSTGRES", "DB"), f"env: [SITE_NAME]\nserve:\n  command: ['{sys.executable.replace(chr(92), '/')}', site.py]\n{extra}")
    (folder / "site.py").write_text(SITE, encoding="utf-8")
    return folder


def state(dock):
    return dock.http.get("/agents/shop/server").json()


@pytest.mark.parametrize("extra", PLACES)
def test_a_person_starts_it_and_it_ends(server, tmp_path, extra):
    site(tmp_path, extra)
    dock = server({"DOCK_EDIT": "1"})
    assert state(dock)["state"] == "stopped"
    assert "SITE_NAME" in dock.http.post("/agents/shop/server", json={}).json()["error"]  # it has no value yet
    dock.http.put("/agents/shop/variables/SITE_NAME", json={"value": "my shop"})
    assert dock.http.post("/agents/shop/server", json={}).status_code == 200
    found = wait_until(lambda: (now := state(dock))["state"] == "running" and now, 30)
    import httpx

    assert httpx.get(f"http://127.0.0.1:{found['port']}/", timeout=10).text == "my shop None"  # the variables it lists, and no token
    assert dock.http.post("/agents/shop/server", json={}).status_code == 409
    pid = None if extra else int(wait_until(lambda: [line for line in state(dock)["log"] if line.startswith("serving")])[0].split()[1])
    assert dock.http.request("DELETE", "/agents/shop/server", json={}).json()["state"] == "stopped"
    with socket.socket() as probe:
        assert probe.connect_ex(("127.0.0.1", found["port"])) != 0
    if pid:
        dock.http.post("/agents/shop/server", json={})
        line = wait_until(lambda: [x for x in state(dock)["log"] if x.startswith("serving")], 30)[0]
        dock.process.kill()  # also when agent-dock is killed
        wait_until(lambda: not running(int(line.split()[1])))


def test_one_that_listens_for_others_is_stopped(server, tmp_path):
    if sys.platform == "darwin":
        pytest.skip("cannot be seen there")
    site(tmp_path)
    dock = server({"DOCK_EDIT": "1", "SITE_NAME": "x"})
    text = (tmp_path / "agents/shop/agent.yaml").read_text(encoding="utf-8")
    (tmp_path / "agents/shop/agent.yaml").write_text(text.replace("env: [SITE_NAME]", "env: [SITE_NAME, BIND]"), encoding="utf-8")
    dock.http.put("/agents/shop/variables/BIND", json={"value": "0.0.0.0"})
    dock.http.post("/agents/shop/server", json={})
    assert "other computers" in wait_until(lambda: (now := state(dock))["state"] == "ended" and now, 30)["problem"]


def test_a_command_is_suggested(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app/main.py").write_text("from fastapi import FastAPI\napi = FastAPI()\n", encoding="utf-8")
    assert web.suggest(tmp_path) == "uvicorn app.main:api --host 127.0.0.1 --port {port}"
    (tmp_path / "manage.py").touch()
    assert web.suggest(tmp_path).startswith("python manage.py runserver 127.0.0.1:{port}")
