"""The web app of an agent under its own address: who comes in, what its links become, and what it never gets to see."""

import asyncio
import json
import sys
import textwrap
from types import SimpleNamespace

import httpx
import pytest

from dock import knowledge
from dock.front import cookies_of, under
from helpers import SLOW, fetch, visitor, wait_until, write_agent

CODE = '''
from typing import TypedDict
from langgraph.graph import END, START, StateGraph

class State(TypedDict):
    text: str

builder = StateGraph(State)
builder.add_node("work", lambda state: {"text": "heard"})
builder.add_edge(START, "work")
builder.add_edge("work", END)
'''
SITE = '''
import http.server, json, os

class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/old":
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/login/?next=/")
        elif self.path == "/none":
            self.send_response(404)
        else:
            self.send_response(200)
        self.send_header("Set-Cookie", "session=abc; HttpOnly; Path=/; Domain=example.com")
        self.send_header("Set-Cookie", "csrftoken=xyz; Path=/")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Strict-Transport-Security", "max-age=9")
        self.send_header("Content-Type", "text/html" if os.environ.get("PAGES", "1") == "1" else "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"path": self.path, **{k.lower(): v for k, v in self.headers.items()}}).encode())
    def do_POST(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.rfile.read(int(self.headers["Content-Length"])))

http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), Page).serve_forever()
'''
WS = '''
import asyncio, os, websockets.asyncio.server as server
async def talk(one):
    async for said in one:
        await one.send(f"{one.request.path} {one.request.headers.get('Cookie')} {said}")
async def main():
    async with server.serve(talk, "127.0.0.1", int(os.environ["PORT"])) as here:
        await here.serve_forever()
asyncio.run(main())
'''


@pytest.fixture
def shop(server, tmp_path):
    def make(code=SITE, name="shop"):
        folder = write_agent(tmp_path / "agents", name, textwrap.dedent(CODE), f"serve:\n  command: ['{sys.executable.replace(chr(92), '/')}', site.py]\n")
        (folder / "site.py").write_text(code, encoding="utf-8")
        return folder

    make()
    make(name="other")
    dock = server({"DOCK_EDIT": "1"})
    dock.make = make
    return dock


def go(dock, name="shop"):
    dock.http.post(f"/agents/{name}/server", json={}).raise_for_status()
    return wait_until(lambda: (now := dock.http.get(f"/agents/{name}/server").json())["state"] == "running" and now, 30)


def opened(dock, name="shop"):
    return dock.http.post(f"/agents/{name}/server/open", json={}, headers={"Origin": dock.url}).json()["url"]


def test_a_person_comes_in_with_a_ticket_that_works_once(shop):
    found = go(shop)
    assert found["pages"] and [a["app"] for a in shop.http.get("/agents").json()["agents"]] == [None, "pages"]
    assert fetch("GET", found["address"]).status_code == 401
    ticket = opened(shop)
    assert fetch("GET", ticket.replace("/shop/", "/other/")).status_code == 401
    ticket = opened(shop)
    with visitor() as person:
        page = person.get(ticket + "&tab=2")
        assert page.status_code == 200 and page.url.query == b"tab=2" and page.json()["path"] == "/?tab=2"
        assert fetch("GET", ticket).status_code == 401
        assert "frame-src http://127.0.0.1:" in shop.http.get("/").headers["content-security-policy"]
        assert f"frame-ancestors 'self' {shop.url}" in page.headers["content-security-policy"]
        assert not {"x-frame-options", "strict-transport-security"} & set(page.headers)
        assert person.post(found["address"] + "api/x", content=b"hello").text == "hello"
        go(shop, "other")
        assert person.get(found["address"].replace("/shop/", "/other/")).status_code == 401  # a door opens one app
        shop.http.request("DELETE", "/agents/shop/server", json={})
        assert person.get(found["address"]).status_code == 401


