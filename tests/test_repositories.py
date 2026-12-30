"""An agent from a Git address. The server is the one that comes with git, on this computer."""

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import yaml

from dock import frontend, repositories
from dock.files import FileProblem
from dock.repositories import Address, read
from helpers import reply_of, said, write_agent
from test_connect import Client
from test_helper import TALK

GIT = {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.com", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.com"}


def git(folder, *words) -> str:
    return subprocess.run(["git", "-c", "init.defaultBranch=main", *words], cwd=folder, env=os.environ | GIT, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def hosted(tmp_path):
    """A repository with two agents, on a server that speaks HTTP."""
    code = tmp_path / "hosted/shop"
    (code / "agents/talk").mkdir(parents=True)
    (code / "agents/pay").mkdir()
    (code / "README.md").write_text("Two agents", encoding="utf-8")
    (code / "agents/talk/graph.py").write_text('import pathlib\npathlib.Path(__file__).with_name("ran").touch()\n' + TALK, encoding="utf-8")
    (code / "agents/talk/requirements.txt").write_text("httpx==0.28.1\n", encoding="utf-8")
    (code / "agents/talk/.env").write_text("SHOP_KEY=1", encoding="utf-8")
    (code / "agents/pay/agent.yaml").write_text("framework: python\nentry: agent:run\nenv: [SHOP_KEY]\nmcp: {files: {command: [run-this, now]}}\n", encoding="utf-8")
    (code / "agents/pay/agent.py").write_text("def run(message, context):\n    return message\n", encoding="utf-8")
    for words in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "one"], ["branch", "old"]):
        git(code, *words)
    (code / "agents/talk/new.py").write_text("NEW = 1\n", encoding="utf-8")
    git(code, "add", "-A")
    git(code, "commit", "-qm", "two")

    class Handler(BaseHTTPRequestHandler):
        def answer(self):
            path, _, query = self.path.partition("?")
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            told = {"GIT_PROJECT_ROOT": str(tmp_path / "hosted"), "GIT_HTTP_EXPORT_ALL": "1", "PATH_INFO": path, "QUERY_STRING": query, "REQUEST_METHOD": self.command,
                    "CONTENT_TYPE": self.headers.get("Content-Type", ""), "CONTENT_LENGTH": str(len(body)), "GIT_PROTOCOL": self.headers.get("Git-Protocol", ""),
                    "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", "")}
            head, _, rest = subprocess.run(["git", "http-backend"], input=body, env=os.environ | told, capture_output=True).stdout.partition(b"\r\n\r\n")
            lines = dict(line.split(": ", 1) for line in head.decode().splitlines())
            self.send_response(int(lines.pop("Status", "200").split()[0]))
            for name, value in lines.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(rest)

        do_GET = do_POST = answer

        def log_message(self, *_):
            pass

    service = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=service.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{service.server_port}/shop/.git", code
    service.shutdown()
    service.server_close()


