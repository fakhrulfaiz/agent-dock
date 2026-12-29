"""Files that an agent's code writes into its folder: kept with the run, and only for the owner."""

from helpers import reply_of, write_agent
from test_connect import TALK

CODE = TALK.replace("def work(state):", """def work(state):
    from pathlib import Path
    Path("out").mkdir(exist_ok=True)
    for name in ("out/report.md", "out/run.log", "shop.db"):
        Path(name).write_text(state["text"])""")


def files(dock, run):
    return dock.http.get(f"/agents/one/runs/{run['id']}").json()["files"]


def test_each_run_keeps_what_its_code_wrote(server, tmp_path):
    write_agent(tmp_path / "agents", "one", CODE)
    dock = server({"DOCK_EDIT": "1"})
    app = {"Authorization": f"Bearer {dock.http.post('/apps', json={'name': 'shop', 'agents': ['one']}).json()['token']}"}
    for text in ("tea", "milk"):
        assert text in reply_of(dock.send("one", "c", text))
    milk, tea = dock.http.get("/agents/one/runs").json()["runs"][:2]
    for run, text in ((tea, "tea"), (milk, "milk")):
        [file] = files(dock, run)
        assert (file["name"], file["by"], file["size"]) == ("out/report.md", "code", len(text)), file
        assert dock.http.get(f"/agents/one/attachments/{run['id']}/{file['id']}").text == text
    # An app is told nothing of it, and does not get it.
    answer = dock.http.post("/agents/one/invoke", json={"conversation": "x", "input": "soup"}, headers=app)
    assert answer.status_code == 200 and "report.md" not in answer.text and "files" not in answer.json(), answer.text
    run = dock.http.get("/agents/one/runs").json()["runs"][0]
    [file] = files(dock, run)
    assert dock.http.get(f"/agents/one/attachments/{run['id']}/{file['id']}", headers=app).status_code == 404


def test_nothing_is_kept_of_an_agent_that_records_nothing(server, tmp_path):
    write_agent(tmp_path / "agents", "one", CODE, "record: false\n")
    dock = server({"DOCK_EDIT": "1"})
    dock.send("one", "c", "tea")
    [run] = dock.http.get("/agents/one/runs").json()["runs"]
    assert files(dock, run) == []