def test_what_the_app_sees_and_what_its_links_become(shop):
    found = go(shop)
    host = found["address"].split("/")[2]
    with httpx.Client(timeout=30 * SLOW) as person:
        person.get(opened(shop))
        door = person.cookies["dock_door"]
        cookie = f"dock_door={door}; agentry_session=secret; dock.shop.session=mine; dock.other.session=theirs"
        seen = fetch("GET", found["address"] + "a%2Fb?x=1&x=2", headers={"Cookie": cookie, "Origin": f"http://{host}", "Referer": f"http://{host}/shop/app/list?p=1", "X-Forwarded-For": "1.2.3.4"})
        told = seen.json()
        own = f"127.0.0.1:{found['port']}"
        assert (told["path"], told["host"], told["origin"], told["referer"]) == ("/a%2Fb?x=1&x=2", own, f"http://{own}", f"http://{own}/list?p=1")
        assert told["cookie"] == "session=mine" and "x-forwarded-for" not in told and told["x-forwarded-prefix"] == "/shop/app"
        assert "secret" not in seen.text and door not in seen.text
        assert fetch("GET", found["address"], headers={"Cookie": cookie, "Origin": "https://evil.example"}).json()["origin"] == "https://evil.example"
        moved = fetch("GET", found["address"] + "old", headers={"Cookie": cookie})
        assert moved.headers["location"] == "/shop/app/login/?next=/"
        # A link such as /static/a.css on its page.
        back = fetch("POST", f"http://{host}/api/x?y=1", headers={"Referer": found["address"] + "list"})
        assert (back.status_code, back.headers["location"]) == (307, "/shop/app/api/x?y=1")
        assert fetch("GET", f"http://{host}/api/x").status_code == 404 and fetch("GET", f"http://{host}/api/x", headers={"Referer": "http://evil.example/shop/app/"}).status_code == 404


def test_the_token_of_an_app_and_open_to_all(shop):
    found = go(shop)
    token = shop.http.post("/apps", json={"name": "bot", "agents": ["shop"]}).json()["token"]
    for headers in ({"Authorization": f"Bearer {token}"}, {"X-Dock-Token": token, "Authorization": "Basic abc"}):
        told = fetch("GET", found["address"] + "api/", headers=headers).json()
        assert told.get("authorization") == (headers["Authorization"] if len(headers) == 2 else None) and token not in json.dumps(told)
    go(shop, "other")
    assert fetch("GET", found["address"].replace("/shop/", "/other/"), headers={"X-Dock-Token": token}).status_code == 401
    assert shop.http.put("/agents/shop/server/share", json={"public": True}).json()["public"]
    assert fetch("GET", found["address"]).status_code == 200
    shop.http.put("/agents/shop/server/share", json={"public": False})
    assert fetch("GET", found["address"]).status_code == 401


def test_a_live_connection(shop):
    from websockets.exceptions import InvalidStatus
    from websockets.sync.client import connect

    (shop.root / "agents/shop/site.py").write_text(WS, encoding="utf-8")
    found = go(shop)
    address = found["address"].replace("http", "ws")
    with httpx.Client(timeout=30 * SLOW) as person:
        person.get(opened(shop))
        cookie = {"Cookie": f"dock_door={person.cookies['dock_door']}; dock.shop.a=1; agentry_session=secret"}
        origin = "http://" + found["address"].split("/")[2]
        with connect(address + "live?x=1", additional_headers=cookie, origin=origin) as one:
            one.send("hello")
            assert one.recv(timeout=10) == "/live?x=1 a=1 hello"
        for more in ({"additional_headers": cookie, "origin": "https://evil.example"}, {}):
            with pytest.raises(InvalidStatus):
                connect(address + "live", **more)


def test_the_page_of_a_service_reaches_its_database(tmp_path):
    """At the root of the address, with a cookie that only its own door gives, and only for a page of this port."""
    from starlette.requests import Request
    from starlette.websockets import WebSocket

    from dock.front import TICKET, Front

    place, reached = "a.db.7474", []
    front = Front(SimpleNamespace(state_dir=tmp_path), lambda one: 1, lambda one: None, lambda one: 7687 if one == place else None)
    front.inwards = lambda here, agent, port, root=False: reached.append((agent, port)) or []

    def enter(one: str) -> dict:
        ticket = f"{TICKET}={front.doors.ticket(one, None)}"
        request = Request({"type": "http", "method": "GET", "scheme": "http", "server": ("h", 80), "path": f"/{one}/app/", "query_string": ticket.encode(), "headers": []})
        return dict(line.split(";")[0].split("=", 1) for line in front.enter(request, one, f"/{one}/app/").headers.getlist("set-cookie"))

    def connects(cookie: str, origin: str | None) -> bool:
        reached.clear()

        async def nothing(*_): return {"type": "websocket.connect"}

        headers = [(b"host", b"h"), (b"cookie", cookie.encode()), *([(b"origin", origin.encode())] if origin else [])]
        asyncio.run(front.socket(WebSocket({"type": "websocket", "scheme": "ws", "server": ("h", 80), "path": "/", "raw_path": b"/", "query_string": b"", "headers": headers}, nothing, nothing)))
        return reached == [(place, 7687)]

    given = enter(place)
    assert set(enter("shop")) == {"dock_door"} and set(given) == {"dock_door", "dock_direct"}
    mine = f"dock_direct={given['dock_direct']}"
    assert connects(mine, "http://h")
    assert not connects(mine, "http://evil.example") and not connects(mine, None) and not connects("", "http://h") and not connects("dock_direct=x", "http://h")
    front.doors.shut("a")
    assert not connects(mine, "http://h")


