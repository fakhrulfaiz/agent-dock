"""What an agent needs beside itself: what the code says, what a person starts, and the values that come from it."""

import asyncio
import json
import os
import shutil
import subprocess
import textwrap
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace

import pytest
import yaml

from dock import needs, packing
from dock.agents import load_agent
from dock.config import Settings
from helpers import wait_until, write_agent
from test_front import CODE

YT = ["GROQ_API_KEY", "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_HOST", "POSTGRES_PORT", "DATABASE_URL", "REDIS_URL"]


def test_what_the_code_needs(tmp_path):
    (tmp_path / "manage.py").write_text("")
    (tmp_path / "compose.yaml").write_text(textwrap.dedent("""
        services:
          server: {build: ., image: mine}
          db: {image: "pgvector/pgvector:${TAG:-pg16}", privileged: true, volumes: ["/:/host"]}
          cache: {image: redis:7}
          search: {image: some/search:1}
    """))
    found = needs.suggest(tmp_path, YT)
    assert found["setup"] == "python manage.py migrate --noinput" and found["others"] == ["search (some/search:1)"]
    assert found["needs"]["cache"] == {"image": "redis:7", "gives": {"REDIS_URL": "redis://{host}:{port}/0"}}
    assert found["needs"]["db"] == {"image": "pgvector/pgvector:pg16", "gives": {
        "POSTGRES_DB": "app", "POSTGRES_USER": "app", "POSTGRES_PASSWORD": "{secret}", "POSTGRES_HOST": "{host}", "POSTGRES_PORT": "{port}",
        "DATABASE_URL": "postgresql://app:{secret}@{host}:{port}/app"}}
    read = needs.read(found["needs"])
    assert read["db"].port == 5432 and read["db"].environment["POSTGRES_PASSWORD"] == "{secret}" and read["db"].title == "Postgres"
    # Without a compose file the packages say it.
    (tmp_path / "compose.yaml").unlink()
    assert needs.suggest(tmp_path, YT)["needs"] == {}
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = ["psycopg[binary]==3.2", "pgvector>=0.4"]\n')
    assert needs.suggest(tmp_path, YT)["needs"]["db"]["image"] == "pgvector/pgvector:pg17"
    assert needs.suggest(tmp_path, ["OTHER"])["needs"] == {}


@pytest.mark.parametrize("wrong", [
    {"db": {"image": "postgres", "volumes": ["/:/host"]}}, {"db": {"image": "postgres", "privileged": True}}, {"db": {"image": "--privileged"}}, {"db": {"image": "some/thing"}},
    {"db": {"image": "postgres", "page": "9001/{secret}"}}, {"db": {"image": "postgres", "page": 0}}, {"../db": {"image": "postgres"}}, {"db": {"image": "postgres", "data": "../x"}}, {"db": {"image": "postgres", "gives": {"DOCK_TOKEN": "x"}}}, {"db": {"image": "postgres", "environment": {"a b": "x"}}}, ["db"],
])
def test_what_nobody_can_ask_for(wrong):
    with pytest.raises(ValueError):
        needs.read(wrong)


FAKE = '''#!/bin/sh
echo "$@" >> "$LOG"
case "$1" in
  inspect) [ -f "$HERE/$4" ] && echo true || exit 1;;
  run) while [ "$1" != --name ]; do shift; done; [ -n "$POSTGRES_PASSWORD" ] || exit 9; echo "$POSTGRES_PASSWORD" > "$HERE/$2";;
  start) [ -f "$HERE/$2.off" ] && mv "$HERE/$2.off" "$HERE/$2";;
  stop) if [ -f "$HERE/$4" ]; then mv "$HERE/$4" "$HERE/$4.off"; fi;;
  rm) rm -f "$HERE/$3" "$HERE/$3.off";;
  exec) [ -f "$HERE/$2" ];;
esac
'''


