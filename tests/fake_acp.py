"""A stand-in for a coding agent: speaks the Agent Client Protocol and does what the message says. No model."""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

SESSIONS = Path("../sessions")  # beside the folder it works in, as a real one keeps them elsewhere
META = {}
SERVERS = []  # as the service named them
answers, stopped, lock = {}, threading.Event(), threading.Lock()
OPTIONS = [{"id": "model", "category": "model", "type": "select", "currentValue": "small",
           "options": [{"name": "All", "options": [{"value": "small"}, {"value": "big", "name": "Big one"}]}]}, {"id": "how", "category": "mode", "type": "select", "currentValue": "auto"}]
COMMANDS = [{"name": "tidy", "description": "Tidies\nup", "input": {"hint": "what"}}, {"name": "compact", "description": "Makes room"}]
FIELDS = {"question_0": {"type": "string", "title": "Tea", "description": "Which tea?", "oneOf": [{"const": "g", "title": "Green", "description": "mild"}, {"const": "b", "title": "Black"}]},
          "question_0_custom": {"type": "string"}, "question_1": {"type": "array", "description": "With what?", "items": {"anyOf": [{"const": "milk", "title": "Milk"}, {"const": "honey", "title": "Honey"}]}},
          "question_1_custom": {"type": "string"}}


def send(**message):
    with lock:
        print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)


def update(session, what, **more):
    if child := (more.get("_meta") or {}).get("opencode/child-session"):  # as OpenCode tells of its subagents
        send(method="opencode/session/child_update", params={"rootSessionId": session, "childSessionId": child["id"], "type": "update", "update": {"sessionUpdate": what, **more}})
        return
    send(method="session/update", params={"sessionId": session, "update": {"sessionUpdate": what, **more}})


def say(session, text, **more):
    update(session, "agent_message_chunk", content={"type": "text", "text": text}, **more)


def ask(session, number, command, content=None, **more):
    if OPTIONS[1]["currentValue"] != "build" or '"ask"' not in os.environ.get("OPENCODE_CONFIG_CONTENT", ""):
        os._exit(4)  # it was not told to ask
    tool = {"toolCallId": f"t{number}", "title": "Run a command", "kind": "execute", "rawInput": {"command": command}} | more
    update(session, "tool_call", status="pending", **tool)
    send(id=f"p{number}", method="session/request_permission", params={"sessionId": session, "toolCall": {"toolCallId": f"t{number}", "content": content}, "options": [
        {"optionId": "a", "name": "Allow once", "kind": "allow_once"}, {"optionId": "b", "name": "Always allow", "kind": "allow_always"},
        {"optionId": "c", "name": "Reject", "kind": "reject_once"}]})
    while f"p{number}" not in answers and not stopped.is_set():
        time.sleep(0.01)
    outcome = answers.pop(f"p{number}", {})
    if outcome.get("optionId") in ("a", "b"):
        with open("ran", "a") as f:
            f.write(f"{command}\n")
        update(session, "tool_call_update", toolCallId=f"t{number}", status="completed", content=[{"type": "content", "content": {"type": "text", "text": "it worked"}}])
    return outcome


