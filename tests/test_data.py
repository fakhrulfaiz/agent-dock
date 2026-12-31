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
