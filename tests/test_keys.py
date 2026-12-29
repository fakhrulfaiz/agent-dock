"""Keys set on the page: used at once, kept over a restart, and never told."""

import json
import sys
from pathlib import Path

from fake_provider import KEY, Provider
from helpers import reply_of, said, state_of

CODE = """
import os
def run(message, context):
    if message == "tool":
        return context.use("shop_order", what="tea", count=1)
    return os.environ["SHOP_API_KEY"][::-1]
"""


def write(agents: Path) -> None:
    folder = agents / "shop"
    folder.mkdir(parents=True)
    server = json.dumps([sys.executable, str(Path(__file__).with_name("mcp_server.py")), "stdio"])
    (folder / "agent.yaml").write_text(
        f"name: Shop\nframework: python\nentry: agent:run\nenv: [SHOP_API_KEY]\nmcp:\n  shop: {{command: {server}, env: [SHOP_KEY], tools: [order]}}\n", encoding="utf-8")
    (folder / "agent.py").write_text(CODE, encoding="utf-8")


def test_a_key_works_at_once_and_is_never_shown(server, tmp_path):
    write(tmp_path / "agents")
    dock = server({"DOCK_EDIT": "1"})
    put = lambda name, value: dock.http.put(f"/keys/{name}", json={"value": value})
    assert said(dock.send("shop", "c", "hi")) == "Shop needs SHOP_API_KEY, SHOP_KEY"
    assert dock.http.get("/agents/shop/inside").json()["missing"] == ["SHOP_API_KEY", "SHOP_KEY"]
    assert put("SHOP_API_KEY", " first-secret\n").status_code == put("SHOP_KEY", "second-secret").status_code == 200
    assert reply_of(dock.send("shop", "c", "hi")) == "terces-tsrif"
    assert reply_of(dock.send("shop", "c", "tool")).startswith("ordered 1 tea with a key")  # its MCP server has one too
    put("SHOP_API_KEY", "other-secret")
    assert reply_of(dock.send("shop", "c", "hi")) == "terces-rehto"

    listed = dock.http.get("/keys")
    assert [(k["name"], k["from"], k["agents"][0]["id"]) for k in listed.json()["keys"]] == [("SHOP_API_KEY", "page", "shop"), ("SHOP_KEY", "page", "shop")]
    for bad in ("PATH", "DOCK_TOKEN", "a-b"):
        assert put(bad, "x").status_code == 400
    assert put("SHOP_KEY", " ").status_code == 400
    dock.stop()
    kept = [p.read_bytes() for p in (tmp_path / "state").rglob("*") if p.is_file() and "sqlite" not in p.name] + [(tmp_path / "server.log").read_bytes(), listed.content]
    assert not any(b"-secret" in one for one in kept)

    dock = server({"DOCK_EDIT": "1", "SHOP_API_KEY": "from-the-start"})
    assert reply_of(dock.send("shop", "c", "hi")) == "terces-rehto"  # the page comes first
    assert dock.http.request("DELETE", "/keys/SHOP_API_KEY", json={}).status_code == 200
    assert reply_of(dock.send("shop", "c", "hi")) == "trats-eht-morf"
    dock.stop()

    dock = server({})
    assert dock.http.put("/keys/SHOP_KEY", json={"value": "x"}).status_code == 403


def test_with_another_token_the_keys_stay_closed(tmp_path):
    from dock.keys import FILE, Keys

    keys = Keys()
    keys.open(tmp_path, "a" * 40)
    keys.put("ONE_KEY", "secret")
    again = Keys()
    again.open(tmp_path, "a" * 40)
    assert again.value("ONE_KEY") == "secret" and not again.locked
    other = Keys()
    other.open(tmp_path, "b" * 40)
    assert other.value("ONE_KEY") is None and other.locked
    other.put("TWO_KEY", "second")
    assert not other.locked and len(list(tmp_path.glob(".keys-*.json"))) == 1  # the closed ones are kept aside
    (tmp_path / FILE).write_text("[]", encoding="utf-8")
    other.open(tmp_path, "b" * 40)
    assert other.locked and other.saved == {}


def test_agents_with_a_key_of_their_own(server, tmp_path):
    for name in ("shop", "work"):
        folder = tmp_path / "agents" / name
        folder.mkdir(parents=True)
        (folder / "agent.yaml").write_text(f"name: {name}\nframework: python\nentry: agent:run\nenv: [SHOP_API_KEY]\n", encoding="utf-8")
        (folder / "agent.py").write_text(CODE, encoding="utf-8")
    dock = server({"DOCK_EDIT": "1", "SHOP_API_KEY": "one"})
    choose = lambda env: dock.http.put("/agents/work/settings", json={"version": dock.http.get("/agents/work/files/agent.yaml").json()["version"], "values": {"env": env}})
    assert reply_of(dock.send("work", "c", "hi")) == "eno"
    assert choose(["SHOP_API_KEY=SHOP_API_KEY_WORK"]).status_code == 200
    assert said(dock.send("work", "c", "hi")) == "work needs SHOP_API_KEY_WORK"
    dock.http.put("/keys/SHOP_API_KEY_WORK", json={"value": "two"})
    assert (reply_of(dock.send("work", "c", "hi")), reply_of(dock.send("shop", "c", "hi"))) == ("owt", "eno")
    assert dock.http.get("/agents/work/inside").json()["env"] == [{"name": "SHOP_API_KEY", "key": "SHOP_API_KEY_WORK", "set": True}]
    assert {k["name"]: [(a["id"], a["for"]) for a in k["agents"]] for k in dock.http.get("/keys").json()["keys"]} == {
        "SHOP_API_KEY": [("shop", ["SHOP_API_KEY"])], "SHOP_API_KEY_WORK": [("work", ["SHOP_API_KEY"])]}
    choose(["SHOP_API_KEY=DOCK_TOKEN"])
    assert "cannot be listed in env" in {a["id"]: a for a in dock.http.get("/agents").json()["agents"]}["work"]["problem"]


