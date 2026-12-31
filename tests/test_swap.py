"""Another model answers than the one in an agent's code, and the code does not change."""

import json

import httpx
import pytest

from dock import connections, swaps
from dock.agents import load_agent
from fake_provider import KEY, Provider
from helpers import reply_of

# Asks each provider in its own form, as their libraries do.
FUNCTION = """
import json, os, urllib.error, urllib.request

HI = [{"role": "user", "content": "hi"}]
FORMS = {
    "chat": ("OPENAI_BASE_URL", "/chat/completions", "OPENAI_API_KEY", "Authorization", {"model": "gpt-x", "messages": HI, "max_completion_tokens": 9, "store": True}),
    "small": ("OPENAI_BASE_URL", "/chat/completions", "OPENAI_API_KEY", "Authorization", {"model": "gpt-small", "messages": HI}),
    "embeddings": ("OPENAI_BASE_URL", "/embeddings", "OPENAI_API_KEY", "Authorization", {"model": "embed", "input": "hi"}),
    "fixed": ("", "https://api.openai.com/v1/chat/completions", "OPENAI_API_KEY", "Authorization", {"model": "gpt-x", "messages": HI}),
    "responses": ("OPENAI_BASE_URL", "/responses", "OPENAI_API_KEY", "Authorization", {"model": "gpt-x", "input": "hi", "tools": [{"type": "web_search"}]}),
    "messages": ("ANTHROPIC_BASE_URL", "/v1/messages", "ANTHROPIC_API_KEY", "x-api-key", {"model": "claude-x", "max_tokens": 9, "messages": HI}),
    "gemini": ("GOOGLE_GEMINI_BASE_URL", "/v1beta/models/gemini-x:streamGenerateContent?alt=sse", "GOOGLE_API_KEY", "x-goog-api-key", {"contents": [{"role": "user", "parts": [{"text": "hi"}]}]}),
}

def run(message, context):
    if message == "environment":
        return json.dumps(dict(os.environ))
    base, path, key, header, body = FORMS[message]
    value = os.environ[key]
    url = (os.environ[base] + path) if base else path
    request = urllib.request.Request(url, method="POST", data=json.dumps(body).encode(),
                                     headers={header: f"Bearer {value}" if header == "Authorization" else value, "Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(request).read().decode()
    except urllib.error.HTTPError as error:
        return f"{error.code} {error.read().decode()}"
"""


@pytest.fixture
def provider():
    one = Provider()
    yield one
    one.close()


@pytest.fixture
def agent(server, provider, tmp_path):
    folder = tmp_path / "agents/sample"
    folder.mkdir(parents=True)
    (folder / "agent.py").write_text(FUNCTION, encoding="utf-8")

    def start(swap: str, **more):
        (folder / "agent.yaml").write_text(f"name: Sample\nframework: python\nentry: agent:run\nenv: [OPENAI_API_KEY]\n{swap}\n", encoding="utf-8")
        return server({"DEEPSEEK_API_KEY": KEY, "OPENAI_API_KEY": "", "DOCK_DEEPSEEK_URL": provider.url, "DOCK_OPENAI_URL": provider.url, "DOCK_EDIT": "1", **more})

    return start


def test_another_model_answers_and_the_key_stays_here(agent, provider):
    dock = agent("swap: deepseek/deepseek-chat\nmodels: [deepseek/other]")
    [about] = dock.http.get("/agents").json()["agents"]
    assert (about["state"], about["model"], about["models"]) == ("ready", "deepseek/deepseek-chat", ["deepseek/other"]), about  # it needs no key of OpenAI
    assert KEY not in reply_of(dock.send("sample", "c", "environment"))
    assert "Hello there" in reply_of(dock.send("sample", "c", "chat"))
    body = provider.asked[-1]["body"]
    assert (body["model"], body["max_tokens"], provider.asked[-1]["key"]) == ("deepseek-chat", 9, KEY) and "store" not in body
    [run, *_] = dock.http.get("/agents/sample/runs").json()["runs"]
    assert run["usage"]["input_tokens"] == 7

    # One conversation may have another one, at the same time.
    assert "Hello there" in reply_of(dock.send("sample", "c2", "chat", model="deepseek/other"))
    assert provider.asked[-1]["body"]["model"] == "other"
    dock.send("sample", "c", "chat")
    assert provider.asked[-1]["body"]["model"] == "deepseek-chat"

    # What has no other one is said, and not asked anywhere.
    before = len(provider.asked)
    said = reply_of(dock.send("sample", "c", "embeddings"))
    assert "also asks OpenAI for embeddings" in said and "Set OPENAI_API_KEY" in said and len(provider.asked) == before


