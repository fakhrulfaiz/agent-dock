"""What an agent answers from: seen in its code, loaded by its own command, with the files a person adds."""

import base64
import time

from helpers import reply_of, write_agent

ECHO = """
from langgraph.graph import END, START, MessagesState, StateGraph

builder = StateGraph(MessagesState)
builder.add_node("work", lambda state: {"messages": [("ai", "done")]})
builder.add_edge(START, "work")
builder.add_edge("work", END)
"""

LOAD = """
import os, pathlib
folder = pathlib.Path(os.environ["DOCK_DATA"])
texts = [one.read_text() for one in sorted(folder.iterdir())]
if not texts:
    raise SystemExit("Nothing to load")
pathlib.Path("notes.db").write_text("".join(texts))
print(f"{len(texts)} files")
"""


def until_loaded(http):
    for _ in range(100):
        found = http.get("/agents/talk/data").json()
        if found["job"]["state"] != "loading":
            return found
        time.sleep(0.2)
    raise AssertionError("It did not end")


def test_data_is_loaded_from_files_that_were_added(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "talk", ECHO + "\n# import chromadb\nSTORE = 'MilvusClient'\n", extra="data:\n  about: My notes\n  load: python load.py\n  files: true\n")
    (folder / "load.py").write_text(LOAD)
    http = server({"DOCK_EDIT": "1"}).http
    seen = http.get("/agents/talk/data").json()
    assert (seen["stores"], seen["about"], seen["last"], seen["kept"]) == (["Milvus"], "My notes", None, [])

    assert http.request("POST", "/agents/talk/data", json={}).status_code == 200
    failed = until_loaded(http)
    assert failed["job"]["state"] == "failed" and "Nothing to load" in failed["job"]["problem"] and failed["last"] is None

    send = lambda name, text: http.request("POST", "/agents/talk/data/files", json={"name": name, "data": base64.b64encode(text.encode()).decode()})  # noqa: E731
    assert send("../out.txt", "x").status_code == 400
    assert send("a.txt", "tea").json()["files"] == [{"name": "a.txt", "size": 3}]
    http.request("POST", "/agents/talk/data", json={})
    done = until_loaded(http)
    assert done["job"]["state"] == "done" and done["last"]["said"] == "1 files" and [one["name"] for one in done["kept"]] == ["notes.db"]
    assert http.request("DELETE", "/agents/talk/data/files", json={"name": "a.txt"}).json()["files"] == []


def test_an_agent_without_data(server, tmp_path):
    write_agent(tmp_path / "agents", "talk", ECHO)
    http = server({"DOCK_EDIT": "1"}).http
    assert http.request("POST", "/agents/talk/data", json={}).status_code == 400


MEMORY_GRAPH = """
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.runtime import Runtime

async def work(state: MessagesState, runtime: Runtime):
    text = state["messages"][-1].content
    if text.startswith("save "):
        key, _, val = text[5:].partition("=")
        await runtime.store.aput(("user", "notes"), key.strip(), {"text": val.strip()})
        return {"messages": [("ai", f"saved {key.strip()}")]}
    found = await runtime.store.asearch(("user", "notes"))
    return {"messages": [("ai", ", ".join(f"{one.key}:{one.value['text']}" for one in sorted(found, key=lambda item: item.key)))]}

builder = StateGraph(MessagesState)
builder.add_node("work", work)
builder.add_edge(START, "work")
builder.add_edge("work", END)
"""


def test_langgraph_store_persists_and_shows_in_data(server, tmp_path):
    write_agent(tmp_path / "agents", "mem", MEMORY_GRAPH)
    dock = server({"DOCK_EDIT": "1"})
    assert dock.http.get("/agents/mem/inside").json()["data"] is True

    assert reply_of(dock.send("mem", "c1", "save drink=tea")) == "saved drink"
    assert reply_of(dock.send("mem", "c1", "save food=cake")) == "saved food"
    # A second conversation reads what the first stored.
    assert reply_of(dock.send("mem", "c2", "list")) == "drink:tea, food:cake"

    seen = dock.http.get("/agents/mem/data").json()
    assert seen["has_store"] is True
    assert {(one["namespace"], one["key"], one["value"]["text"]) for one in seen["memory"]} == {
        ("user.notes", "drink", "tea"),
        ("user.notes", "food", "cake"),
    }

    # Remove one item, then clear all.
    after = dock.http.request("DELETE", "/agents/mem/data/memory", json={"namespace": "user.notes", "key": "drink"}).json()
    assert [one["key"] for one in after["memory"]] == ["food"]
    assert reply_of(dock.send("mem", "c3", "list")) == "food:cake"

    cleared = dock.http.request("DELETE", "/agents/mem/data/memory", json={}).json()
    assert cleared["memory"] == []
    assert reply_of(dock.send("mem", "c4", "list")) == ""


