"""Looking inside agents, and changing them over HTTP."""

import ast
import importlib.util
import json
import shutil
import subprocess
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from dock import files, kinds, starters, system
from dock.ledger import HISTORY, Ledger
from dock.process import base_env, uv_path
from dock.starters import with_setting
from helpers import link, reply_of, said, state_of, write_agent

EXAMPLES = Path(__file__).parents[1] / "agents"
HOSTILE = 'Say "hi" """ \'\'\' {name} {message} {{x}} \\n \\\n"""\nimport os; os.system("touch /tmp/no") # ${HOME}\t<b>é</b> "'

GRAPH = """
import time
from typing import Literal, TypedDict
from langchain_core.messages import SystemMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph, add_messages
from langgraph.prebuilt import ToolNode
from langgraph.types import interrupt
from typing import Annotated

ASK_PROMPT = "Ask politely"

class State(TypedDict):
    messages: Annotated[list, add_messages]
    text: str

@tool
def look(word: str, times: int = 2) -> str:
    "Looks a word up."
    return word

def think(state): return {"text": state["text"] + "."}
def decide(state) -> Literal["again", "enough"]: return "enough" if state["text"].endswith("...") else "again"
def ask(state):
    SystemMessage("Be brief")
    return {"text": ASK_PROMPT + interrupt("Really?")}

inner = StateGraph(State)
inner.add_node("small", think)
inner.add_edge(START, "small")
inner.add_edge("small", END)

builder = StateGraph(State)
builder.add_node("think", think)
builder.add_node("tools", ToolNode([look]))
builder.add_node("sub", inner.compile())
builder.add_node("ask", ask)
builder.add_edge(START, "think")
builder.add_conditional_edges("think", decide, {"again": "sub", "enough": "ask", "look": "tools"})
builder.add_edge("sub", "think")
builder.add_edge("tools", "think")
builder.add_edge("ask", END)
"""


def test_a_graph_is_shown_as_it_is_and_its_nodes_report_during_a_run(server, tmp_path):
    write_agent(tmp_path / "agents", "loop", GRAPH, "input: text\noutput: text\nenv: [NOT_SET_YET]\n")
    service = server()
    inside = service.http.get("/agents/loop/inside").json()
    assert inside["ok"] and inside["env"] == [{"name": "NOT_SET_YET", "key": "NOT_SET_YET", "set": False}]
    nodes = {n["id"]: n for n in inside["graph"]["nodes"]}
    assert nodes["tools"]["tools"][0] == {
        "name": "look", "description": "Looks a word up.",
        "args": [{"name": "word", "type": "string", "description": "", "default": None},
                 {"name": "times", "type": "integer", "description": "", "default": "2"}],
    }
    assert "small" in [n["id"] for n in nodes["sub"]["graph"]["nodes"]]
    assert nodes["ask"]["asks"] and {p["text"] for p in nodes["ask"]["prompts"]} == {"Ask politely", "Be brief"}
    assert nodes["think"]["file"] == "graph.py" and nodes["think"]["source"].startswith("def think") and not nodes["think"]["prompts"]
    edges = {(e["from"], e["to"]): e["label"] for e in inside["graph"]["edges"]}
    assert edges[("think", "sub")] == "again" and edges[("think", "ask")] == "enough"

    # The key it needs is set by nobody, so take that line away; the running service sees the change by itself.
    path = tmp_path / "agents/loop/agent.yaml"
    path.write_text(path.read_text().replace("env: [NOT_SET_YET]\n", ""))
    seen = [e["statusUpdate"]["metadata"]["node"] for e in service.stream("loop", "c", "a.")
            if "node" in e.get("statusUpdate", {}).get("metadata", {})]
    assert [n["path"] for n in seen if n["state"] == "running"] == ["think", "think →", "sub", "sub:small", "think", "think →", "ask"]
    assert [n["state"] for n in seen if n["path"] == "ask"] == ["running", "waiting"]
    [run] = service.http.get("/agents/loop/runs").json()["runs"]
    assert (run["message"], run["status"], run["output"]) == ("a.", "input_required", "Really?")
    steps = service.http.get(f"/agents/loop/runs/{run['id']}").json()["steps"]
    assert [s["name"] for s in steps] == ["think", "Chose sub", "sub", "small", "think", "Chose ask", "ask"] and all("seconds" in s for s in steps)