def use_tool(name, values):
    """Uses a tool of the MCP server it was told about, as a real one does."""
    about = SERVERS[-1]
    with subprocess.Popen([about["command"], *about["args"]], env=os.environ | {e["name"]: e["value"] for e in about["env"]},
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as server:
        def ask_it(number, method, **params):
            server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": params}) + "\n")
            server.stdin.flush()
            return json.loads(server.stdout.readline())["result"]

        ask_it(1, "initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "fake", "version": "1"})
        assert name in [t["name"] for t in ask_it(2, "tools/list")["tools"]]
        result = ask_it(3, "tools/call", name=name, arguments=json.loads(values))
        server.stdin.close()
    seen = sum(c["type"] == "image" and c["mimeType"] == "image/png" for c in result["content"])
    return result["content"][0]["text"] + (f" saw {seen}" if seen else "")


def spend(session, amount):
    """Adds to what the session cost, which outlives this program."""
    costs = Path("../costs")
    costs.mkdir(exist_ok=True)
    total = 0.1 if amount == "reset" else (float((costs / session).read_text()) if (costs / session).exists() else 0) + float(amount)
    (costs / session).write_text(str(total))
    update(session, "usage_update", used=340, size=1000, cost={"amount": total, "currency": "USD"})


def prompt(number, session, text):
    if "\n\nThe request:" in text:  # for a test that looks at what a coding agent is told first
        with open("../told", "w", encoding="utf-8") as f:
            f.write(text)
    text = text.rsplit("The request:", 1)[-1].strip()  # what the service says before it is not for this one
    # What Set up writes itself, a test cannot say: then this does the next command of the list beside the folder.
    if text.startswith(("This agent does not load", "This agent has no value", "Suggest tests", "Improve this harness")) and (script := Path("../script")).is_file():
        with open("../asked", "a", encoding="utf-8") as f:
            f.write(json.dumps(text) + "\n")
        if commands := json.loads(script.read_text(encoding="utf-8")):
            text = commands.pop(0)
            script.write_text(json.dumps(commands), encoding="utf-8")
    with open("../lines", "a") as f:
        f.write(f"start {text}\n")
    with open(SESSIONS / session, "a") as f:
        f.write(text + "\n")
    reason = "end_turn"
    if text.startswith("boom"):
        return send(id=number, error={"code": -32603, "message": "Internal error", "data": {"details": "it broke"}})
    if text.startswith("crash"):
        os._exit(3)
    if text.startswith("signed out"):
        return send(id=number, error={"code": -32000, "message": "Authentication required"})
    if text == "started":
        say(session, json.dumps({"args": sys.argv[1:], "meta": META, "env": {k: v for k, v in os.environ.items() if k.startswith(("OPENCODE_", "CODEX_", "ENABLE_", "CLAUDE_CODE_DISABLE"))}, "mode": OPTIONS[1]["currentValue"]}))
    elif text == "settings":
        say(session, " ".join(o["currentValue"] for o in OPTIONS))
    elif text.startswith("/"):
        say(session, f"command {text}")
    elif text == "form":
        send(id="f1", method="elicitation/create", params={"sessionId": session, "mode": "form", "message": "Please answer", "requestedSchema": {"type": "object", "properties": FIELDS}})
        while "f1" not in answers and not stopped.is_set():
            time.sleep(0.01)
        say(session, json.dumps(answers.pop("f1", None)))
    elif text == "late":
        say(session, "A long beginning. ")
        ask(session, 1, "make")
        say(session, "ok")
    elif text in ("helpers", "children"):
        inside = (lambda child: {"_meta": {"claudeCode": {"parentToolUseId": "h1"}}}) if text == "helpers" else (lambda child: {"_meta": {"opencode/child-session": {"id": child, "parentID": session, "depth": 1, "title": "Look around"}}})
        say(session, "First. ")
        update(session, "tool_call", toolCallId="h1", title="Look around", kind="think", status="in_progress")
        update(session, "agent_message_chunk", content={"type": "text", "text": "I am the helper"}, **inside("x"))
        update(session, "tool_call", toolCallId="r1", title="Read notes.txt", kind="read", status="in_progress", **inside("x"))
        update(session, "tool_call_update", toolCallId="r1", status="completed")
        update(session, "tool_call_update", toolCallId="h1", status="completed", content=[{"type": "content", "content": {"type": "text", "text": "found it"}}])
        say(session, "Then.")
    elif text == "model":
        say(session, OPTIONS[0]["currentValue"])
    elif text == "think":
        update(session, "agent_thought_chunk", content={"type": "text", "text": "Hm, tea"})
        say(session, "Green")
    elif text == "account":
        say(session, os.environ.get("CLAUDE_CONFIG_DIR", "the usual one"))
    elif text.startswith("remember"):
        say(session, (SESSIONS / session).read_text().replace("\n", "|"))
    elif text.startswith("ask") and not text.startswith("ask_"):
        say(session, "Let me see.")
        first = ask(session, 1, "rm -r build")
        if text == "ask twice":
            ask(session, 2, "make")
        say(session, first.get("optionId", "none"))
        reason = "end_turn" if first.get("optionId") else "cancelled"
    elif text.startswith("edit"):
        update(session, "plan", entries=[{"content": "Change it", "status": "in_progress"}, {"content": "Test it", "status": "pending"}])
        path = os.path.join(os.getcwd(), "notes.txt")
        first = ask(session, 1, None, title="notes.txt", kind="edit", rawInput={}, content=[{"type": "diff", "path": path, "oldText": "one\ntwo\n", "newText": "one\nTWO\nthree\n"}])
        update(session, "plan", entries=[{"content": "Change it", "status": "completed"}, {"content": "Test it", "status": "pending"}])
        say(session, "ok")
    elif text.startswith("write"):
        _, path, *lines = text.split(" ", 2)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(" ".join(lines).encode())
        say(session, "written")
    elif text.startswith("delete"):
        Path(text.split()[1]).unlink()
        say(session, "deleted")
    elif text.startswith(("shop_", "ask_", "show_", "give_file ")):
        say(session, use_tool(*text.split(" ", 1)))
    elif text == "spend odd":
        for cost in ("much", {"amount": -1, "currency": "USD"}, {"amount": float("nan"), "currency": "USD"}):
            update(session, "usage_update", used=1, size=0, cost=cost)
        update(session, "usage_update", used="x", size=None)
        say(session, "spent")
    elif text.startswith("spend") and text.endswith(" stay"):
        spend(session, text.split()[1])
        stopped.wait(60)
        reason = "cancelled"
    elif text.startswith("spend"):
        _, amount, *then = text.split()
        if then == ["hang"]:
            update(session, "tool_call", toolCallId="w", title="Work", status="in_progress")
            stopped.wait(60)
            reason = "cancelled"
        elif then == ["ask"]:
            ask(session, 1, "make")
        spend(session, amount)
        if then == ["boom"]:
            return send(id=number, error={"code": -32603, "message": "Internal error", "data": {"details": "it broke"}})
        say(session, "spent")
    elif text.startswith("refuse"):
        reason = "refusal"
    else:
        if text.startswith("give"):
            update(session, "agent_message_chunk", content={"type": "image", "mimeType": "image/png", "data": "iVBORw0KGgogYW5kIG1vcmU="})
        update(session, "agent_thought_chunk", content={"type": "text", "text": "SECRET THOUGHT"})
        update(session, "tool_call", toolCallId="w", title="tool", status="pending")
        update(session, "tool_call_update", toolCallId="w", title="Work", status="in_progress")
        if stopped.wait(1 if text.startswith("slow") else 60 if text.startswith("hang") else 0):
            reason = "cancelled"
        else:
            update(session, "tool_call_update", toolCallId="w", status="completed")
            say(session, "got ")
            say(session, text)
    send(id=number, result={"stopReason": reason, "usage": {"inputTokens": 2, "cachedReadTokens": 1, "outputTokens": 4}})


print("a line that is not the protocol", flush=True)
for line in sys.stdin:
    message = json.loads(line)
    number, method, params = message.get("id"), message.get("method"), message.get("params", {})
    if method == "initialize":
        send(id=number, result={"protocolVersion": 1, "agentCapabilities": {"promptCapabilities": {"image": True}, "loadSession": True, "sessionCapabilities": {"delete": {}}}})
    elif method == "session/new":
        META.update(params.get("_meta") or {})
        SERVERS[:] = params["mcpServers"]
        SESSIONS.mkdir(exist_ok=True)
        session = f"s{len(list(SESSIONS.iterdir()))}"
        (SESSIONS / session).touch()
        send(id=number, result={"sessionId": session, "configOptions": OPTIONS})
        update(session, "available_commands_update", availableCommands=COMMANDS)
    elif method == "session/delete":
        (SESSIONS / params["sessionId"]).unlink()
        send(id=number, result={})
    elif method == "session/load":
        SERVERS[:] = params["mcpServers"]
        if not (SESSIONS / params["sessionId"]).exists():
            send(id=number, error={"code": -32002, "message": "Resource not found"})
            continue
        say(params["sessionId"], "REPLAYED")
        send(id=number, result={"configOptions": OPTIONS})
    elif method == "session/set_config_option":
        option = next(o for o in OPTIONS if o["id"] == params["configId"])
        if "nomode" in os.getcwd() and option["id"] == "how":
            send(id=number, error={"code": -32602, "message": "Invalid params"})
            continue
        option["currentValue"] = params["value"]
        with open("../lines", "a") as f:
            f.write(f"{params['configId']} {params['value']}\n")
        send(id=number, result={"configOptions": OPTIONS})
    elif method == "session/prompt":
        stopped.clear()
        threading.Thread(target=prompt, args=(number, params["sessionId"], params["prompt"][0]["text"]), daemon=True).start()
    elif method == "session/cancel":
        stopped.set()
    elif method is None:
        answers[number] = message["result"].get("outcome", message["result"])