def test_each_model_of_the_code_can_have_its_own(agent, provider):
    dock = agent("swap: {gpt-x: deepseek/big}", OPENAI_API_KEY=KEY)
    for message, model in (("chat", "big"), ("small", "gpt-small")):
        assert "Hello there" in reply_of(dock.send("sample", "c", message))
        assert provider.asked[-1]["body"]["model"] == model
    inside = dock.http.get("/agents/sample/inside").json()
    assert inside["swap"] == {"to": {"gpt-x": "deepseek/big"}, "held": ["OPENAI_API_KEY"], "seen": ["gpt-x"]}

    file = lambda: dock.http.get("/agents/sample/files/agent.yaml").json()
    save = lambda swap: dock.http.put("/agents/sample/settings", json={"version": file()["version"], "values": {"swap": swap}})
    assert "takes a provider and its model" in save("nobody/x").json()["error"]
    assert save({"gpt-x": "deepseek/a", "*": "ollama/b"}).status_code == 200 and "swap" in file()["text"]
    assert save("").status_code == 200 and "swap" not in file()["text"] and "OPENAI_API_KEY" in file()["text"]


def test_other_forms_are_translated(agent, provider):
    """With LiteLLM as it is installed for a person."""
    dock = agent("swap: deepseek/deepseek-chat")
    dock.http.timeout = httpx.Timeout(300)
    for message, sign in (("responses", '"output_text"'), ("messages", '"end_turn"'), ("gemini", '"usageMetadata"')):
        answer = reply_of(dock.send("sample", "c", message))
        assert "Hello" in answer and sign in answer, answer
        assert provider.asked[-1]["path"] == "/chat/completions" and provider.asked[-1]["key"] == KEY and provider.asked[-1]["body"]["model"] == "deepseek-chat"
        [run, *_] = dock.http.get("/agents/sample/runs").json()["runs"]
        assert run["usage"]["input_tokens"] == 7, "counted once"
    assert not any("tools" in one["body"] for one in provider.asked)


def test_a_request_as_a_provider_takes_it():
    schema = {"type": "json_schema", "json_schema": {"name": "a", "schema": {"type": "object"}}}
    body = {"messages": [{"role": "developer", "content": [{"type": "text", "text": "Be kind"}]}], "response_format": schema, "max_completion_tokens": 5}
    made = swaps.fitted(body, swaps.target("deepseek/x"))
    assert made["response_format"] == {"type": "json_object"} and made["max_tokens"] == 5
    [system] = made["messages"]
    assert system["role"] == "system" and system["content"].startswith("Be kind") and json.dumps({"type": "object"}) in system["content"]
    assert swaps.fitted(body, swaps.target("gemini/x"))["response_format"] == schema
    made = swaps.fitted({"messages": [], "max_tokens": 5, "temperature": 0}, swaps.target("openai/gpt-5.6-luna"))
    assert made == {"messages": [], "model": "gpt-5.6-luna", "max_completion_tokens": 5}
    assert swaps.target("openrouter/meta/llama:free").model == "meta/llama:free"

    body, gone = swaps.left_out("gemini", {"tools": [{"googleSearch": {}}, {"functionDeclarations": [1]}]})
    assert (body, gone) == ({"tools": [{"functionDeclarations": [1]}]}, ["googleSearch"])


def test_deepseek_goes_on_after_a_tool_whose_thoughts_are_lost():
    to = swaps.target("deepseek/deepseek-flash")
    called = {"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function", "function": {"name": "stock", "arguments": "{}"}}]}
    ask = lambda one: swaps.fitted({"model": "x", "tools": [{}], "reasoning_effort": "low", "messages": [{"role": "user", "content": "hi"}, one]}, to)  # noqa: E731
    assert ask(called)["thinking"] == {"type": "disabled"} and "reasoning_effort" not in ask(called)
    assert "thinking" not in ask({**called, "reasoning_content": "Look in the shop"}) and "thinking" not in ask({"role": "assistant", "content": "Hello"})