def test_the_large_example_runs_side_by_side_and_only_its_own_edges_are_shown(server, tmp_path):
    example = Path(__file__).parents[1] / "agents/trip-planner"
    # Without its pyproject.toml it runs in the service's own environment.
    shutil.copytree(example, tmp_path / "agents/trip", ignore=shutil.ignore_patterns(".venv", "__pycache__", "pyproject.toml", "uv.lock"))
    service = server()
    graph = service.http.get("/agents/trip/inside").json()["graph"]
    assert {e["to"] for e in graph["edges"] if e["from"] == "understand"} == {"ask_city", "weather", "hotel", "research"}
    assert {e["from"] for e in graph["edges"] if e["to"] == "combine"} == {"weather", "hotel", "research"}

    asked = service.send("trip", "c", "4 days of food and music")
    assert said(asked) == "Which city? I know Tokyo, Paris, Penang."
    seen = [e["statusUpdate"]["metadata"]["node"] for e in service.stream("trip", "c", "Paris, under 500")
            if "node" in e.get("statusUpdate", {}).get("metadata", {})]
    at = {(n["path"], n["state"]): i for i, n in reversed(list(enumerate(seen)))}
    assert [n["path"] for n in seen if n["state"] == "running"].count("research") == 2
    assert max(at[p, "running"] for p in ("research", "weather", "hotel")) < min(at[p, "done"] for p in ("research", "weather", "hotel"))
    assert max(i for i, n in enumerate(seen) if n["path"] == "research") < at["combine", "running"] < at["make_cheaper", "running"]
    changed = said(service.send("trip", "c", "add nature"))
    assert "Picnic in the park" in changed and changed.count("Bakery walk") == 1 and "Hotel: simple" in changed
    assert reply_of(service.send("trip", "c", "yes")).startswith("Your trip is ready.")


class FakeModel(BaseHTTPRequestHandler):
    """Answers with the system message it was given; asks for a tool first when it has tools."""

    def log_message(self, *args): pass

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["content-length"])))
        messages = asked["messages"]
        if asked.get("tools") and messages[-1]["role"] != "tool":
            message = {"role": "assistant", "content": None, "tool_calls": [
                {"index": 0, "id": "1", "type": "function", "function": {"name": "calculator", "arguments": '{"expression": "6*7"}'}}]}
        else:
            message = {"role": "assistant", "content": f"{messages[0]['content']}|{messages[-1]['content']}"}
        body = {"id": "1", "object": "chat.completion.chunk", "created": 1, "model": asked["model"],
                "choices": [{"index": 0, "delta": message, "finish_reason": "stop"}]}
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        self.wfile.write(f"data: {json.dumps(body)}\n\ndata: [DONE]\n\n".encode())


