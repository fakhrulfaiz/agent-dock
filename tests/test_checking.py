"""New agents that check their answer and write it again, made by the form and run with a model that is wrong at first."""

import json
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from helpers import EXAMPLES, link, reply_of


class Model(BaseHTTPRequestHandler):
    """Writes `draft 1`, `draft 2` …, one more for each time it was told what is wrong. As the checker it wants the draft in `wants`."""

    def log_message(self, *args): pass

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["content-length"])))
        said = [str(m["content"]) for m in asked["messages"]]
        if "Check an answer against" in said[0]:
            right = f"draft {self.server.wants}" in said[-1]
            text = "OK." if right else "Too early"
            self.server.checked.append(said[-1])
        else:
            text = f"draft {1 + len(self.server.checked)}"
        body = {"id": "1", "created": 1, "model": asked["model"], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
        message = {"role": "assistant", "content": text}
        self.send_response(200)
        if asked.get("stream"):
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            piece = body | {"object": "chat.completion.chunk", "choices": [{"index": 0, "delta": message, "finish_reason": "stop"}]}
            self.wfile.write(f"data: {json.dumps(piece)}\n\ndata: [DONE]\n\n".encode())
        else:
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body | {"object": "chat.completion", "choices": [{"index": 0, "message": message, "finish_reason": "stop"}]}).encode())


@pytest.fixture
def model():
    found = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    found.wants, found.checked = 2, []
    threading.Thread(target=found.serve_forever, daemon=True).start()
    yield found
    found.shutdown()


CREW = {"members": [{"role": "Writer", "goal": "g", "backstory": "b"}],
        "tasks": [{"description": "Do {message}", "expected_output": "e", "member": 0, "check": "At least the second {draft}"}]}


@pytest.mark.parametrize(("kind", "example"), [("chat", "chat"), ("pydantic-ai-agent", "reminders"), ("crew", "research-crew")])
def test_it_writes_again_until_it_is_right_or_the_rounds_are_over(kind, example, server, model, tmp_path, request):
    request.getfixturevalue({"chat": "chat_environment", "crew": "crew_environment"}.get(kind, "pydantic_ai_environment"))
    dock = server({"DOCK_EDIT": "1"})
    form = {"kind": kind, "id": "writer", "name": "Writer", "provider": "compatible", "address": f"http://127.0.0.1:{model.server_port}/v1", "model": "m",
            "rounds": 3, **(CREW if kind == "crew" else {"prompt": "Write", "check": 'At least the second "draft"'})}
    assert dock.http.post("/agents", json=form | {"rounds": 0}).status_code == 400
    made = dock.http.post("/agents", json=form)
    assert made.status_code == 200, made.text
    folder = tmp_path / "agents/writer"
    for name in ("pyproject.toml", "uv.lock"):  # the packages of the example, already installed
        shutil.copy(EXAMPLES / example / name, folder)
    link(folder / ".venv", EXAMPLES / example / ".venv")

    task = dock.send("writer", "c", "a poem")
    assert "artifacts" in task, task
    assert reply_of(task) == "draft 2" and len(model.checked) == 2 and "a poem" in model.checked[0]
    model.wants, model.checked[:] = 9, []
    assert reply_of(dock.send("writer", "c", "one more")) == "draft 3\n\nStill not right: Too early"
    assert len(model.checked) == 3 and "one more" in model.checked[-1]
    if kind != "crew":  # what can be changed on the picture still can
        assert "change" in json.dumps(dock.http.get("/agents/writer/edits").json())