def test_deepseek_thoughts_are_kept_and_put_back():
    to = swaps.target("deepseek/deepseek-flash")
    thoughts = connections.Thoughts()
    # Non-streaming response with reasoning_content + tool_calls
    collect = connections.ThoughtCollector(thoughts)
    collect.take_message({"choices": [{"message": {"role": "assistant", "content": None, "reasoning_content": "Check stock first",
                                                   "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "stock", "arguments": '{"item": "tea"}'}}]}}]})
    # Streaming response with split reasoning_content and tool_calls
    stream = connections.ThoughtCollector(thoughts)
    stream.take_chunk({"choices": [{"delta": {"reasoning_content": "Look "}}]})
    stream.take_chunk({"choices": [{"delta": {"reasoning_content": "closer", "tool_calls": [{"index": 0, "id": "call_2", "function": {"name": "price", "arguments": '{"a":'}}]}}]})
    stream.take_chunk({"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": ' 1}'}}]}}]})
    stream.finish()

    # Exact id match restores reasoning_content and keeps thinking enabled.
    req1 = {"model": "x", "tools": [{}], "messages": [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "stock", "arguments": '{"item": "tea"}'}}]},
        {"role": "tool", "tool_call_id": "call_1", "content": "5"},
    ]}
    fitted1 = swaps.fitted(thoughts.put_back(req1), to)
    assert fitted1["messages"][1]["reasoning_content"] == "Check stock first" and "thinking" not in fitted1

    # Fallback match by (name, canonical arguments) when another provider rewrites the tool call id.
    req2 = {"model": "x", "tools": [{}], "messages": [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "rewritten_id", "type": "function", "function": {"name": "price", "arguments": '{"a":1}'}}]},
        {"role": "tool", "tool_call_id": "rewritten_id", "content": "2"},
    ]}
    fitted2 = swaps.fitted(thoughts.put_back(req2), to)
    assert fitted2["messages"][1]["reasoning_content"] == "Look closer" and "thinking" not in fitted2


def test_a_model_name_from_a_variable_is_there(tmp_path):
    folder = tmp_path / "one"
    folder.mkdir()
    (folder / "agent.yaml").write_text("name: One\nframework: adk\nentry: agent:a\nenv: [MODEL_NAME, SHOP]\nswap: deepseek/deepseek-flash\n", encoding="utf-8")
    assert load_agent(tmp_path, "one").value_of("MODEL_NAME") == "gemini-2.5-flash" and load_agent(tmp_path, "one").unfilled() == ["SHOP"]


def test_fixed_url_embeddings_custom_provider_and_python311(agent, provider, tmp_path):
    from dock import bring

    # 1. Fixed hardcoded provider URL is intercepted and swapped.
    dock = agent("swap: {embeddings: deepseek/embed-1, '*': deepseek/deepseek-flash}")
    assert "Hello there" in reply_of(dock.send("sample", "c", "fixed"))
    assert provider.asked[-1]["body"]["model"] == "deepseek-flash" and provider.asked[-1]["key"] == KEY

    # 2. Embeddings swap routes /embeddings to the configured embedding model.
    reply_of(dock.send("sample", "c", "embeddings"))
    assert provider.asked[-1]["path"] == "/embeddings" and provider.asked[-1]["body"]["model"] == "embed-1"

    # 3. Custom OpenAI-compatible provider added via /swaps/providers and removed cleanly.
    added = dock.http.put("/swaps/providers", json={"id": "local-vllm", "name": "Local vLLM", "base": provider.url, "variable": None})
    assert added.status_code == 200
    assert any(p["id"] == "local-vllm" and p.get("custom") for p in added.json()["providers"])
    assert dock.http.request("DELETE", "/swaps/providers", json={"id": "local-vllm"}).status_code == 200
    assert not any(p["id"] == "local-vllm" for p in dock.http.get("/swaps").json()["providers"])

    # 4. Projects requiring Python 3.11 or older pick the newest fitting 3.x version.
    proj = bring.Project(tmp_path)
    assert bring.python_of(proj, ">=3.10,<3.12") == ">=3.11,<3.12"
    assert bring.python_of(proj, ">=3.9,<3.11") == ">=3.10,<3.11"
    assert bring.python_of(proj, ">=3.10") == ">=3.12,<3.13"


def test_in_code_covers_all_five_frameworks():
    for fw in ("langgraph", "crewai", "pydantic-ai", "adk", "openai-agents"):
        assert fw in swaps.IN_CODE and swaps.IN_CODE[fw]