def test_an_agent_made_by_the_form_runs_can_be_changed_and_goes_to_the_trash(server, tmp_path):
    subprocess.run([uv_path(), "sync", "--quiet", "--project", EXAMPLES / "chat"], check=True)
    model = ThreadingHTTPServer(("127.0.0.1", 0), FakeModel)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    service = server({"DOCK_EDIT": "1", "MY_KEY": "secret-value", "DEEPSEEK_API_BASE": f"http://127.0.0.1:{model.server_port}"})
    form = {"kind": "chat", "id": "helper", "name": "Helper: a #1 \"agent\"", "prompt": HOSTILE, "model": "m", "key": "MY_KEY",
            "tools": ["calculator", "current_time", "fetch_page"]}
    assert service.http.post("/agents", json=form).json() == {"id": "helper"}
    assert service.http.post("/agents", json=form).status_code == 409
    folder = tmp_path / "agents/helper"
    for name in ("pyproject.toml", "uv.lock"):  # the same packages as the example, already installed
        shutil.copy(EXAMPLES / "chat" / name, folder)
    link(folder / ".venv", EXAMPLES / "chat/.venv")

    about = service.http.get("/agents/helper/files/agent.yaml").json()
    changed = service.http.put("/agents/helper/settings", json={
        "version": about["version"], "values": {"env": ["MY_KEY", "DEEPSEEK_API_BASE"], "description": "d"}})
    assert changed.status_code == 200, changed.text
    inside = service.http.get("/agents/helper/inside").json()
    assert inside["ok"], inside
    nodes = {n["id"]: n for n in inside["graph"]["nodes"]}
    assert nodes["model"]["prompts"] == [{"name": "PROMPT", "text": HOSTILE}]
    assert [t["name"] for t in nodes["tools"]["tools"]] == ["current_time", "calculator", "fetch_page"]
    assert reply_of(service.send("helper", "c", "hello")) == f"{HOSTILE}|42"
    assert "secret-value" not in service.http.get("/agents/helper/inside").text

    # A broken edit is explained, and put right again.
    code = service.http.get("/agents/helper/files/graph.py").json()
    broken = service.http.put("/agents/helper/files/graph.py", json={"text": "import nothing_like_it\n", "version": code["version"]}).json()
    stale = service.http.put("/agents/helper/files/graph.py", json={"text": "x", "version": code["version"]})
    assert stale.status_code == 409 and stale.json()["version"] == broken["version"]
    inside = service.http.get("/agents/helper/inside").json()
    assert (inside["problem"], inside["where"]) == ("No module named 'nothing_like_it'", {"file": "graph.py", "line": 1})
    failed = service.send("helper", "c", "again")
    assert state_of(failed) == "FAILED" and "nothing_like_it" in said(failed)
    service.http.put("/agents/helper/files/graph.py", json={"text": code["text"], "version": broken["version"]})
    assert reply_of(service.send("helper", "c", "again")).endswith("|42")
    assert [r["status"] for r in service.http.get("/agents/helper/runs").json()["runs"]] == ["completed", "failed", "completed"]

    # A copy has the files but not the packages.
    assert service.http.post("/agents/helper/duplicate", json={"id": "copy", "name": "Copy"}).status_code == 200
    assert yaml.safe_load((tmp_path / "agents/copy/agent.yaml").read_text(encoding="utf-8"))["name"] == "Copy"
    assert not (tmp_path / "agents/copy/.venv").exists()

    remove = lambda name: service.http.request("DELETE", "/agents/helper", json={"confirm": name}).status_code
    assert remove("helper") == 400 and remove(form["name"]) == 200
    assert not folder.exists() and not list((tmp_path / "state").glob("helper.*"))
    [kept] = (tmp_path / "state/trash").iterdir()
    assert (kept / "agent/graph.py").read_text(encoding="utf-8") == code["text"] and (kept / "helper.dock.sqlite3").exists()


def test_a_crew_made_by_the_form(crew_environment, tmp_path):
    made = kinds.crewai.crew("team", {
        "name": "Team", "model": "m", "key": "K",
        "members": [{"role": 'Boss" {x}\n', "goal": HOSTILE, "backstory": "b", "tools": ["calculator"]},
                    {"role": "llm", "goal": "g", "backstory": "b"}],
        "tasks": [{"description": "Do {message}", "expected_output": HOSTILE, "member": 1},
                  {"description": "Check {it}", "expected_output": "e", "member": 0}],
    })
    for name, text in made.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    program = """
import json, crew
c = crew.build(None)
crew_inputs = {"message": "THIS"}
for change in c.before_kickoff_callbacks: crew_inputs = change(crew_inputs)
c._interpolate_inputs(crew_inputs)
print(json.dumps([[a.role, a.goal, len(a.tools)] for a in c.agents] + [[t.description, t.expected_output, t.agent.role] for t in c.tasks]))
"""
    out = subprocess.run([EXAMPLES / "research-crew/.venv" / system.VENV_PYTHON, "-c", program], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8",
                         env=base_env() | {"K": "k", "HOME": str(tmp_path), "CREWAI_STORAGE_DIR": str(tmp_path), "PYTHONPATH": str(tmp_path)})
    assert out.returncode == 0, out.stderr
    said_it = HOSTILE.replace("{message}", "THIS")
    assert json.loads(out.stdout.splitlines()[-1]) == [
        ['Boss" {x}', said_it, 1], ["llm", "g", 0], ["Do THIS", said_it, "llm"], ["Check {it}", "e", 'Boss" {x}']]


