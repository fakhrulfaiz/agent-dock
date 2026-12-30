"""A provider of models on a free port. It accepts only REAL-KEY, answers "Hello there" or uses a tool, and notes what it was asked."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "REAL-KEY-of-the-person"
USAGE = {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10, "prompt_tokens_details": {"cached_tokens": 2}}
GEMINI = {"promptTokenCount": 7, "candidatesTokenCount": 3, "totalTokenCount": 10, "cachedContentTokenCount": 2}


class Provider:
    def __init__(self) -> None:
        self.asked: list[dict] = []
        self.judges = '{"answer": "yes", "reason": "It greets"}'  # what it says about a reply
        self.first: list[str] = []  # and before that, one after the other
        self.gone = threading.Event()  # somebody closed a stream that hangs
        provider = self

        self.verdict = lambda: self.first.pop(0) if self.first else self.judges

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args) -> None:
                pass

            def answer(self, status: int, value: dict, **headers) -> None:
                body = json.dumps(value).encode()
                self.send_response(status)
                for name, one in {"Content-Type": "application/json", "Content-Length": str(len(body)), **headers}.items():
                    self.send_header(name, one)
                self.end_headers()
                self.wfile.write(body)

            def piece(self, value: dict | str) -> None:
                data = f"data: {value if isinstance(value, str) else json.dumps(value)}\n\n".encode()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                self.wfile.flush()

            def stream(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()

            def do_GET(self) -> None:
                key = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
                provider.asked.append({"path": self.path, "key": key, "body": None})
                self.answer(200, {"data": [{"id": "m"}]}) if key == KEY else self.answer(401, {"error": {"message": f"wrong key {key}"}})

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                key = self.headers.get("x-goog-api-key") or (self.headers.get("Authorization") or "").removeprefix("Bearer ")
                provider.asked.append({"path": self.path, "key": key, "body": body})
                if key != KEY:
                    return self.answer(401, {"error": {"message": f"wrong key {key}"}})
                if "generateContent" in self.path or "streamGenerateContent" in self.path:
                    return self.gemini(provider.verdict() if "What a good reply does" in str(body.get("contents")) else "Hello there")
                text = str(body["messages"][-1]["content"])
                if text.startswith("What a good reply does"):
                    return self.answer(200, {"choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": provider.verdict()}}], "usage": USAGE})
                if "refuse" in text:
                    return self.answer(400, {"error": {"message": f"no, {KEY}"}})
                if "secretly" in text:
                    return self.answer(200, {"choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Hello there"}}]})
                base = {"id": "1", "created": 1, "model": body["model"]}
                if not body.get("stream"):
                    return self.answer(200, {**base, "object": "chat.completion", "usage": USAGE,
                                             "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Hello there"}}]})
                self.stream()
                piece = lambda delta, end=None: self.piece({**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": delta, "finish_reason": end}]})
                if body["messages"][-1]["role"] == "user" and text.startswith("use "):  # such as: use read_file {"file_path": "/a"}
                    _, name, arguments = text.split(" ", 2)
                    piece({"role": "assistant", "content": "I look", "tool_calls": [{"index": 0, "id": f"c{len(provider.asked)}", "type": "function", "function": {"name": name, "arguments": arguments}}]})
                    piece({}, "tool_calls")
                    self.piece("[DONE]")
                    self.wfile.write(b"0\r\n\r\n")
                    return None
                piece({"role": "assistant", "content": "Hello "})
                if "hang" in text:
                    try:
                        while True:
                            time.sleep(0.05)
                            piece({"content": "."})
                    except OSError:
                        provider.gone.set()
                    self.close_connection = True
                    return None
                # Its instructions and its tools show in the reply.
                piece({"content": ("Bonjour" if "Speak French" in str(body["messages"][0]["content"]) else "there") + (" lookup" if "'lookup'" in str(body.get("tools")) else "")})
                piece({}, "stop")
                if (body.get("stream_options") or {}).get("include_usage"):
                    self.piece({**base, "object": "chat.completion.chunk", "choices": [], "usage": USAGE})
                self.piece("[DONE]")
                self.wfile.write(b"0\r\n\r\n")

            def gemini(self, text: str) -> None:
                said = {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": "STOP"}], "usageMetadata": GEMINI}
                if "streamGenerateContent" not in self.path:
                    return self.answer(200, said)
                self.stream()
                self.piece(said)
                self.wfile.write(b"0\r\n\r\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