def test_an_agent_from_a_git_address(server, tmp_path, hosted):
    address, code = hosted
    dock = server({"DOCK_EDIT": "1"})
    look = lambda **body: dock.http.post("/bring/look", json=body, timeout=60)  # noqa: E731
    first = look(address=address).json()
    assert first["commit"] == git(code, "rev-parse", "HEAD") and first["folders"] == ["agents/pay", "agents/talk"] and first["agent"] is None and "Choose" in first["problem"]

    seen = look(looked=first["looked"], folder="agents/talk").json()
    agent = seen["agent"]
    assert (agent["framework"], agent["entry"], seen["folder"], seen["problem"]) == ("langgraph", "graph:builder", "agents/talk", None)
    assert "httpx==0.28.1" in agent["packages"] and any(p.startswith("langgraph>=") for p in agent["packages"])
    assert {"agent.yaml", "graph.py", "new.py"} <= {f["path"] for f in seen["files"]} and ".env" not in str(seen["files"])
    shown = dock.http.get(f"/bring/{first['looked']}/file", params={"path": "graph.py"}).json()
    assert "builder = " in shown["text"]
    assert dock.http.get(f"/bring/{first['looked']}/file", params={"path": "../../../agent.yaml"}).status_code == 403
    # Up to here nothing was made, installed or run.
    assert dock.http.get("/agents").json()["agents"] == [] and not list(tmp_path.rglob("ran"))

    made = dock.http.post("/bring", json={"looked": first["looked"], "id": "talk", "name": "Talk"})
    assert made.status_code == 200, made.text
    folder = tmp_path / "agents/talk"
    about = (folder / "agent.yaml").read_text(encoding="utf-8")
    assert "name: Talk" in about and first["commit"][:12] in about and address in about and not (folder / ".git").exists() and not (folder / ".env").exists()
    # Nothing of it is installed or run before somebody sets it up.
    assert dock.http.get("/agents/talk/inside").json()["new"] and dock.http.get("/agents").json()["agents"][0]["state"] == "new"
    assert "not set up" in said(dock.send("talk", "c", "hi")) and dock.http.post("/agents/talk/server", json={}).status_code == 400
    assert not list(tmp_path.rglob("ran")) and not (folder / ".venv").exists()
    good = (folder / "graph.py").read_text(encoding="utf-8")
    (folder / "graph.py").write_text("import nothing_like_this\n", encoding="utf-8")
    assert not dock.http.get("/agents/talk/inside?fresh=1", timeout=120).json()["ok"]
    (folder / "graph.py").write_text(good, encoding="utf-8")
    kept = dock.http.get("/agents/talk/inside").json()  # after a repair a person tries again; it does not start by itself
    assert kept["new"] and "nothing_like_this" in kept["problem"]
    assert dock.http.get("/agents/talk/inside?fresh=1", timeout=120).json()["ok"]
    assert dock.http.get("/agents").json()["agents"][0]["state"] == "ready"
    assert reply_of(dock.send("talk", "c", "hi"))

    mcp = Client(dock)
    again = mcp.call("look_at_repository", address=address, folder="agents/talk")
    assert "builder = " in mcp.call("read_from_repository", looked=again["looked"], path="graph.py")["text"]
    assert mcp.call("bring_repository", looked=again["looked"], id="twice", name="Twice")["next"] == "check_agent"

    pay = look(address=address, folder="agents/pay").json()["agent"]  # its own agent.yaml says what it gets and what it starts
    assert pay["env"] == [{"name": "SHOP_KEY", "set": False}] and pay["runs"] == ["run-this now"]
    dock.stop()
    dock = server({"DOCK_EDIT": "1"})
    assert dock.http.post("/bring", json={"looked": first["looked"], "id": "more", "name": "More"}).status_code == 404


def test_from_the_terminal(tmp_path, hosted):
    address, _ = hosted
    env = os.environ | {"DOCK_AGENTS_DIR": str(tmp_path / "agents"), "DOCK_STATE_DIR": str(tmp_path / "state")}
    bring = lambda answer, *more: subprocess.run([sys.executable, "-c", "from dock.cli import main; main()", "bring", address, "talk", *more], env=env, input=answer, capture_output=True, text=True)  # noqa: E731
    assert "agents/talk" in bring("").stderr  # which folders there are
    no = bring("n\n", "--folder", "agents/talk")
    assert "httpx==0.28.1" in no.stdout and "graph.py" in no.stdout and not (tmp_path / "agents/talk").exists()
    assert bring("y\n", "--folder", "agents/talk").returncode == 0 and (tmp_path / "agents/talk/graph.py").is_file()


