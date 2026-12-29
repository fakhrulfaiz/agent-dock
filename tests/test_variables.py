"""The variables of an agent on the page: values for one agent, what is shown of them, and an agent that cannot load for want of them."""

import pytest

from dock.variables import read_values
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


def test_plain_values_come_from_the_file_or_the_code(server, tmp_path):
    code = CODE.replace("os.environ.get('SHOP_REGION')", "os.getenv('SHOP_REGION', 'asia')")
    env = "env: [POSTGRES_HOST, DB_PASSWORD, SHOP_REGION, OLD_KEY]\nvalues: {POSTGRES_HOST: db.local, POSTGRES_PORT: 5432}\noptional: [OLD_KEY]\n"
    folder = write_agent(tmp_path / "agents", "one", code, env)
    dock = server({"DOCK_EDIT": "1"})
    found = {one["name"]: one for one in dock.http.get("/agents/one/variables").json()["variables"]}
    assert {name: (one["from"], one["value"], one["secret"]) for name, one in found.items()} == {
        "POSTGRES_HOST": ("file", "db.local", False), "DB_PASSWORD": (None, None, True), "SHOP_REGION": ("code", None, False),
        "OLD_KEY": ("code", None, True), "POSTGRES_PORT": ("file", "5432", False)}
    assert found["SHOP_REGION"]["default"] == "asia"
    assert dock.http.get("/agents/one/inside?about=1").json()["missing"] == ["DB_PASSWORD"]
    dock.http.put("/agents/one/variables/DB_PASSWORD", json={"value": "very-hidden"})
    assert reply_of(dock.send("one", "c", "go")) == "db.local:5432 very-hidden asia"
    dock.http.put("/agents/one/variables/POSTGRES_HOST", json={"value": "mine.local"})  # what a person typed counts first
    assert reply_of(dock.send("one", "d", "go")).startswith("mine.local:")
    (folder / "agent.yaml").write_text("entry: graph:builder\nvalues: {SHOP_KEY: abc}\n", encoding="utf-8")
    assert "looks like a secret" in str(dock.http.get("/agents/one/inside?about=1").json())


def test_what_code_can_do_without():
    from dock.variables import defaults_in, is_secret

    code = "A = 'x'\nos.getenv('ONE', A)\nos.environ.get('TWO') or pick()\nos.environ['THREE']\nos.getenv('FOUR')\nos.getenv('ONE_MORE', '')\nos.getenv('THREE', 'y')\nos.environ['FIVE'] = '1'\n"
    assert defaults_in(code) == {"ONE": "x", "TWO": "", "THREE": None, "FOUR": None, "ONE_MORE": None}
    assert [is_secret(name) for name in ("LLM_PROVIDER", "LLM_MODEL", "OPENAI_BASE_URL", "MAX_TOKENS", "DATABASE_URL", "GROQ_API_KEY")] == [False] * 4 + [True] * 2


def test_without_values_it_says_which(server, tmp_path):
    write_agent(tmp_path / "agents", "one", 'import os\nraise ValueError(f"cannot use {os.environ[\'DB_PASSWORD\']}")\n', ENV)
    dock = server({"DOCK_EDIT": "1"})
    found = dock.http.get("/agents/one/inside").json()
    assert found["problem"] == "Needs values: POSTGRES_HOST, POSTGRES_PORT, DB_PASSWORD" and found["needs"][0] == "POSTGRES_HOST"
    assert "cannot use" in found["detail"]


@pytest.mark.parametrize("code, broken", [
    ("import nothing_like_this\n", True), ("builder = 3\n", True), ("open('no/such.txt')\n", True), ("import asyncio\nasyncio.run(asyncio.sleep(0))\n", True),
    ("import os\nopen(os.environ['DB_PASSWORD'])\n", False), ("raise RuntimeError('401')\n", False),
])
def test_what_no_value_can_repair_is_not_blamed_on_values(server, tmp_path, code, broken):
    write_agent(tmp_path / "agents", "one", code, ENV)
    found = server({"DOCK_EDIT": "1"}).http.get("/agents/one/inside").json()
    assert not found["ok"] and ("needs" not in found) == broken, found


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


@pytest.mark.parametrize("name, value, plain", [
    ("CRAWL_API_URL", "https://crawl.example/api", True), ("SHOP_URI", "http://localhost:3000", True),
    ("CRAWL_API_URL", "https://me:pw@crawl.example/api", False), ("CRAWL_API_URL", "https://crawl.example/api?key=1", False), ("DATABASE_URL", "postgresql://app@db/app", False),
    ("NODE_URL", "https://node.example/0123456789abcdef01234567", False), ("CHAT_WEBHOOK_URL", "https://chat.example/a", False), ("CRAWL_API_KEY", "https://crawl.example", False)])
def test_a_plain_address_may_be_in_values(name, value, plain):
    if plain:
        assert read_values({name: value}) == {name: value}
    else:
        with pytest.raises(ValueError, match="looks like a secret"):
            read_values({name: value})