def test_translate_preserves_gemini3_thought_signature():
    import _dock_translate

    tool_call = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "search", "arguments": "{}"},
        "extra_content": {"google": {"thought_signature": "sig-abc-123"}},
    }
    roundtripped = _dock_translate.keep_tool_call_extras([tool_call])
    assert roundtripped[0]["extra_content"]["google"]["thought_signature"] == "sig-abc-123"

    chat_req = {
        "messages": [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": None, "tool_calls": [tool_call]},
        ]
    }
    preserved_chat = _dock_translate.preserve_thought_signatures(chat_req)
    assert preserved_chat["messages"][1]["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "sig-abc-123"

    gemini_req = {
        "contents": [
            {"role": "model", "parts": [{"functionCall": {"name": "search", "args": {}}, "thought_signature": "sig-gem-456"}]}
        ]
    }
    preserved_gemini = _dock_translate.preserve_thought_signatures(gemini_req)
    assert preserved_gemini["contents"][0]["parts"][0]["thoughtSignature"] == "sig-gem-456"


def test_inside_surfaces_answering_model(agent):
    dock = agent("swap: deepseek/deepseek-chat")
    inside = dock.http.get("/agents/sample/inside").json()
    assert inside["answering_model"] == "deepseek/deepseek-chat"


def test_passthrough_chat_preserves_gemini3_thought_signature(monkeypatch, tmp_path):
    import asyncio
    import json
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread
    from types import SimpleNamespace

    import httpx

    seen_requests: list[dict] = []

    class GeminiUpstream(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            length = int(self.headers.get("content-length", "0"))
            body = json.loads(self.rfile.read(length))
            seen_requests.append(body)
            if body.get("stream"):
                chunks = [
                    {"choices": [{"delta": {"role": "assistant", "tool_calls": [{"index": 0, "id": "call_stream", "type": "function", "function": {"name": "lookup", "arguments": '{"q":'}, "extra_content": {"google": {"thought_signature": "sig-stream-999"}}}]}}]},
                    {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": '"x"}'}}]}}]},
                    {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 3}},
                ]
                payload = b"".join(f"data: {json.dumps(c)}\n\n".encode() for c in chunks) + b"data: [DONE]\n\n"
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.end_headers()
                self.wfile.write(payload)
            else:
                resp = {
                    "choices": [{
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": "call_sync",
                                "type": "function",
                                "function": {"name": "search", "arguments": '{"q":"y"}'},
                                "extra_content": {"google": {"thought_signature": "sig-sync-123"}},
                            }],
                        }
                    }],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 3},
                }
                payload = json.dumps(resp).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

    server = HTTPServer(("127.0.0.1", 0), GeminiUpstream)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("DOCK_GEMINI_URL", f"http://127.0.0.1:{server.server_port}")

    async def exercise():
        pt = connections.PassThrough()
        agent = SimpleNamespace(
            id="g3",
            directory=tmp_path,
            budget=None,
            swap=swaps.read("gemini/gemini-3-flash-preview"),
            value_of=lambda name: "fake-google-key" if name == "GOOGLE_API_KEY" else None,
        )
        access = await pt.swapped(agent)
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{pt.port}") as client:
                headers = {"authorization": f"Bearer {access.token}"}
                # 1. Non-streaming response captures extra_content.google.thought_signature
                r1 = await client.post("/as/openai/v1/chat/completions", headers=headers, json={
                    "model": "gpt-4o",
                    "messages": [{"role": "user", "content": "hi"}],
                })
                assert r1.status_code == 200
                # 2. Next turn omits extra_content; PassThrough reattaches it
                r2 = await client.post("/as/openai/v1/chat/completions", headers=headers, json={
                    "model": "gpt-4o",
                    "messages": [
                        {"role": "user", "content": "hi"},
                        {"role": "assistant", "content": None, "tool_calls": [{"id": "call_sync", "type": "function", "function": {"name": "search", "arguments": '{"q":"y"}'}}]},
                        {"role": "tool", "tool_call_id": "call_sync", "content": "ok"},
                    ],
                })
                assert r2.status_code == 200
                assert seen_requests[1]["messages"][1]["tool_calls"][0]["extra_content"] == {"google": {"thought_signature": "sig-sync-123"}}

                # 3. Streaming SSE response captures extra_content.google.thought_signature
                r3 = await client.post("/as/openai/v1/chat/completions", headers=headers, json={
                    "model": "gpt-4o",
                    "stream": True,
                    "messages": [{"role": "user", "content": "stream"}],
                })
                assert r3.status_code == 200
                # 4. Next turn with rewritten id matches by (name, canonical args) and reattaches signature
                r4 = await client.post("/as/openai/v1/chat/completions", headers=headers, json={
                    "model": "gpt-4o",
                    "messages": [
                        {"role": "user", "content": "stream"},
                        {"role": "assistant", "content": None, "tool_calls": [{"id": "rewritten", "type": "function", "function": {"name": "lookup", "arguments": '{"q": "x"}'}}]},
                        {"role": "tool", "tool_call_id": "rewritten", "content": "ok"},
                    ],
                })
                assert r4.status_code == 200
                assert seen_requests[3]["messages"][1]["tool_calls"][0]["extra_content"] == {"google": {"thought_signature": "sig-stream-999"}}
        finally:
            await pt.close()

    try:
        asyncio.run(exercise())
    finally:
        server.shutdown()
        server.server_close()