def test_a_key_can_be_added_and_tried(server, tmp_path):
    """Before an agent asks for it. Trying it asks its provider only for the list of models."""
    provider = Provider()
    dock = server({"DOCK_EDIT": "1", "DOCK_DEEPSEEK_URL": provider.url})
    makers = {m["id"]: m for m in dock.http.get("/keys").json()["makers"]}
    assert makers["deepseek"]["variable"] == "DEEPSEEK_API_KEY" and makers["anthropic"]["page"].startswith("https://")
    assert makers["firecrawl"]["variable"] == "FIRECRAWL_API_KEY"
    attempt = lambda name: dock.http.post(f"/keys/{name}/try", json={}).json()
    for name, value, works in (("DEEPSEEK_API_KEY", "wrong", False), ("DEEPSEEK_API_KEY_WORK", KEY, True)):
        assert dock.http.put(f"/keys/{name}", json={"value": value}).status_code == 200
        assert attempt(name)["works"] is works
    listed = dock.http.get("/keys")
    assert [(k["name"], k["maker"], k["agents"]) for k in listed.json()["keys"]] == [("DEEPSEEK_API_KEY", "deepseek", []), ("DEEPSEEK_API_KEY_WORK", "deepseek", [])]
    assert KEY not in listed.text + dock.log() and [one["path"] for one in provider.asked] == ["/models", "/models"]
    dock.http.put("/keys/SHOP_KEY", json={"value": "x"})
    assert attempt("SHOP_KEY") == {"error": "agent-dock does not know who made this key, so it cannot try it"}
    assert attempt("NO_KEY") == {"error": "This key is not set"}
    provider.close()
    assert attempt("DEEPSEEK_API_KEY")["works"] is None


def test_an_agent_uses_the_key_of_another(server, tmp_path):
    for name in ("shop", "work", "third"):
        folder = tmp_path / "agents" / name
        folder.mkdir(parents=True)
        (folder / "agent.yaml").write_text(f"name: {name}\nframework: python\nentry: agent:run\nenv: [SHOP_API_KEY, NEXT_PUBLIC_SHOP_API_KEY]\noptional: [NEXT_PUBLIC_SHOP_API_KEY]\n", encoding="utf-8")
        (folder / "agent.py").write_text(CODE, encoding="utf-8")
    dock = server({"DOCK_EDIT": "1"})
    put = lambda agent, body, name="SHOP_API_KEY": dock.http.put(f"/agents/{agent}/variables/{name}", json=body)
    same = lambda agent, name="SHOP_API_KEY": {"same_as": {"agent": agent, "name": name}}
    assert put("work", same("shop")).status_code == 404  # it has no value yet
    put("shop", {"value": "one"})
    assert put("work", same("shop")).status_code == 200 and put("third", same("work")).status_code == 200
    assert reply_of(dock.send("work", "c", "hi")) == "eno"
    put("shop", {"value": "two"})
    assert (reply_of(dock.send("work", "c", "hi")), reply_of(dock.send("third", "c", "hi"))) == ("owt", "owt")
    [seen] = dock.http.get("/keys").json()["own"]
    assert (seen["agent"]["id"], [one["id"] for one in seen["users"]]) == ("shop", ["work", "third"])
    assert [(one["id"], [v["name"] for v in one["variables"]]) for one in dock.http.get("/keys").json()["by_agent"]] == [(name, ["SHOP_API_KEY"]) for name in ("shop", "third", "work")]
    assert dock.http.get("/agents/work/variables").json()["variables"][0]["same_as"] == {"agent": "shop", "name": "SHOP_API_KEY"}
    assert put("shop", same("third")).status_code == 400  # not in a circle
    assert put("work", same("", "DOCK_TOKEN")).status_code == 400
    assert put("work", same("shop"), "NEXT_PUBLIC_SHOP_API_KEY").status_code == 200
    dock.http.put("/keys/OTHER_API_KEY", json={"value": "three"})
    assert put("work", same("", "OTHER_API_KEY"), "NEXT_PUBLIC_SHOP_API_KEY").status_code == 400  # everybody could read it
    assert dock.http.request("DELETE", "/agents/shop/variables/SHOP_API_KEY", json={}).status_code == 409
    assert put("third", {"value": "own"}).status_code == 200
    assert dock.http.request("DELETE", "/agents/shop", json={"confirm": "shop"}).status_code == 200
    assert (reply_of(dock.send("work", "c", "hi")), reply_of(dock.send("third", "c", "hi"))) == ("owt", "nwo")  # it keeps what it used