@pytest.fixture
def desk(server, tmp_path):
    """An agent with a database, and a Docker that only writes down what it is asked."""
    if os.name == "nt":
        pytest.skip("The Docker of this test is a shell script")
    folder = write_agent(tmp_path / "agents", "desk", CODE, "env: [POSTGRES_HOST, POSTGRES_PASSWORD]\n")
    (folder / "compose.yaml").write_text("services: {db: {image: 'postgres:17-alpine'}}\n")
    (folder / "manage.py").write_text("import os; print('tables', os.environ['POSTGRES_HOST'], os.environ['POSTGRES_PASSWORD'])\n")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/docker").write_text(FAKE)
    (tmp_path / "bin/docker").chmod(0o755)
    made = server({"DOCK_EDIT": "1", "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", "LOG": str(tmp_path / "docker.log"), "HERE": str(tmp_path / "bin")})
    made.told = lambda: (tmp_path / "docker.log").read_text() if (tmp_path / "docker.log").exists() else ""
    return made


def about(desk):
    return desk.http.get("/agents/desk/needs").json()


def test_a_person_starts_it_and_the_agent_gets_the_values(desk, tmp_path):
    first = about(desk)
    assert first["needs"] == [] and first["suggested"] == [{"name": "db", "title": "Postgres", "image": "postgres:17-alpine", "gives": ["POSTGRES_HOST", "POSTGRES_PASSWORD"]}]
    assert desk.told() == ""  # looking starts nothing
    desk.http.post("/agents/desk/needs", json={}).raise_for_status()
    now = wait_until(lambda: (one := about(desk))["setup"]["state"] in ("running", "ended") and one, 30)
    assert now["setup"]["state"] == "running", now
    assert now["needs"][0]["state"] == "running" and now["command"] == "python manage.py migrate --noinput"
    assert now["setup"]["log"][-1] == "tables 127.0.0.1 ***"
    said = yaml.safe_load((tmp_path / "agents/desk/agent.yaml").read_text())
    assert said["needs"]["db"]["image"] == "postgres:17-alpine" and said["setup"].startswith("python manage.py")
    run = next(line for line in desk.told().splitlines() if line.startswith("run"))
    secret = next(one for one in (tmp_path / "bin").iterdir() if one.name.endswith("-desk-db")).read_text().strip()
    assert "--publish 127.0.0.1:" in run and len(secret) == 48 and secret not in desk.told() and secret not in desk.log() and "no-new-privileges" in run
    found = {one["name"]: one for one in desk.http.get("/agents/desk/variables").json()["variables"]}
    assert found["POSTGRES_HOST"]["value"] == "127.0.0.1" and found["POSTGRES_HOST"]["from"] == "need" and found["POSTGRES_PASSWORD"]["value"] is None
    assert secret not in json.dumps(now) and secret not in (tmp_path / "state/.keys.json").read_text()

    desk.stop()  # it stays when agent-dock ends, and is found again
    desk.start()
    assert about(desk)["needs"][0]["state"] == "running" and desk.told().count("run ") == 1

    stopped = desk.http.request("DELETE", "/agents/desk/needs", json={}).json()
    assert stopped["needs"][0]["state"] == "stopped" and "volume rm" not in desk.told()
    assert {one["name"]: one["from"] for one in desk.http.get("/agents/desk/variables").json()["variables"]}["POSTGRES_HOST"] is None
    assert desk.http.post("/agents/desk/needs/erase", json={"confirm": "no"}).status_code == 400
    desk.http.post("/agents/desk/needs/erase", json={"confirm": "Desk"}).raise_for_status()
    assert "volume rm" in desk.told()


def test_it_sleeps_while_nobody_uses_its_agent(desk):
    desk.stop()
    desk.extra["DOCK_IDLE_MINUTES"] = "0.05"
    desk.start()
    desk.http.post("/agents/desk/needs", json={}).raise_for_status()
    state = lambda: about(desk)["needs"][0]["state"]  # noqa: E731
    wait_until(lambda: state() == "running", 30)
    wait_until(lambda: state() == "asleep", 30)
    assert desk.told().count("run ") == 1 and "\nstart" not in desk.told()
    said = desk.http.get("/agents/desk/data").json()["inside"][0]
    assert said["asleep"] and not said["answers"]
    desk.http.get("/agents/desk/inside", params={"fresh": "1"})  # its process starts, so it is woken up first
    assert "\nstart" in desk.told() and desk.told().count("run ") == 1  # the same container
    wait_until(lambda: state() == "asleep", 30)
    desk.http.post("/agents/desk/needs", json={}).raise_for_status()
    wait_until(lambda: state() == "running", 10)
    wait_until(lambda: state() == "asleep", 30)
    # After a start of agent-dock it is not woken up for nothing.
    desk.stop()
    desk.start()
    assert state() == "asleep"
    assert desk.http.request("DELETE", "/agents/desk/needs", json={}).json()["needs"][0]["state"] == "stopped"