def test_pages_that_are_only_files_talk_with_their_agent(shop):
    folder = shop.root / "agents/shop"
    (folder / "ui/more").mkdir(parents=True)
    (folder / "ui/index.html").write_text("<h1>Shop</h1>", encoding="utf-8")
    (folder / "ui/more/app.js").write_text("1", encoding="utf-8")
    (folder / "ui/.env").write_text("KEY=1", encoding="utf-8")
    about = (folder / "agent.yaml").read_text(encoding="utf-8")
    (folder / "agent.yaml").write_text(about[:about.index("serve:")] + "serve: {folder: ui}\n", encoding="utf-8")
    found = go(shop)
    here = {"Origin": found["address"].split("/shop")[0]}
    with visitor() as person, visitor() as another:
        assert person.get(found["address"]).status_code == 401
        assert person.get(opened(shop)).text == "<h1>Shop</h1>"
        another.get(opened(shop))
        assert person.get(found["address"] + "more/app.js").headers["content-type"].startswith("text/javascript")
        for path in (".env", "%2e%2e/agent.yaml", "..%2fagent.yaml", "none.html", "more"):
            assert person.get(found["address"] + path).status_code == 404, path
        ask = {"conversation": "c1", "input": "hello"}
        said = person.post(found["address"] + ".dock/invoke", json=ask, headers=here)
        assert said.status_code == 200, said.text
        assert another.post(found["address"] + ".dock/invoke", json=ask, headers=here).status_code == 403  # a conversation of somebody else
        assert person.post(found["address"] + ".dock/invoke", json=ask, headers={"Origin": "https://evil.example"}).status_code == 403
        assert person.post(found["address"] + ".dock/invoke", json=ask).status_code == 403
        for closed in (".dock/settings", ".dock/files", ".dock/../files"):
            assert person.get(found["address"] + closed).status_code == 404
    assert fetch("POST", found["address"] + ".dock/invoke", json=ask, headers=here).status_code == 401
    shop.http.put("/agents/shop/server/share", json={"public": True})
    assert fetch("POST", found["address"] + ".dock/invoke", json=ask, headers=here).status_code == 401  # nobody could tell whose conversation it is
    with httpx.Client(timeout=30 * SLOW) as guest, httpx.Client(timeout=30 * SLOW) as another:
        assert "default-src 'self'" in guest.get(found["address"]).headers["content-security-policy"]
        another.get(found["address"])
        ask["conversation"] = "c2"
        assert guest.post(found["address"] + ".dock/invoke", json=ask, headers=here).status_code == 200
        assert another.post(found["address"] + ".dock/invoke", json=ask, headers=here).status_code == 403


def test_it_comes_back_with_agent_dock(shop):
    go(shop)
    assert "dock_ticket" not in shop.log()
    fetch("GET", opened(shop))
    assert "dock_ticket=…" in shop.log()
    shop.stop()
    shop.start()
    wait_until(lambda: shop.http.get("/agents/shop/server").json()["state"] == "running", 30)
    assert shop.http.get("/agents/other/server").json()["state"] == "stopped"


def test_the_page_lists_every_skill(shop):
    every = shop.http.get("/skills").json()["skills"]
    assert len(every) == len(list(knowledge.SKILLS.iterdir())) and not any(one["used"] for one in every) and all(one["about"] and one["text"] for one in every)
    assert [one["id"] for one in shop.http.get("/agents/shop/skills").json()["skills"] if one["used"]] == ["", "langgraph"]


