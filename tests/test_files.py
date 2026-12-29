"""Files: which ones an agent gets, pictures for models that see, what an agent may give back, and who may fetch it."""

import base64
import os
import subprocess
import sys

import pytest

from dock import attachments, ledger
from helpers import TOKEN, reply_of, said, state_of, wait_until, write_agent, write_crew, write_with
from samples import ADK, CREWAI, ENVIRONMENTS, OPENAI_AGENTS, PYDANTIC_AI, write_python, write_sample
from test_ways import events

PNG = b"\x89PNG\r\n\x1a\n" + b"a picture" * 10
PDF = b"%PDF-1.7 a page"

# Each says how many pictures and PDF files came with the request.
LANGGRAPH = """
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.graph import END, START, MessagesState, StateGraph

class Fake(BaseChatModel):
    @property
    def _llm_type(self):
        return "fake"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        parts = [p for m in messages if isinstance(m.content, list) for p in m.content]
        saw = [sum(p["type"] == kind for p in parts) for kind in ("image_url", "file")]
        return ChatResult(generations=[ChatGeneration(message=AIMessage(f"saw {saw}"))])

builder = StateGraph(MessagesState)
builder.add_node("Work", lambda state: {"messages": [Fake().invoke(state["messages"])]})
builder.add_edge(START, "Work")
builder.add_edge("Work", END)
"""
SEE = {
    "langgraph": lambda agents: write_agent(agents, "sample", LANGGRAPH),
    "crewai": lambda agents: write_crew(agents, "sample", CREWAI.replace("from act import act\n", "").replace(
        "            act(text)\n", "").replace("    def call(", "    def supports_multimodal(self):\n        return True\n\n    def call(").replace("got {text}", "saw [{str(messages).count('data:image/png')}, {str(messages).count('data:application/pdf')}]")),
    "adk": lambda agents: write_with(agents, "sample", ADK.replace("from act import act, asyncio\n", "").replace("        await act(text, asyncio.sleep)\n", "").replace(
        "text = request.contents[-1].parts[-1].text", "kinds = [p.inline_data.mime_type for c in request.contents for p in c.parts if p.inline_data]").replace(
        "got {text}", "saw {[kinds.count(k) for k in ('image/png', 'application/pdf')]}"), "language-desk", "adk"),
    "pydantic-ai": lambda agents: write_with(agents, "sample", PYDANTIC_AI.replace("from act import act, asyncio\n", "").replace("    await act(text, asyncio.sleep)\n", "").replace(
        "text = messages[-1].parts[-1].content", "kinds = [getattr(one, 'media_type', '') for m in messages for p in m.parts if isinstance(p.content, list) for one in p.content]").replace(
        "got {text}", "saw {[kinds.count(k) for k in ('image/png', 'application/pdf')]}"), "reminders", "pydantic-ai"),
    "openai-agents": lambda agents: write_with(agents, "sample", OPENAI_AGENTS.replace("from act import act, asyncio\n", "").replace("    await act(text, asyncio.sleep)\n", "").replace(
        'text = call.input[-1]["content"]', 'kinds = [p["type"] for i in call.input if isinstance(i.get("content"), list) for p in i["content"]]').replace(
        "got {text}", "saw {[kinds.count(k) for k in ('input_image', 'input_file')]}"), "help-desk", "openai-agents"),
}


def accept(directory, *types: str) -> None:
    with open(directory / "agent.yaml", "a", encoding="utf-8") as f:
        f.write(f"accepts: [{', '.join(types)}]\n")