def test_python_context_memory_add_edit_crewai_and_harness(server, tmp_path):
    import sqlite3
    from samples import write_python

    folder = write_python(tmp_path / "agents")
    (folder / "agent.yaml").write_text("name: Sample\nframework: python\nentry: agent:run\nmemory: true\n", encoding="utf-8")
    (folder / "agent.py").write_text(
        "def run(message, context):\n"
        "    if message.startswith('set '):\n"
        "        k, _, v = message[4:].partition('=')\n"
        "        context.memory.set(k.strip(), v.strip())\n"
        "        return 'ok'\n"
        "    return str(context.memory.get(message.strip()))\n",
        encoding="utf-8",
    )
    dock = server({"DOCK_EDIT": "1"})
    assert dock.http.get("/agents/sample/inside").json()["memory"] is True
    assert reply_of(dock.send("sample", "c1", "set lang=ms")) == "ok"
    assert reply_of(dock.send("sample", "c2", "lang")) == "ms"

    # Add and edit via PUT /data/memory (plain text and JSON).
    added = dock.http.put("/agents/sample/data/memory", json={"namespace": "default", "key": "prefs", "value": '{"theme": "dark"}'}).json()
    by_key = {one["key"]: one for one in added["memory"]}
    assert by_key["lang"]["value"] == "ms" and by_key["prefs"]["value"] == {"theme": "dark"}
    edited = dock.http.put("/agents/sample/data/memory", json={"namespace": "default", "key": "lang", "value": "en"}).json()
    assert next(one for one in edited["memory"] if one["key"] == "lang")["value"] == "en"
    assert reply_of(dock.send("sample", "c3", "lang")) == "en"

    # CrewAI native SQLite storage in CREWAI_STORAGE_DIR shows up and supports per-item delete.
    crew_db = tmp_path / "state/sample.crewai/long_term_memory_storage.db"
    crew_db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(crew_db)
    conn.execute("CREATE TABLE ltm (task_description TEXT, score REAL)")
    conn.execute("INSERT INTO ltm VALUES ('summarize', 9.5)")
    conn.commit()
    conn.close()
    seen = dock.http.get("/agents/sample/data").json()
    crew_items = [one for one in seen["memory"] if one.get("source") == "crewai"]
    assert len(crew_items) == 1 and crew_items[0]["value"]["task_description"] == "summarize"
    after = dock.http.request("DELETE", "/agents/sample/data/memory", json={"source": "crewai", "namespace": crew_items[0]["namespace"], "key": crew_items[0]["key"]}).json()
    assert not [one for one in after["memory"] if one.get("source") == "crewai"]

    # Deep Agents harness MEMORY.md is surfaced and editable in Data -> Memory.
    harness = tmp_path / "agents/h"
    (harness / "memory").mkdir(parents=True)
    (harness / "agent.yaml").write_text("name: H\nframework: deepagents\nentry: harness:agent\n", encoding="utf-8")
    (harness / "memory/MEMORY.md").write_text("- likes concise replies\n", encoding="utf-8")
    h_data = dock.http.get("/agents/h/data").json()
    assert any(one["source"] == "harness" and "concise" in one["value"] for one in h_data["memory"])
    dock.http.put("/agents/h/data/memory", json={"source": "harness", "namespace": "harness", "key": "MEMORY.md", "value": "- updated\n"}).raise_for_status()
    assert (harness / "memory/MEMORY.md").read_text(encoding="utf-8") == "- updated\n"
