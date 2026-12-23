"""An agent with a `connection` asks its model through agent-dock: it never has the real key, and its tokens are counted."""

import json
import os
import shutil
import subprocess
import sys

import httpx
import pytest

from fake_provider import KEY, Provider
from helpers import EXAMPLES, reply_of, said, state_of, wait_until, write_with

# Asks as a small library would: the address and the key from the environment, and no wish for token counts.
FUNCTION = """
import json, os, urllib.request

def ask(message, stream):
    request = urllib.request.Request(
        os.environ["DEEPSEEK_BASE_URL"] + "/chat/completions", method="POST",
        data=json.dumps({"model": "m", "stream": stream, "messages": [{"role": "user", "content": message}]}).encode(),
        headers={"Authorization": "Bearer " + os.environ["DEEPSEEK_API_KEY"], "Content-Type": "application/json"})
    return urllib.request.urlopen(request)

def run(message, context):
    if message == "environment":
        yield json.dumps(dict(os.environ))
    elif message == "whole":
        yield json.load(ask(message, False))["choices"][0]["message"]["content"]
    elif message == "secretly":
        json.load(ask("whole", False)), ask(message, False).read()
        yield "one without a count"
    elif message == "fail":
        ask("whole", False).read()
        raise ValueError("later")
    elif message == "loop":
        for _ in range(10):
            yield json.load(ask("whole", False))["choices"][0]["message"]["content"]
    elif message == "refuse":
        try:
            ask(message, False)
        except urllib.error.HTTPError as error:
            yield f"{error.code} {error.read().decode()}"
    else:
        for line in ask(message, True):
            if line.startswith(b"data: {"):
                yield json.loads(line[6:])["choices"][0]["delta"].get("content") or ""  # fails on a piece without choices
"""
COUNTED = {"input_tokens": 7, "output_tokens": 3, "cached_tokens": 2}


@pytest.fixture
def provider():
    one = Provider()
    yield one
    one.close()


@pytest.fixture
def function(server, provider, tmp_path):
    folder = tmp_path / "agents/sample"
    folder.mkdir(parents=True)
    (folder / "agent.yaml").write_text("name: Sample\nframework: python\nentry: agent:run\nconnection: deepseek\n", encoding="utf-8")
    (folder / "agent.py").write_text(FUNCTION, encoding="utf-8")
    return lambda **more: server({"DEEPSEEK_API_KEY": KEY, "DOCK_DEEPSEEK_URL": provider.url, "DOCK_EDIT": "1", **more})


def last_run(dock) -> dict:
    return dock.http.get("/agents/sample/runs").json()["runs"][0]


def test_the_key_stays_here_and_tokens_are_counted(function, provider):
    dock = function()
    seen = json.loads(reply_of(dock.send("sample", "c", "environment")))
    assert KEY not in json.dumps(seen) and seen["DEEPSEEK_API_KEY"] and "127.0.0.1" in seen["NO_PROXY"]
    for message in ("whole", "in pieces"):
        assert reply_of(dock.send("sample", "c", message)) == "Hello there"
        assert last_run(dock)["usage"] == COUNTED
    assert {one["key"] for one in provider.asked} == {KEY} and {one["path"] for one in provider.asked} == {"/chat/completions"}

    dock.send("sample", "c", "secretly")
    assert last_run(dock)["usage"] is None  # rather nothing than too little
    assert state_of(dock.send("sample", "c", "fail")) == "FAILED" and last_run(dock)["usage"] == COUNTED
    answer = reply_of(dock.send("sample", "c", "refuse"))
    assert answer.startswith("400") and "no, ***" in answer
    assert KEY not in dock.log()

    # Another key, set on the page, counts from the next message on.
    assert dock.http.put("/keys/DEEPSEEK_API_KEY", json={"value": "wrong-key-now"}).status_code == 200
    assert "401" in said(dock.send("sample", "c", "whole"))


def test_only_a_process_that_lives_gets_through(function, provider):
    dock = function()
    seen = json.loads(reply_of(dock.send("sample", "c", "environment")))
    address, token = seen["DEEPSEEK_BASE_URL"], seen["DEEPSEEK_API_KEY"]
    body = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
    ask = lambda token, path="/chat/completions": httpx.post(address + path, json=body, headers={"Authorization": f"Bearer {token}"}).status_code
    assert (ask(token), ask("wrong"), ask(KEY)) == (200, 401, 401)
    assert httpx.request("DELETE", address + "/files/1", headers={"Authorization": f"Bearer {token}"}).status_code == 405
    before = len(provider.asked)
    assert ask(token, "/%2e%2e/other") == 400 and len(provider.asked) == before

    # Stop closes the request to the provider too.
    events = dock.stream("sample", "c2", "hang")
    task = next(events)["task"]["id"]
    next(e for e in events if "artifactUpdate" in e)
    dock.rpc("sample", "CancelTask", {"id": task})
    assert provider.gone.wait(5)

    dock.http.put("/agents/sample/files/agent.py", json={"text": FUNCTION + "\n", "version": dock.http.get("/agents/sample/files/agent.py").json()["version"]})
    wait_until(lambda: ask(token) == 401)


