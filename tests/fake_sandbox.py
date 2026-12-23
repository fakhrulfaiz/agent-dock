"""Stands in for the sandbox service (Agentry Sandbox): one address, one key, and "sandboxes" that are folders of the test. Not on Windows."""

import base64
import json
import os
import signal
import struct
import subprocess
import sys
import threading
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

KEY = "KEY-of-the-sandbox-service"


def about_network(fake, home: Path):
    about = fake.made[home.name].get("network") or {"network": "open"}
    return about.get("allowed_sites") or about["network"]


class Sandboxes:
    def __init__(self, root: Path) -> None:
        self.root, self.made, self.programs = root, {}, {}
        self.asked: list[str] = []
        self.typed: list[bytes] = []  # everything that went to a program there
        self.started: list[tuple] = []  # what a program could reach when it started, and what our helper was told to do
        self.network_problem = ""
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args) -> None:
                pass

            def answer(self, status: int, value: dict) -> None:
                body = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                self.do_POST()

            do_PUT = do_GET

            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                url = urlsplit(self.path)
                parts = url.path.removeprefix("/v1/sandboxes").strip("/").split("/")
                fake.asked.append(f"{self.command} {'/'.join(parts[1:])}")
                if self.headers["Authorization"] != f"Bearer {KEY}":
                    return self.answer(401, {"error": {"message": "wrong key"}})
                if parts == [""]:
                    return self.answer(201, fake.make(json.loads(body)))
                about = fake.made.get(parts[0])
                if about is None:
                    return self.answer(404, {"error": {"message": "no such sandbox"}})
                if parts[1:] == ["start"]:
                    about["state"] = "running"
                if parts[1:] == ["network"]:
                    if fake.network_problem:
                        return self.answer(409, {"error": {"message": fake.network_problem}})
                    about["network"] = json.loads(body)
                if parts[1:2] != ["envd"]:
                    return self.answer(200, about)
                if parts[2] == "files":
                    part = BytesParser().parsebytes(b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + body).get_payload()[0]
                    path = Path(parse_qs(url.query)["path"][0])
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(part.get_payload(decode=True))
                    return self.answer(200, [])
                if parts[3] == "Start":
                    return self.start(json.loads(body[5:])["process"], Path(about["workspace_path"]).parent)
                asked = json.loads(body)
                process = fake.programs[asked["process"]["pid"]]
                try:
                    if parts[3] == "SendInput":
                        data = base64.b64decode(asked["input"]["stdin"])
                        fake.typed.append(data)
                        process.stdin.write(data)
                        process.stdin.flush()
                    elif parts[3] == "CloseStdin":
                        process.stdin.close()
                    elif parts[3] == "SendSignal":
                        process.send_signal(getattr(signal, asked["signal"].removeprefix("SIGNAL_")))
                except OSError as error:
                    return self.answer(400, {"code": "failed_precondition", "message": str(error)})
                self.answer(200, {})

            def start(self, asked: dict, home: Path) -> None:
                if asked["cmd"] == "node" and asked["args"][0].endswith("desktop-mcp.mjs"):
                    asked |= {"cmd": sys.executable, "args": [str(Path(__file__).with_name("mcp_server.py")), "screen"]}
                env = {name: os.environ[name] for name in ("PATH", "UV_CACHE_DIR", "LANG") if name in os.environ}
                fake.started.append((about_network(fake, home), " ".join(asked["args"][1:2])))
                process = subprocess.Popen(
                    [asked["cmd"], *asked["args"]], cwd=home, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    env=env | {"HOME": str(home), "UV_CACHE_DIR": env.get("UV_CACHE_DIR") or str(Path.home() / ".cache/uv"), "UV_PYTHON_INSTALL_DIR": str(Path.home() / ".local/share/uv/python")} | asked["envs"],
                )
                fake.programs[process.pid] = process
                self.send_response(200)
                self.send_header("Content-Type", "application/connect+json")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                lock = threading.Lock()

                def say(value: dict, flags: int = 0) -> None:
                    text = json.dumps(value).encode()
                    data = struct.pack(">BI", flags, len(text)) + text
                    with lock:
                        self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                        self.wfile.flush()

                def passed_on(name: str, pipe) -> None:
                    while data := pipe.read1(65536):
                        say({"event": {"data": {name: base64.b64encode(data).decode()}}})

                say({"event": {"start": {"pid": process.pid}}})
                readers = [threading.Thread(target=passed_on, args=one) for one in (("stdout", process.stdout), ("stderr", process.stderr))]
                for one in readers:
                    one.start()
                for one in readers:
                    one.join()
                code = process.wait()
                say({"event": {"end": {"exited": True, **({"exitCode": code} if code else {})}}})
                say({}, 2)
                self.wfile.write(b"0\r\n\r\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def make(self, asked: dict) -> dict:
        name = f"sbx_{len(self.made) + 1}"
        workspace = self.root / name / "workspace"
        workspace.mkdir(parents=True)
        self.made[name] = {"id": name, "state": "running", "workspace_path": str(workspace), "error": None, "asked": asked}
        return self.made[name]

    def running(self) -> list[int]:
        return [pid for pid, process in self.programs.items() if process.poll() is None]

    def close(self) -> None:
        for pid in self.running():
            self.programs[pid].terminate()
        self.server.shutdown()
        self.server.server_close()
