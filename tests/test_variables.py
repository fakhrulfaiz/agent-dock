"""The variables of an agent on the page: values for one agent, what is shown of them, and an agent that cannot load for want of them."""

from helpers import reply_of, said, write_agent

CODE = """
    import os
    from typing import TypedDict
    from langgraph.graph import END, START, StateGraph

    PORT = int(os.getenv("POSTGRES_PORT"))  # read at import, like many settings of web apps
    HOST = os.environ["POSTGRES_HOST"]

    class State(TypedDict):
        text: str

    def work(state):
        return {"text": f"{os.environ['POSTGRES_HOST']}:{PORT} {os.environ.get('DB_PASSWORD')} {os.environ.get('SHOP_REGION')}"}

    builder = StateGraph(State)
    builder.add_node("work", work)
    builder.add_edge(START, "work")
    builder.add_edge("work", END)
"""
ENV = "env: [POSTGRES_HOST, POSTGRES_PORT, DB_PASSWORD]\n"


def test_values_are_for_one_agent_and_secrets_stay(server, tmp_path):
    write_agent(tmp_path / "agents", "one", CODE, ENV)
    write_agent(tmp_path / "agents", "two", CODE, ENV)
    dock = server({"DOCK_EDIT": "1"})
    # The port is read as a number while loading, so a stand-in must be one: the picture loads without any value.
    assert dock.http.get("/agents/one/inside").json()["ok"]
    for name, value in (("POSTGRES_HOST", "db.local"), ("POSTGRES_PORT", "5432"), ("DB_PASSWORD", "very-hidden")):
        assert dock.http.put(f"/agents/one/variables/{name}", json={"value": value}).status_code == 200
    assert reply_of(dock.send("one", "c", "go")) == "db.local:5432 very-hidden None"
    assert said(dock.send("two", "c", "go")) == "Two needs POSTGRES_HOST, POSTGRES_PORT, DB_PASSWORD"
    listed = dock.http.get("/agents/one/variables")
    assert "very-hidden" not in listed.text and "very-hidden" not in dock.http.get("/keys").text
    found = {one["name"]: (one["from"], one["value"]) for one in listed.json()["variables"]}
    assert found == {"POSTGRES_HOST": ("agent", "db.local"), "POSTGRES_PORT": ("agent", "5432"), "DB_PASSWORD": ("agent", None)}
    assert listed.json()["suggested"] == ["SHOP_REGION"]  # read by the code, not in env
    assert dock.http.put("/agents/one/variables/SHOP_REGION", json={"value": "eu"}).status_code == 404
    assert dock.http.request("DELETE", "/agents/one/variables/DB_PASSWORD", json={}).status_code == 200
    assert dock.http.get("/agents/one/inside?about=1").json()["missing"] == ["DB_PASSWORD"]


def test_without_values_it_says_which(server, tmp_path):
    write_agent(tmp_path / "agents", "one", 'import os\nraise ValueError(f"cannot use {os.environ[\'DB_PASSWORD\']}")\n', ENV)
    dock = server({"DOCK_EDIT": "1"})
    found = dock.http.get("/agents/one/inside").json()
    assert found["problem"] == "Needs values: POSTGRES_HOST, POSTGRES_PORT, DB_PASSWORD" and found["needs"][0] == "POSTGRES_HOST"
    assert "cannot use" in found["detail"]


def test_an_install_that_fails_says_why_and_settings_stay(server, tmp_path):
    folder = write_agent(tmp_path / "agents", "one", CODE, ENV)
    (folder / "pyproject.toml").write_text(
        '[project]\nname = "one"\nversion = "0.1.0"\nrequires-python = ">=3.12,<3.13"\ndependencies = ["gone @ file:///no/such/gone"]\n[tool.uv]\npackage = false\n', encoding="utf-8")
    dock = server({"DOCK_EDIT": "1"})
    assert dock.http.get("/agents/one/inside?about=1").json()["env"][0]["name"] == "POSTGRES_HOST"
    found = dock.http.get("/agents/one/inside").json()
    assert not found["ok"] and "needs" not in found
    assert "Could not install the packages of One: " in found["problem"] and "gone" in found["problem"]


def test_the_reason_uv_gives():
    from dock.process import why_not_installed

    said = "error: Failed to build `psycopg2==2.9.10`\n  cause: The build backend returned an error\n  cause: Call to `b.build_wheel` failed (exit status: 1)\n\n         [stderr]\n         Error: pg_config executable not found.\n\nhint: see https://me:secret@index.example/x\n"
    assert why_not_installed(said) == "Failed to build `psycopg2==2.9.10`: Error: pg_config executable not found."
    old = "  \u00d7 No solution found when resolving dependencies:\n  \u2570\u2500\u25b6 Because there is no version of x==9 and your project depends on x==9, we can conclude that\n      your project's requirements are unsatisfiable.\n"
    assert why_not_installed(old).endswith("we can conclude that your project's requirements are unsatisfiable.")