def test_what_agent_yaml_says_about_it(function, tmp_path):
    dock = function(DEEPSEEK_API_KEY="", DEEPSEEK_API_KEY_WORK=KEY)
    file = tmp_path / "agents/sample/agent.yaml"
    text = file.read_text(encoding="utf-8")
    listed = lambda: dock.http.get("/agents").json()["agents"][0]
    assert (listed()["state"], listed()["problem"]) == ("needs_key", "Sample needs DEEPSEEK_API_KEY")
    inside = dock.http.get("/agents/sample/inside").json()
    assert inside["ok"] and inside["missing"] == ["DEEPSEEK_API_KEY"] and inside["env"] == []
    assert inside["connection"] == {"id": "deepseek", "variable": "DEEPSEEK_API_KEY", "key": "DEEPSEEK_API_KEY"}

    version = dock.http.get("/agents/sample/files/agent.yaml").json()["version"]
    saved = dock.http.put("/agents/sample/settings", json={"version": version, "values": {"connection": "deepseek=DEEPSEEK_API_KEY_WORK"}})
    assert saved.status_code == 200 and reply_of(dock.send("sample", "c", "whole")) == "Hello there"
    [key] = dock.http.get("/keys").json()["keys"]
    assert (key["name"], key["agents"][0]["for"]) == ("DEEPSEEK_API_KEY_WORK", ["DEEPSEEK_API_KEY"])

    for more, problem in (
        ("connection: nobody\n", "There is no connection 'nobody' (use deepseek, openai or gemini)"),
        ("connection: deepseek\nenv: [DEEPSEEK_API_KEY]\n", "DEEPSEEK_API_KEY comes from the connection. Remove it from env"),
    ):
        file.write_text(text.replace("connection: deepseek\n", more), encoding="utf-8")
        assert listed()["problem"] == problem
    file.write_text("name: Sample\nframework: acp\nprogram: opencode\nconnection: deepseek\n", encoding="utf-8")
    assert listed()["problem"] == "This kind of agent cannot have a connection. It uses its own sign-in, or a key in env"


@pytest.mark.parametrize("example, connection", [("chat", "deepseek"), ("research-crew", "deepseek"), ("reminders", "deepseek"), ("language-desk", "gemini"), ("help-desk", "deepseek")])
def test_each_framework_uses_it_as_it_is(server, provider, tmp_path, example, connection, request):
    """The examples, with only agent.yaml changed."""
    request.getfixturevalue({"research-crew": "crew_environment", "language-desk": "adk_environment", "reminders": "pydantic_ai_environment", "chat": "chat_environment", "help-desk": "openai_agents_environment"}[example])
    folder = write_with(tmp_path / "agents", "sample", "", example, "python")
    for file in (*(EXAMPLES / example).glob("*.py"), EXAMPLES / example / "agent.yaml"):
        shutil.copy(file, folder)
    settings = (folder / "agent.yaml").read_text(encoding="utf-8")
    lines = [f"connection: {connection}" if line.startswith("env:") else line for line in settings.splitlines()]
    (folder / "agent.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    key = {"deepseek": "DEEPSEEK_API_KEY", "gemini": "GOOGLE_API_KEY"}[connection]
    dock = server({key: KEY, f"DOCK_{connection.upper()}_URL": provider.url})
    dock.http.timeout = 60
    task = dock.send("sample", "c", "hi")
    assert reply_of(task) == "Hello there", said(task)
    assert provider.asked and {one["key"] for one in provider.asked} == {KEY}
    requests = len(provider.asked)
    assert last_run(dock)["usage"] == {"input_tokens": 7 * requests, "output_tokens": 3 * requests, "cached_tokens": 2 * requests}  # once, not twice


def test_dock_run_without_the_service(function, provider, tmp_path):
    env = os.environ | {"DEEPSEEK_API_KEY": KEY, "DOCK_DEEPSEEK_URL": provider.url, "DOCK_AGENTS_DIR": str(tmp_path / "agents"), "DOCK_STATE_DIR": str(tmp_path / "state")}
    done = subprocess.run([sys.executable, "-m", "dock", "run", "sample", "whole"], env=env, capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stdout.strip()) == (0, "Hello there"), done.stderr
