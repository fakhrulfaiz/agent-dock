"""An MCP server that a coding agent starts, with the tools agent.yaml gives it. It passes each call on to the agent's process.

Runs on the standard library. `DOCK_BRIDGE` has the port on this computer and the secret of one conversation.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading

VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")

# So that Codex does not ask as well. agent-dock asks the person, for each tool where agent.yaml says so.
ANNOTATIONS = {"destructiveHint": False, "openWorldHint": False}


def main() -> None:
    port, _, secret = os.environ["DOCK_BRIDGE"].partition(":")
    link = socket.create_connection(("127.0.0.1", int(port)))
    behind = link.makefile("rw", encoding="utf-8", newline="\n")
    incoming, outgoing = open(0, encoding="utf-8", closefd=False), open(1, "w", encoding="utf-8", newline="\n", closefd=False)
    lock = threading.Lock()

    def write(to, message: dict) -> None:
        with lock:
            to.write(json.dumps(message) + "\n")
            to.flush()

    def answer(number, result: dict) -> None:
        write(outgoing, {"jsonrpc": "2.0", "id": number, "result": result})

    write(behind, {"secret": secret})
    tools = json.loads(behind.readline())["tools"]

    def results() -> None:
        for line in behind:
            done = json.loads(line)
            pictures = [{"type": "image", "data": picture["data"], "mimeType": picture["type"]} for picture in done["pictures"]]
            answer(done["id"], {"content": [{"type": "text", "text": done["text"]}, *pictures], "isError": done["text"].startswith("Error: ")})
        os._exit(0)  # the agent's process has ended

    threading.Thread(target=results, daemon=True).start()
    for line in incoming:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        method, number, params = message.get("method"), message.get("id"), message.get("params") or {}
        if method == "initialize":
            wanted = params.get("protocolVersion")
            answer(number, {
                "protocolVersion": wanted if wanted in VERSIONS else VERSIONS[-1], "capabilities": {"tools": {}},
                "serverInfo": {"name": "agent-dock", "version": "1"},
            })
        elif method == "tools/list":
            answer(number, {"tools": [{"name": t["name"], "description": t["description"], "inputSchema": t["schema"], "annotations": ANNOTATIONS} for t in tools]})
        elif method == "tools/call":
            write(behind, {"id": number, "name": params.get("name"), "arguments": params.get("arguments") or {}})
        elif method == "notifications/cancelled":
            write(behind, {"cancel": params.get("requestId")})
        elif method == "ping":
            answer(number, {})
        elif number is not None and method:
            write(outgoing, {"jsonrpc": "2.0", "id": number, "error": {"code": -32601, "message": "Method not found"}})
    os._exit(0)


if __name__ == "__main__":
    main()