def test_cookies_and_addresses():
    assert cookies_of("a=1; HttpOnly; SameSite=None; Domain=x.org; Path=/z; Max-Age=5", "shop", False) == ["dock.shop.a=1; Path=/shop/app; Max-Age=5; SameSite=Lax; HttpOnly"]
    assert cookies_of("csrf=1; Secure", "shop", True) == ["dock.shop.csrf=1; Path=/shop/app; SameSite=Lax; Secure; HttpOnly", "csrf=1; Path=/shop/app; SameSite=Lax; Secure"]
    for given, wanted in (("/a", "/shop/app/a"), ("/shop/app/a", "/shop/app/a"), ("a", "a"), ("//x.org/a", "//x.org/a"), ("https://x.org/a", "https://x.org/a"), ("http://localhost:5/a?b", "/shop/app/a?b"), ("http://127.0.0.1:5", "/shop/app/")):
        assert under(given, "/shop/app", 5) == wanted


PAGES = '''
import http.server, os
class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            self.send_response(307)
            self.send_header("Location", f"http://127.0.0.1:{os.environ['PORT']}/login")
            self.send_header("Set-Cookie", "seen=1; Path=/")
            return self.end_headers()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        said = [self.path, self.headers.get("cookie"), os.environ.get("SHOP_API"), os.environ.get("SITE_KEY"), os.environ.get("OTHER_KEY")]
        self.wfile.write(f"<html><head><title>x</title></head>{said}</html>".encode())
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), Page).serve_forever()
'''


def test_pages_and_a_server_are_one_site(shop):
    folder, python = shop.root / "agents/shop", sys.executable.replace(chr(92), "/")
    (folder / "web").mkdir()
    (folder / "web/pages.py").write_text(PAGES, encoding="utf-8")
    about = folder / "agent.yaml"
    pages = {"folder": "web", "command": f'"{python}" pages.py', "build": [f'"{python}" -c "open(chr(98),chr(97)).write(chr(98))"'], "api": ["/api"], "env": ["SITE_KEY"], "values": {"SHOP_API": "/-api/api"}}
    text = about.read_text(encoding="utf-8")
    about.write_text(text[: text.index("serve:")] + "env: [OTHER_KEY]\noptional: [OTHER_KEY]\n" + "serve: " + json.dumps({"command": [python, "site.py"], "pages": pages}) + "\n", encoding="utf-8")
    assert "SITE_KEY" in shop.http.post("/agents/shop/server", json={}).json()["error"]
    for name in ("SITE_KEY", "OTHER_KEY"):
        shop.http.put(f"/agents/shop/variables/{name}", json={"value": f"the-{name.lower()}"}).raise_for_status()
    found = go(shop)
    root = "/".join(found["address"].split("/")[:3])
    assert fetch("GET", root + "/login").status_code == 404
    with visitor() as person:
        page = person.get(opened(shop), headers={"Accept": "text/html"})
        assert str(page.url) == root + "/login" and page.headers["cache-control"] == "no-cache"
        assert "<head><script src=\"/.dock/cookies.js\"></script>" in page.text
        assert "['/login', 'seen=1', '/-api/api', 'the-site_key', None]" in page.text  # its own cookie and variables only
        assert '"dock.shop."' in person.get(root + "/.dock/cookies.js").text
        assert person.get(root + "/api/x").json()["path"] == "/api/x" and person.get(root + "/-api/login").json()["path"] == "/login"
        assert person.get(root + "/-api/old").url.path == "/-api/login/"
        assert person.get(root + "/sw.js", headers={"Service-Worker": "script"}).status_code == 403
        assert person.get(found["address"] + "/evil.example").url.host == "127.0.0.1"
    shop.http.request("DELETE", "/agents/shop/server", json={})
    go(shop)
    assert (folder / "web/b").read_text() == "b"  # built once
    shop.http.put("/agents/shop/server/share", json={"public": True})
    with visitor() as anybody:
        assert anybody.get(found["address"]).url.path == "/login"
        shop.http.put("/agents/shop/server/share", json={"public": False})
        assert anybody.get(root + "/login").status_code == 401