@pytest.mark.parametrize("kind", sorted(SEE))
def test_pictures_reach_the_model_also_after_a_restart(server, request, tmp_path, kind):
    if fixture := ENVIRONMENTS.get(kind):
        request.getfixturevalue(fixture)
    directory = SEE[kind](tmp_path / "agents")
    dock = server()
    refused = dock.send("sample", "c", "look", files={"a.png": PNG})
    assert state_of(refused) == "FAILED" and "cannot take a.png" in said(refused)
    accept(directory, "image/*", "application/pdf")
    assert reply_of(dock.send("sample", "c", "look", files={"a.png": PNG, "b.pdf": PDF})) == "saw [1, 1]"
    saved = [p for p in (tmp_path / "state").rglob("*") if p.is_file() and p.parent.parent.name != "sample.files"]
    assert not [p for p in saved if PNG in p.read_bytes() or base64.b64encode(PNG) in p.read_bytes()]  # neither tasks nor conversations hold it
    if kind != "crewai":  # it keeps no conversation
        dock.stop()
        assert reply_of(server().send("sample", "c", "and now?")) == "saw [1, 1]"


GIVES = """
import os, tempfile

def run(message, context):
    if message == "temp":
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"<script>")
        context.file(f.name, "../page.html")
        os.unlink(f.name)
        return
    if message.startswith("asks "):
        return context.ask_agent("other", message[5:], files=[f["name"] for f in context.files])
    if message.startswith("give "):
        context.file(message[5:])
        return "given"
    return " ".join(f"{f['name']} {f['type']} {f['size']}" for f in context.files) or "nothing"
"""


@pytest.fixture
def giver(tmp_path):
    directory = write_python(tmp_path / "agents")
    (directory / "agent.py").write_text(GIVES, encoding="utf-8")
    return directory


def test_what_is_sent_is_checked(server, giver):
    dock = server({"DOCK_FILE_MB": "0.001"})
    assert reply_of(dock.send("sample", "c", "", files={"C:\\x\\a.csv": b"1,2", "b.jpg": PNG, "c.png": b"no picture"})) == f"a.csv text/csv 3 b.jpg image/png {len(PNG)} c.png text/plain 10"
    for files, problem in (({"a": b"x" * 1100}, "too large"), ({str(i): b"x" for i in range(11)}, "at most 10 files"), ({str(i): b"x" * 800 for i in range(3)}, "too large together")):
        assert problem in said(dock.send("sample", "c", "hi", files=files))
    asked = dock.params("c", "hi")
    asked["message"]["parts"].append({"url": "http://127.0.0.1/secret"})
    assert said(dock.rpc("sample", "SendMessage", asked)["result"]["task"]) == "Send the file itself, not its address"
    accept(giver, "image/*")
    assert "It takes image/*" in said(dock.send("sample", "d", "hi", files={"a.csv": b"1"}))
    card = dock.http.get("/agents/sample/.well-known/agent-card.json").json()
    assert card["defaultInputModes"] == ["text/plain", "image/*"]