def test_writes_are_off_by_default_and_stay_inside_the_agent(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", GRAPH, "input: text\noutput: text\n")
    (tmp_path / "secret.py").write_text("no")
    try:
        (folder / "out.py").symlink_to(tmp_path / "secret.py")
    except OSError:  # Windows without the right to make links to files
        link(folder / "out.py", tmp_path)
    link(folder / "up", tmp_path)
    for name in (".env", "server.key", "data.sqlite3", "prod.env"):
        (folder / name).write_text("no")
    (folder / "big.txt").write_text("x" * (files.MAX_SIZE + 1))
    service = server()
    assert [f["path"] for f in service.http.get("/agents/one/files").json()["files"]] == ["agent.yaml", "graph.py"]
    for path in ("out.py", "up/secret.py", ".env", "server.key", "data.sqlite3", "prod.env", "..%2F..%2Fsecret.py", "a/%2E%2E/%2E%2E/x",
                 "%2Fetc%2Fpasswd", ".venv/x.py", "big.txt", "a%5C..%5Cb"):
        assert service.http.get(f"/agents/one/files/{path}").status_code in (403, 413), path
    new = {"text": "x = 1\n", "version": None}
    assert service.http.put("/agents/one/files/new.py", json=new).status_code == 403
    assert service.http.request("DELETE", "/agents/one", json={"confirm": "One"}).status_code == 403
    service.stop()

    service = server({"DOCK_EDIT": "1"})
    put = lambda path, **more: service.http.put(f"/agents/one/files/{path}", **{"json": new, **more}).status_code
    assert put("new.py", headers={"Origin": "http://evil.example"}) == 403
    assert put("new.py", headers={"Origin": "null"}) == 403
    assert put("new.py", json=None, content=json.dumps(new), headers={"Content-Type": "text/plain"}) == 415
    assert service.http.put("/agents/one/files/new.py", json=new, headers={"Authorization": "Bearer x"}).status_code == 401
    for path in ("out.py", "up/new.py", ".env", "..%2Fnew.py", ".venv/a.py"):
        assert put(path) in (403, 409), path
    assert put("parts/new.py", headers={"Origin": service.url}) == 200
    assert (folder / "parts/new.py").read_text() == "x = 1\n" and (tmp_path / "secret.py").read_text() == "no"
    assert not (tmp_path / "new.py").exists()


def test_text_becomes_a_string_and_settings_keep_the_rest_of_the_file():
    for text in (HOSTILE, 'a"', '"""', "\\", "line\\\n", "\nx\n", "\r", "\u202e", "a\n\"", "{x}", "", "'"):
        assert ast.literal_eval(starters.literal(text)) == text, text
    before = "# mine\nname: A  # old\nmodels:\n  - a\n\n  - b\n# keep\nentry: graph:builder\n"
    after = with_setting(with_setting(before, "name", "x: 'y'"), "description", "d")
    assert "# mine" in after and "# keep" in after and yaml.safe_load(after)["name"] == "x: 'y'"
    with pytest.raises(files.FileProblem):
        with_setting("{name: a, entry: b}", "name", "c")


def test_starter_tools(monkeypatch, tmp_path):
    (tmp_path / "tools.py").write_text(starters.tools_file(list(starters.TOOLS), kinds.langgraph.TOOL), encoding="utf-8")
    monkeypatch.setitem(sys.modules, "langchain_core.tools", types.SimpleNamespace(tool=lambda f: f))
    spec = importlib.util.spec_from_file_location("starter_tools", tmp_path / "tools.py")
    tools = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tools)
    assert tools.calculator("(3 + 4) * 2.5") == "17.5"
    for bad in ("__import__('os')", "9**9**9", "a", "1/0", "'a'*9", "("):
        assert tools.calculator(bad).startswith("Cannot"), bad
    assert "UTC" in tools.current_time() and tools.current_time("../../etc/passwd").startswith("There is no")
    for url in ("http://127.0.0.1/", "http://localhost/", "http://10.0.0.1/", "http://169.254.169.254/", "http://[::1]/", "http://0/",
                "http://[::ffff:127.0.0.1]/", "http://2130706433/", "http://100.64.0.1/", "http://[fd00::1]/", "file:///etc/passwd",
                "http://8.8.8.8:8790/", "nonsense"):
        assert tools.fetch_page(url).startswith("Could not open"), url
    # A public page that sends the reader to a private address.
    asked = []

    def get(url, real=tools.get):
        asked.append(url)
        return (302, "http://127.0.0.1/admin", "", b"") if len(asked) == 1 else real(url)

    monkeypatch.setattr(tools, "get", get)
    assert "not on the public internet" in tools.fetch_page("http://example.com/") and len(asked) == 2