def test_the_compose_file(tmp_path):
    write_agent(tmp_path, "desk", CODE, "env: [GROQ_API_KEY]\nsetup: python tables.py\nneeds:\n  db: {image: 'postgres:17-alpine', gives: {DATABASE_URL: 'postgresql://app:{secret}@{host}:{port}/app'}}\n")
    settings = Settings(tmp_path, tmp_path / "state", "127.0.0.1", 8790, 60)
    plan = packing.plan(settings, load_agent(tmp_path, "desk"))
    assert "-e DOCK_SETUP=1 -e DATABASE_URL -e GROQ_API_KEY" in plan["start"]
    made = yaml.safe_load(plan["together"]["compose"])
    assert made["services"]["agent"]["environment"] == {"DOCK_TOKEN": "${DOCK_TOKEN:?}", "DOCK_SETUP": "1", "GROQ_API_KEY": "${GROQ_API_KEY:?}", "DATABASE_URL": "postgresql://app:${DB_SECRET:?}@db:5432/app"}
    assert made["services"]["db"]["environment"]["POSTGRES_PASSWORD"] == "${DB_SECRET:?}" and "ports" not in made["services"]["db"] and made["services"]["agent"]["depends_on"] == {"db": {"condition": "service_healthy"}}
    assert plan["together"]["keys"] == ["GROQ_API_KEY"] and "DB_SECRET=$(openssl" in plan["together"]["env"]
    if shutil.which("docker"):
        (tmp_path / "compose.yaml").write_text(plan["together"]["compose"])
        done = subprocess.run(["docker", "compose", "-f", str(tmp_path / "compose.yaml"), "config", "-q"], env=os.environ | {"DOCK_TOKEN": "a", "DB_SECRET": "b", "GROQ_API_KEY": "c"}, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr


def test_neo4j_comes_with_what_langchain_needs(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = ["neo4j", "langchain"]\n', encoding="utf-8")
    found = needs.suggest(tmp_path, ["NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD", "NEO4J_DATABASE"])["needs"]
    assert found["neo4j"]["gives"] == {"NEO4J_URI": "bolt://{host}:{port}", "NEO4J_USERNAME": "neo4j", "NEO4J_PASSWORD": "{secret}", "NEO4J_DATABASE": "neo4j"}
    assert needs.read(found)["neo4j"].environment["NEO4J_PLUGINS"] == '["apoc"]'


def test_the_page_of_any_service(tmp_path, monkeypatch):
    """Whatever port of a container answers with a page is offered. A database without one is not asked."""
    class Pages(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/" else 404)
            self.send_header("Content-Type", "text/html")
            self.end_headers()

        def log_message(self, *args): pass

    web = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
    Thread(target=web.serve_forever, daemon=True).start()
    asked = []

    async def docker(*command, **more):
        asked.append(command)
        if command[0] == "image":
            return 0, "9000/tcp 9001/tcp 53/udp "
        return 0, f"9000/tcp -> 127.0.0.1:{needs._free_port()}\n9001/tcp -> 127.0.0.1:{web.server_port}\n"

    monkeypatch.setattr(needs, "_docker", docker)
    monkeypatch.setattr(needs.book, "on", {"a": {"files": 5000, "db": 5001}})
    wanted = needs.read({"files": {"image": "some/files:1", "port": 9000}, "db": {"image": "postgres:17"}})
    services = needs.Services(tmp_path, None, None)
    agent = SimpleNamespace(id="a", requires=wanted)
    found = asyncio.run(services.pages(agent))
    web.shutdown()
    assert found == [{"name": "files", "title": "some/files:1", "port": 9001, "path": "/"}] and len(asked) == 1
    assert services.port_of("a.files.9001") == web.server_port and services.direct_of("a.files.9001") is None
    needs.book.on.clear()
    assert services.port_of("a.files.9001") is None
    assert asyncio.run(needs._ports(wanted["files"])) == [9001] and asyncio.run(needs._ports(wanted["db"])) == []