def test_an_agent_gives_only_its_own_files(server, giver, tmp_path):
    dock = server()
    (giver / ".env").write_text("KEY=1", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("x", encoding="utf-8")
    wrong = {".env": "can hold secrets", "nothing.txt": "There is no file nothing.txt"}
    if sys.platform != "win32":
        os.symlink("/etc/hostname", giver / "link.txt")
        wrong |= {"/etc/hostname": "not in the agent's folder", "link.txt": "a link leads to it", "../../../../../../../../../etc/hostname": "not in the agent's folder"}
    for path, problem in wrong.items():
        assert problem in said(dock.send("sample", "c", f"give {path}"))
    task = dock.send("sample", "c", "temp", message_id="m")
    assert state_of(task) == "COMPLETED", said(task)
    [part] = task["artifacts"][0]["parts"]
    assert (part["filename"], part["mediaType"]) == ("page.html", "text/html")
    answer = dock.http.get(part["url"])
    assert answer.content == b"<script>" and answer.headers["x-content-type-options"] == "nosniff" and answer.headers["content-disposition"].startswith("attachment")
    again = dock.send("sample", "c", "temp", message_id="m")
    assert again["artifacts"][0]["parts"][0]["url"] == part["url"]  # nothing ran again


def test_files_for_apps(server, giver):
    dock = server({"DOCK_EDIT": "1"})
    one, two = ({"Authorization": f"Bearer {dock.http.post('/apps', json={'name': name, 'agents': ['sample']}).json()['token']}"} for name in ("one", "two"))
    sent = {"files": [{"name": "a.csv", "data": base64.b64encode(b"1,2").decode()}]}
    assert dock.http.post("/agents/sample/invoke", json=sent, headers=one).json()["output"] == "a.csv text/csv 3"
    assert dock.http.post("/agents/sample/invoke", json={"files": [{"name": "a", "data": "§"}]}, headers=one).json()["error"] == "data of a file must be base64"
    done = dock.http.post("/agents/sample/invoke", json={"input": "temp", "conversation": "t1"}, headers=one).json()
    [file] = done["files"]
    assert (file["name"], file["size"]) == ("page.html", 8)
    assert dock.http.get("/agents/sample/conversations/t1/result", headers=one).json()["files"] == [file]
    assert [dock.http.get(file["url"], headers=who).status_code for who in (one, two)] == [200, 404]

    assert [dock.http.request(way, "/agents/sample/files/a/agent.py", headers=one, json={}).status_code for way in ("GET", "PUT")] == [403, 403]  # its code

    picture = {"type": "image", "source": {"type": "data", "value": base64.b64encode(PNG).decode(), "mimeType": "image/png"}}
    old = {"type": "binary", "mimeType": "text/csv", "filename": "b.csv", "data": base64.b64encode(b"1").decode()}
    found = events(dock, [{"id": "m", "role": "user", "content": [{"type": "text", "text": "what"}, picture, old]}])
    assert "".join(e["delta"] for e in found if e["type"] == "TEXT_MESSAGE_CONTENT") == f"file-1.png image/png {len(PNG)} b.csv text/csv 1"
    away = {"type": "image", "source": {"type": "url", "value": "https://example.com/a.png", "mimeType": "image/png"}}
    found = events(dock, [{"id": "m3", "role": "user", "content": [away, old]}], run="r3")  # what cannot be used does not stop the run
    [left] = [e["value"] for e in found if e.get("name") == "file_left_out"]
    assert left == {"name": "file-1.png", "reason": "Send the file itself, not its address"} and found[-1]["type"] == "RUN_FINISHED"
    assert "b.csv text/csv 1" in "".join(e["delta"] for e in found if e["type"] == "TEXT_MESSAGE_CONTENT")
    [event] = [e for e in events(dock, [{"id": "m2", "role": "user", "content": "temp"}], run="r2") if e["type"] == "CUSTOM"]
    assert event["name"] == "file" and dock.http.get(event["value"]["url"]).content == b"<script>"


def test_agents_pass_files_on(server, giver, tmp_path):
    other = tmp_path / "agents/other"
    other.mkdir()
    (other / "agent.yaml").write_text("framework: python\nentry: agent:run\n", encoding="utf-8")
    (other / "agent.py").write_text(GIVES, encoding="utf-8")
    with open(giver / "agent.yaml", "a", encoding="utf-8") as f:
        f.write("agents: [other]\n")
    dock = server()
    assert reply_of(dock.send("sample", "c", "asks what", files={"a.csv": b"1,2"})) == "a.csv text/csv 3"
    task = dock.send("sample", "c", "asks temp")
    assert "artifacts" in task, task
    file, text = task["artifacts"]
    assert "also gets these files: page.html" in text["parts"][0]["text"]
    assert dock.http.get(file["parts"][0]["url"]).content == b"<script>" and "/agents/sample/" in file["parts"][0]["url"]


def test_a_question_comes_first_and_old_files_go(server, tmp_path, monkeypatch):
    write_agent(tmp_path / "agents", "sample", """
        from typing import TypedDict
        from langgraph.graph import END, START, StateGraph
        from langgraph.types import interrupt

        class State(TypedDict):
            text: str

        builder = StateGraph(State)
        builder.add_node("Work", lambda state: {"text": interrupt("Sure?")})
        builder.add_edge(START, "Work")
        builder.add_edge("Work", END)
    """)
    dock = server()
    assert state_of(dock.send("sample", "c", "hi", files={"a.txt": b"one"})) == "INPUT_REQUIRED"
    assert said(dock.send("sample", "c", "yes", files={"a.txt": b"one"})).startswith("Answer the question first")
    dock.stop()
    kept = list((tmp_path / "state/sample.files").glob("*/*"))
    assert len(kept) == 1
    monkeypatch.setattr(ledger, "HISTORY", 1)
    book = ledger.Ledger(tmp_path / "state/sample.dock.sqlite3")
    book.accept("later", "d", "t", ["m"])
    book.finish("later", "completed", "x")
    book.close()
    assert not kept[0].exists()


def test_a_large_text_is_refused_for_a_model_and_forms_take_only_what_is_named(tmp_path):
    from dock.agents import load_agent

    directory = write_sample("langgraph", tmp_path)
    agent = load_agent(tmp_path, "sample")
    attachments.check(agent, [attachments.made("a.md", "", b"x" * attachments.IN_MESSAGE)])
    with pytest.raises(attachments.Refused, match="at most 200 KB"):
        attachments.check(agent, [attachments.made(n, "", b"x" * 150_000) for n in ("a.md", "b.md")])
    accept(directory, "text/csv")
    (directory / "agent.yaml").write_text((directory / "agent.yaml").read_text() + "takes: {text: text}\n", encoding="utf-8")
    agent = load_agent(tmp_path, "sample")
    attachments.check(agent, [attachments.made("a.csv", "", b"1")])
    with pytest.raises(attachments.Refused, match="It takes text/csv"):
        attachments.check(agent, [attachments.made("a.md", "", b"x")])


def test_files_in_a_terminal_and_in_a_try(server, giver, tmp_path):
    """Nobody but the service answers an agent that gives a file, so these two must do it as well."""
    env = {**os.environ, "DOCK_AGENTS_DIR": str(giver.parent), "DOCK_STATE_DIR": str(tmp_path / "s"), "PYTHONIOENCODING": "utf-8"}
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.csv").write_bytes(b"1,2")

    def terminal(*words):
        return subprocess.run([sys.executable, "-m", "dock", *words], env=env, cwd=tmp_path / "in", capture_output=True, text=True, encoding="utf-8", timeout=60)

    assert terminal("run", "sample", "hi", "--file", "a.csv").stdout.strip() == "a.csv text/csv 3"
    for name in ("page.html", "page-2.html"):  # nothing is replaced
        done = terminal("run", "sample", "temp")
        assert done.returncode == 0 and name in done.stderr, done.stderr
        assert (tmp_path / "in" / name).read_bytes() == b"<script>"
    assert "can hold secrets" in terminal("run", "sample", "give .env").stderr
    other = giver.parent / "other"
    other.mkdir()
    (other / "agent.yaml").write_text("framework: python\nentry: agent:run\n", encoding="utf-8")
    (other / "agent.py").write_text(GIVES, encoding="utf-8")
    with open(giver / "agent.yaml", "a", encoding="utf-8") as f:
        f.write("agents: [other]\n")
    assert terminal("run", "sample", "asks what", "--file", "a.csv").stdout.strip() == "a.csv text/csv 3"
    done = terminal("run", "sample", "asks temp")
    assert "also gets these files: page.html" in done.stdout and (tmp_path / "in" / "page-3.html").read_bytes() == b"<script>"
    assert "There is no file b.csv" in terminal("run", "sample", "hi", "--file", "b.csv").stderr

    dock = server({"DOCK_EDIT": "1"})
    env |= {"DOCK_URL": dock.url, "DOCK_TOKEN": TOKEN}
    assert terminal("send", "sample", "hi", "--file", "a.csv").stdout.strip() == "a.csv text/csv 3"
    assert "/attachments/" in terminal("send", "sample", "temp").stderr


def tried(dock, **what) -> list[dict]:
    assert dock.http.post("/agents/sample/trial", json=what).status_code == 200
    return wait_until(lambda: (job := dock.http.get("/agents/sample/trial").json()["trial"]) and not job["running"] and job, 30)["results"]


def test_files_in_tests_and_tries(server, giver, tmp_path):
    other = tmp_path / "agents/other"
    other.mkdir()
    (other / "agent.yaml").write_text("framework: python\nentry: agent:run\n", encoding="utf-8")
    (other / "agent.py").write_text(GIVES, encoding="utf-8")
    with open(giver / "agent.yaml", "a", encoding="utf-8") as f:
        f.write("agents: [other]\n")
    dock = server({"DOCK_EDIT": "1"})
    dock.send("sample", "c", "look", files={"a.csv": b"1,2", ".env": b"x"})
    run = dock.http.get("/agents/sample/runs").json()["runs"][0]["id"]
    [again] = tried(dock, run=run)
    assert again["output"] == "a.csv text/csv 3 .env text/plain 1"

    # Kept with their files, which are no part of the agent's code.
    kept = dock.http.post("/agents/sample/tests", json={"run": run, "has": ["a.csv"]}).json()["tests"]
    assert kept[0]["files"] == ["test-files/a.csv", "test-files/file"] and (giver / "test-files/a.csv").read_bytes() == b"1,2"
    dock.send("sample", "c", "look twice", files={"a.csv": b"1,2,3", "code.py": b"x = 1"})
    run = dock.http.get("/agents/sample/runs").json()["runs"][0]["id"]
    kept = dock.http.post("/agents/sample/tests", json={"run": run}).json()["tests"]
    assert kept[1]["files"] == ["test-files/a-2.csv", "test-files/code.py"]
    assert len(dock.http.get("/agents/sample/versions").json()["versions"]) == 1
    for message, has in (("give agent.py", ["given"]), ("temp", []), ("asks temp", ["page.html"])):
        assert dock.http.post("/agents/sample/tests", json={"message": message, "has": has}).status_code == 200
    assert dock.http.post("/agents/sample/tests", json={"message": "asks what", "files": ["test-files/a.csv"], "has": ["a.csv text/csv 3"]}).status_code == 200
    assert dock.http.post("/agents/sample/tests", json={"message": "x", "files": ["../other/agent.py"]}).status_code == 403
    assert dock.http.post("/agents/sample/tests", json={"message": "x", "files": ["nothing.txt"]}).status_code == 200
    *good, missing = tried(dock, tests=True)
    assert all(one["passed"] for one in good), good
    assert "There is no file nothing.txt" in missing["why"]

    # What it gave can be seen as long as this is the latest try.
    for one, (name, content) in zip(good[2:5], (("agent.py", GIVES.encode()), ("page.html", b"<script>"), ("page.html", b"<script>"))):
        [file] = one["given"]
        answer = dock.http.get(f"/agents/sample/trial/attachments/{file['run']}/{file['id']}")
        assert (file["name"], answer.content.replace(b"\r\n", b"\n")) == (name, content) and answer.headers["content-disposition"].startswith("attachment")
    assert dock.http.get(f"/agents/sample/trial/attachments/{file['run']}/x").status_code == 404


def test_a_file_is_added_to_a_test(server, giver):
    dock = server({"DOCK_EDIT": "1", "DOCK_FILE_MB": "4"})
    sent = lambda name, data: {"name": name, "data": base64.b64encode(data).decode()}  # noqa: E731
    big = b"a,b\n" * 1_000_000  # with it the request is larger than other changes may be
    save = lambda files, version=None: dock.http.put("/agents/sample/tests", json={"tests": [{"message": "what", "files": files, "has": ["a.csv"]}], "version": version})  # noqa: E731
    kept = save([sent("a.csv", big)]).json()
    assert kept["tests"][0]["files"] == ["test-files/a.csv"] and (giver / "test-files/a.csv").read_bytes() == big
    assert save([sent("b.csv", b"1")]).status_code == 409 and not (giver / "test-files/b.csv").exists()
    kept = save(["test-files/a.csv", sent("b.csv", b"1")], kept["version"]).json()
    assert kept["tests"][0]["files"] == ["test-files/a.csv", "test-files/b.csv"]
    too_big = save([sent("c.csv", b"x" * 5_000_000)], kept["version"])
    assert too_big.status_code == 400 and "c.csv is too large" in too_big.json()["error"]
    assert save([{"name": "d.csv", "data": "%%"}], kept["version"]).status_code == 400