def test_newer_code_of_an_agent_that_is_there(server, tmp_path, hosted):
    address, code = hosted
    talk = code / "agents/talk"
    (talk / "both.py").write_text("A = 1\nB = 2\nC = 3\nD = 4\nE = 5\n", encoding="utf-8")
    (talk / "fight.py").write_text("A = 1\n", encoding="utf-8")
    git(code, "add", "-A")
    git(code, "commit", "-qm", "three")
    dock = server({"DOCK_EDIT": "1"})
    seen = dock.http.post("/bring/look", json={"address": f"{address}#main", "folder": "agents/talk"}, timeout=60).json()
    assert dock.http.post("/bring", json={"looked": seen["looked"], "id": "talk", "name": "Talk"}).status_code == 200
    first = git(code, "rev-parse", "HEAD")
    assert dock.http.get("/agents/talk/versions").json()["origin"] == {"address": address, "commit": first, "folder": "agents/talk", "ref": "main"}
    look = lambda: dock.http.post("/agents/talk/newer", json={}, timeout=60).json()  # noqa: E731
    assert look() == {"commit": first, "newer": False, "changes": [], "others": []}

    mine = tmp_path / "agents/talk"
    (mine / "both.py").write_text("A = 1\nB = 2\nC = 3\nD = 4\nE = 'mine'\n", encoding="utf-8")
    (mine / "fight.py").write_text("A = 'mine'\n", encoding="utf-8")
    (mine / "own.py").write_text("X = 1\n", encoding="utf-8")
    (talk / "both.py").write_text("A = 'theirs'\nB = 2\nC = 3\nD = 4\nE = 5\n", encoding="utf-8")
    (talk / "fight.py").write_text("A = 'theirs'\n", encoding="utf-8")
    (talk / "graph.py").write_text(TALK.replace("got ", "now "), encoding="utf-8")
    (talk / "new.py").unlink()
    (talk / "requirements.txt").write_text("httpx==0.28.1\nrich==14.0.0\n", encoding="utf-8")
    (talk / "logo.png").write_bytes(b"\x89PNG\0")
    git(code, "add", "-A")
    git(code, "commit", "-qm", "four")
    found = look()
    assert found["newer"] and found["commit"] == git(code, "rev-parse", "HEAD") and found["others"] == ["logo.png"]
    changes = {c["path"]: c for c in found["changes"]}
    assert {path: c["yours"] for path, c in changes.items()} == {
        "both.py": "merged", "fight.py": "changed", "graph.py": "same", "new.py": "same", "requirements.txt": "same", "pyproject.toml": "same"}
    assert changes["both.py"]["after"].replace("\r\n", "\n") == "A = 'theirs'\nB = 2\nC = 3\nD = 4\nE = 'mine'\n" and changes["new.py"]["after"] is None

    shown = {path: [c["version"], c["becomes"]] for path, c in changes.items() if path not in ("fight.py", "pyproject.toml", "requirements.txt")}
    take = lambda what, commit: dock.http.post("/agents/talk/newer/take", json={"commit": commit, "shown": what}, timeout=60)  # noqa: E731
    assert take(shown | {"graph.py": ["x", "y"]}, found["commit"]).status_code == 409
    assert take(shown, first).status_code == 409
    assert take(shown, found["commit"]).status_code == 200
    assert "theirs" in (mine / "both.py").read_text(encoding="utf-8") and (mine / "fight.py").read_text(encoding="utf-8") == "A = 'mine'\n"
    assert not (mine / "new.py").exists() and (mine / "own.py").exists()
    versions = dock.http.get("/agents/talk/versions").json()
    assert versions["origin"]["commit"] == found["commit"] and found["commit"][:12] in versions["versions"][0]["why"]
    assert look()["newer"] is False
    mcp = Client(dock)
    assert mcp.call("look_for_newer_code", agent="talk")["newer"] is False

    write_agent(tmp_path / "agents", "own", TALK)
    assert dock.http.get("/agents/own/versions").json()["origin"] is None
    assert dock.http.post("/agents/own/newer", json={}).status_code == 400


