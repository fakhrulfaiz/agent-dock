"""A small web page that talks to an agent over AG-UI. Needs only Python. See docs/web-page.md.

The browser talks to this server, and this server to agent-dock, so the token never reaches the browser.
In your own app, also find out here who the person is, and let them use only their own conversations.
"""

import json
import os
import re
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DOCK = os.environ.get("DOCK_URL", "http://127.0.0.1:8790").rstrip("/")
TOKEN = os.environ["DOCK_APP_TOKEN"]
AGENT = os.environ.get("AGENT", "approve-expense")
PORT = int(os.environ.get("PORT", "8000"))
HERE = Path(__file__).parent
PAGES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/app.css": ("app.css", "text/css")}
# What the page may ask for, and where that is in agent-dock.
WAYS = {"/api/run": "ag-ui", "/api/stop": "stop"}
RESULT = re.compile(r"/api/result/([0-9a-f-]{36})")
FILE = re.compile(r"/api/file/([\w-]+)/([\w-]+)")  # one that the agent gave: its run and its id
LARGEST = 30_000_000  # bytes of a request, with its files


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if found := RESULT.fullmatch(self.path):
            self.pass_on(f"conversations/{found[1]}/result")
        elif found := FILE.fullmatch(self.path):
            self.pass_on(f"attachments/{found[1]}/{found[2]}")
        elif self.path in PAGES:
            name, kind = PAGES[self.path]
            self.answer(200, f"{kind}; charset=utf-8", (HERE / name).read_bytes())
        else:
            self.answer(404, "text/plain", b"Not found")

    def do_POST(self):
        # Only JSON: another web page cannot send that here without being asked first, which this server never allows.
        if self.path not in WAYS or self.headers.get("content-type") != "application/json":
            self.answer(404, "text/plain", b"Not found")
            return
        length = int(self.headers.get("content-length", 0))
        if length > LARGEST:
            self.close_connection = True
            self.answer(413, "application/json", json.dumps({"error": "The files are too large"}).encode())
            return
        self.pass_on(WAYS[self.path], self.rfile.read(length))

    def pass_on(self, way, body=None):
        request = urllib.request.Request(f"{DOCK}/agents/{AGENT}/{way}", body, {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=600) as answer:
                self.send_response(answer.status)
                self.send_header("Content-Type", answer.headers["content-type"])
                self.send_header("Cache-Control", "no-store")
                if saved := answer.headers["content-disposition"]:  # a file is saved, never opened as a page of this site
                    self.send_header("Content-Disposition", saved)
                    self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                while piece := answer.read1(65536):  # each event as soon as it is there
                    self.wfile.write(piece)
                    self.wfile.flush()
        except urllib.error.HTTPError as problem:
            self.answer(problem.code, "application/json", problem.read())
        except urllib.error.URLError:
            self.answer(502, "application/json", json.dumps({"error": f"agent-dock does not answer at {DOCK}"}).encode())
        except ConnectionError:
            pass  # the page was closed; the agent goes on, and the page can ask for the result later

    def answer(self, status, kind, body):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    print(f"Open http://127.0.0.1:{PORT}  (Ctrl+C stops it)")
    try:
        ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        pass