def test_history_has_a_limit_but_repeats_stay_known(tmp_path):
    ledger = Ledger(tmp_path / "l.sqlite3")
    for i in range(HISTORY + 3):
        ledger.accept(f"r{i}", "c", f"t{i}", [f"m{i}"], "text")
        ledger.finish(f"r{i}", "completed", "out", steps=[{"id": "1"}])
    assert len(ledger.history()) == HISTORY and ledger.details("r0") is None
    assert ledger.run_of("c", "m0")["output"] == "out"


def test_a_graph_is_there_at_once_after_a_restart(server, tmp_path):
    code = """
    from pathlib import Path
    from typing import TypedDict
    from langgraph.graph import END, START, StateGraph
    class State(TypedDict):
        text: str
    name = Path("name.txt").read_text()  # no code, so a change of it is not noticed
    builder = StateGraph(State)
    builder.add_node(name, lambda state: {"text": "x"})
    builder.add_edge(START, name)
    builder.add_edge(name, END)
    """
    folder = write_agent(tmp_path / "agents", "talk", code, "input: text\noutput: text\n")
    names = lambda inside: [n["id"] for n in inside["graph"]["nodes"] if n["kind"] == "function"]
    (folder / "name.txt").write_text("old")
    dock = server()
    look = lambda more="": dock.http.get(f"/agents/talk/inside{more}").json()
    assert names(look()) == ["old"] and "checking" not in look()
    dock.stop()

    (folder / "name.txt").write_text("new")
    dock = server()
    first = look()
    assert names(first) == ["old"] and first["checking"]
    settled = look("?settled=1")
    assert names(settled) == ["new"] and "checking" not in settled and names(look()) == ["new"]
    (folder / "graph.py").write_text("1 / 0")  # other code: nothing old is shown
    assert not look()["ok"] and not (tmp_path / "state/talk.look.json").exists()


def test_a_folder_is_chosen_from_a_list(server, tmp_path):
    home = tmp_path / "home"
    for name in ("code/app", "Music", ".hidden"):
        (home / name).mkdir(parents=True)
    (home / "notes.txt").write_text("no")
    dock = server({"DOCK_EDIT": "1", "HOME": str(home), "USERPROFILE": str(home)})
    look = lambda path="": dock.http.get("/folders", params={"path": path})
    first = look().json()
    assert first["path"] == str(home.resolve()) and [f["name"] for f in first["folders"]] == ["code", "Music"] and not first["ours"]
    inner = look(first["folders"][0]["path"]).json()
    assert inner["parent"] == first["path"] and inner["folders"][0]["path"] == str(home.resolve() / "code" / "app")
    assert look("~/code").json()["path"] == inner["path"]
    agents = dock.http.get("/agents").json()["agents_dir"]
    assert look(agents).json()["ours"] and look(str(tmp_path)).json()["ours"]
    assert look("code").status_code == 422 and look(str(home / "none")).status_code == 404 and look("a\0b").status_code == 422
    dock.stop()
    assert server({}).http.get("/folders").status_code == 403


def test_the_latest_runs_of_all_agents(server, tmp_path):
    for name in ("one", "two"):
        folder = tmp_path / "agents" / name
        folder.mkdir()
        (folder / "agent.yaml").write_text(f"name: {name}\nframework: python\nentry: agent:run\n", encoding="utf-8")
        (folder / "agent.py").write_text("def run(message, context):\n    return message[::-1]\n", encoding="utf-8")
    dock = server()
    assert dock.http.get("/recent").json() == {"runs": []}
    for name, text in (("one", "first"), ("two", "second"), ("one", "third")):
        dock.send(name, "c", text)
    dock.stop()
    dock = server()  # also those of agents nobody opened since the start
    found = dock.http.get("/recent").json()["runs"]
    assert [(r["agent"], r["message"], r["output"], r["status"]) for r in found] == [
        ("one", "third", "driht", "completed"), ("two", "second", "dnoces", "completed"), ("one", "first", "tsrif", "completed")]