def test_a_branch_and_what_can_go_wrong(server, tmp_path, hosted):
    address, code = hosted
    dock = server({"DOCK_EDIT": "1"})
    look = lambda **body: dock.http.post("/bring/look", json=body, timeout=60)  # noqa: E731
    old = look(address=f"{address}#old", folder="agents/talk").json()
    assert old["commit"] == git(code, "rev-parse", "old") and "new.py" not in str(old["files"])
    nothing = look(address=f"{address}#nothing")
    assert (nothing.status_code, nothing.json()["error"]) == (400, "There is no branch, tag or commit 'nothing' at this address")
    missing = look(address=address.replace("shop", "none"))
    assert missing.status_code == 400 and "could not be opened" in missing.json()["error"]
    assert look(address=address, folder="agents/none").status_code == 400
    assert look(address=address, folder="../..").status_code == 400


def test_what_an_address_may_be():
    repository = "https://github.com/someone/agents"
    assert read(repository) == read("github.com/someone/agents/") == Address(repository)
    assert read(f"{repository}.git") == Address(f"{repository}.git")
    assert read(f"{repository}/tree/main/shop/talk") == Address(repository, "main", "shop/talk")
    assert read("https://gitlab.com/a/b/c/-/tree/v1/talk") == Address("https://gitlab.com/a/b/c", "v1", "talk")
    assert read(f"{repository}#next") == Address(repository, "next")
    for wrong in ("", "http://example.com/a/b", "file:///etc", "git@github.com:a/b.git", "ext::sh -c touch", "--upload-pack=x", "https://me:secret@github.com/a/b", f"{repository}#-x", "https://github.com"):
        with pytest.raises(FileProblem):
            read(wrong)


def test_the_pages_of_an_agent_come_along(tmp_path):
    code = {"backend/requirements.txt": "langgraph\nfastapi\n", "backend/server.py": "from fastapi import FastAPI\nimport graph\napp = FastAPI()\n@app.get('/api/items')\ndef items(): return []\n@app.get('/about')\ndef about(): return {}\n",
            "backend/graph.py": "from langgraph.graph import StateGraph\nb = StateGraph(dict)\ngraph = b.compile()\n", ".env.example": "NEXT_PUBLIC_API_URL=http://localhost:8080/api\nNEXT_PUBLIC_KEY=your_key\n",
            "frontend/package.json": json.dumps({"dependencies": {"next": "16"}}), "frontend/package-lock.json": "{}", "frontend/node_modules/x/index.js": "1", "frontend/app/(site)/about/page.tsx": "export default 1",
            "frontend/lib/api.ts": "const a = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api'; const k = process.env.NEXT_PUBLIC_KEY!; const m = process.env.NEXT_PUBLIC_MODE || 'x'"}
    root = tmp_path / "looked"
    for name, text in code.items():
        (root / "code" / name).parent.mkdir(parents=True, exist_ok=True)
        (root / "code" / name).write_text(text, encoding="utf-8")
    places = repositories.Repositories(tmp_path / "brought")
    one = places.looked["x"] = repositories.Looked(Address("https://example.org/a"), root, "0" * 40)
    found = places._see(one, None)
    assert (found["folder"], found["pages"], found["problem"]) == ("backend", ["frontend"], None)  # it chooses by itself
    agent = tmp_path / "agents/shop"
    agent.mkdir(parents=True)
    places.make("x", agent, "shop", "Shop", "frontend")
    said = yaml.safe_load((agent / "agent.yaml").read_text(encoding="utf-8"))["serve"]
    assert said["command"].startswith("uvicorn server:app") and said["pages"] == {
        "folder": "frontend", "build": ["npm ci", "npm run build"], "command": "npx --no-install next start -H 127.0.0.1 -p {port}", "api": ["/api"], "env": ["NEXT_PUBLIC_KEY"], "values": {"NEXT_PUBLIC_API_URL": "/-api/api"}}
    (root / "code/frontend/Dockerfile").write_text('FROM node\nCMD ["npm", "run", "dev"]\n', encoding="utf-8")  # it is never built there
    said = frontend.describe(root / "code/frontend", "frontend", [])
    assert said["build"] == ["npm ci"] and " next dev " in said["command"]
    assert (agent / "frontend/lib/api.ts").is_file() and not (agent / "frontend/node_modules").exists()
