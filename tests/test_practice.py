"""A practice run: the kept answers of models and tools again, for free and always the same, whatever the framework and the form of the provider."""

import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import yaml

from dock.practice import mark
from dock.process import WORKER
from helpers import EXAMPLES, reply_of, wait_until, write_with
from samples import ENVIRONMENTS, write_python
from test_tools import MCP

LANGGRAPH = """
import os
from pathlib import Path
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.graph import START, MessagesState, StateGraph

@tool
def pay(amount: int) -> str:
    "Pays."
    Path(os.environ["PAID"]).open("a").write("paid ")
    return f"paid {amount}"

model = ChatOpenAI(model="m", api_key=os.environ["SHOP_SECRET"], base_url=os.environ["MODEL_AT"]).bind_tools([pay])
async def ask(state):
    return {"messages": [await model.ainvoke(state["messages"])]}
graph = (StateGraph(MessagesState).add_node("ask", ask).add_node("tools", ToolNode([pay])).add_edge(START, "ask")
         .add_conditional_edges("ask", tools_condition).add_edge("tools", "ask").compile())
"""

CREWAI = """
import os
from pathlib import Path
from crewai import LLM, Agent, Crew, Task
from crewai.tools import tool

@tool("pay")
def pay(amount: int) -> str:
    "Pays."
    Path(os.environ["PAID"]).open("a").write("paid ")
    return f"paid {amount}"

def crew():
    llm = LLM(model="openai/gpt-4o-mini", api_key=os.environ["SHOP_SECRET"], base_url=os.environ["MODEL_AT"])
    clerk = Agent(role="Clerk", goal="Pay", backstory="Pays", llm=llm, tools=[pay])
    return Crew(agents=[clerk], tasks=[Task(description="{message}", expected_output="A word", agent=clerk)])
"""

OPENAI = """
import os
from pathlib import Path
from agents import Agent, OpenAIChatCompletionsModel, function_tool, set_tracing_disabled
from openai import AsyncOpenAI
set_tracing_disabled(True)

@function_tool
def pay(amount: int) -> str:
    "Pays."
    Path(os.environ["PAID"]).open("a").write("paid ")
    return f"paid {amount}"

client = AsyncOpenAI(api_key=os.environ["SHOP_SECRET"], base_url=os.environ["MODEL_AT"])
agent = Agent(name="Clerk", tools=[pay], model=OpenAIChatCompletionsModel("m", client))
"""

PYDANTIC = """
import os
from pathlib import Path
from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

agent = Agent(OpenAIChatModel("m", provider=OpenAIProvider(api_key=os.environ["SHOP_SECRET"], base_url=os.environ["MODEL_AT"])), name="Clerk")

@agent.tool_plain
def pay(amount: int) -> str:
    "Pays."
    Path(os.environ["PAID"]).open("a").write("paid ")
    return f"paid {amount}"
"""

ADK = """
import os
from pathlib import Path
from google.adk.agents import LlmAgent
from google.adk.models import Gemini

os.environ["GOOGLE_API_KEY"] = os.environ["SHOP_SECRET"]

def pay(amount: int) -> dict:
    "Pays."
    Path(os.environ["PAID"]).open("a").write("paid ")
    return {"said": f"paid {amount}"}

root_agent = LlmAgent(name="Clerk", model=Gemini(model="gemini-2.5-flash", base_url=os.environ["GEMINI_AT"]), tools=[pay])
"""

PYTHON = """
import asyncio
import os
from pathlib import Path
from agents import Agent, OpenAIChatCompletionsModel, Runner, function_tool, set_tracing_disabled
from openai import AsyncOpenAI
set_tracing_disabled(True)

@function_tool
def pay(amount: int) -> str:
    "Pays."
    Path(os.environ["PAID"]).open("a").write("paid ")
    return f"paid {amount}"

def run(message, context):
    context.step("Ask")
    async def go():
        async with AsyncOpenAI(api_key=os.environ["SHOP_SECRET"], base_url=os.environ["MODEL_AT"]) as client:
            agent = Agent(name="Clerk", tools=[pay], model=OpenAIChatCompletionsModel("m", client))
            return (await Runner.run(agent, message)).final_output
    return asyncio.run(go())
"""

KINDS = {"python": (PYTHON, "agent:run", "help-desk"), "langgraph": (LANGGRAPH, "agent:graph", "chat"), "crewai": (CREWAI, "agent:crew", "research-crew"), "openai-agents": (OPENAI, "agent:agent", "help-desk"),
         "pydantic-ai": (PYDANTIC, "agent:agent", "reminders"), "adk": (ADK, "agent:root_agent", "language-desk")}


class Till:
    """A provider whose model wants the tool first, and then says what that gave."""

    def __init__(self) -> None:
        self.asked = 0
        till = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_POST(self) -> None:
                till.asked += 1
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if "contents" in body:
                    answers = [part["functionResponse"]["response"] for one in body["contents"] for part in one["parts"] if "functionResponse" in part]
                    part = {"text": f"It is {answers[-1]['said']}"} if answers else {"functionCall": {"name": "pay", "args": {"amount": 5}}}
                    said = {"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}], "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 3}}
                    return self.answer(said, "streamGenerateContent" in self.path)
                tool = {"id": "one", "type": "function", "function": {"name": "pay", "arguments": '{"amount": 5}'}}
                answers = [one["content"] for one in body["messages"] if one["role"] == "tool"]
                message = {"role": "assistant", "content": f"It is {answers[-1]}"} if answers else {"role": "assistant", "content": None, "tool_calls": [tool]}
                base, usage = {"id": "1", "created": 1, "model": body["model"]}, {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}
                ended = "tool_calls" if message.get("tool_calls") else "stop"
                if not body.get("stream"):
                    return self.answer({**base, "object": "chat.completion", "usage": usage, "choices": [{"index": 0, "finish_reason": ended, "message": message}]}, False)
                delta = {**message, **({"tool_calls": [{"index": 0, **tool}]} if message.get("tool_calls") else {})}
                self.answer({**base, "object": "chat.completion.chunk", "usage": usage, "choices": [{"index": 0, "delta": delta, "finish_reason": ended}]}, True)

            def answer(self, value: dict, stream: bool) -> None:
                data = (f"data: {json.dumps(value)}\n\n" if stream else json.dumps(value)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream" if stream else "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def attempt(dock, agent: str = "sample", **what) -> dict:
    began = dock.http.post(f"/agents/{agent}/trial", json={"practice": True, **what})
    assert began.status_code == 200, began.text
    done = wait_until(lambda: (job := dock.http.get(f"/agents/{agent}/trial").json()["trial"]) and not job["running"] and job, 90)
    assert done, json.dumps(dock.http.get(f"/agents/{agent}/trial").json(), indent=2)
    return done["results"][0]


@pytest.mark.parametrize("kind", KINDS)
def test_a_run_is_played_again_without_its_model_its_tool_and_its_key(kind, server, tmp_path, request):
    code, entry, example = KINDS[kind]
    request.getfixturevalue({"langgraph": "chat_environment", "python": "openai_agents_environment", **ENVIRONMENTS}[kind])
    folder = write_with(tmp_path / "agents", "sample", code, example, kind, "env: [SHOP_SECRET, MODEL_AT, GEMINI_AT, PAID]\n")
    settings = folder / "agent.yaml"
    settings.write_text(settings.read_text().replace("agent:build", entry))
    till, paid = Till(), tmp_path / "paid"
    dock = server({"DOCK_EDIT": "1", "SHOP_SECRET": "the-real-key", "MODEL_AT": f"{till.url}/v1", "GEMINI_AT": till.url, "PAID": str(paid)})
    assert "It is paid 5" in (said := reply_of(dock.send("sample", "c1", "Pay five"))), said
    assert paid.read_text() == "paid " and till.asked >= 2
    till.close()

    [run] = dock.http.get("/agents/sample/runs").json()["runs"]
    found = attempt(dock, run=run["id"])
    assert found["passed"] and found["output"] == said and found["played"]["used"] == found["played"]["of"] >= 3, json.dumps(found, indent=2)
    assert found["usage"] is None and found["cost"] is None
    assert paid.read_text() == "paid ", "the tool must not run"

    kept = dock.http.post("/agents/sample/tests", json={"run": run["id"], "has": ["paid 5"], "uses": ["pay"], "judge": "It is polite"})
    assert kept.status_code == 200, kept.text
    [test] = kept.json()["tests"]
    assert "the-real-key" not in (folder / test["practice"]).read_text()
    checked = attempt(dock, tests=True)
    assert checked["passed"], json.dumps(checked, indent=2)

    # A person makes the tool fail, and says what the model would answer then.
    about = "/agents/sample/tests/practice"
    answers = dock.http.get(about, params={"file": test["practice"]}).json()["answers"]
    assert [one["kind"] for one in answers[:3]] == ["model", "tool", "model"], json.dumps(answers, indent=2)
    answers[1] |= {"failed": True, "gave": "The till is closed"}
    for one in answers[2:]:
        one["gave"] = {"text": "Sorry, no luck"}
    assert dock.http.put(about, json={"file": test["practice"], "answers": answers}).status_code == 200
    found = attempt(dock, tests=True)
    if kind in ("adk", "langgraph"):  # an error in a tool ends their runs
        assert not found["passed"] and "The till is closed" in found["why"], json.dumps(found, indent=2)
    else:
        assert not found["passed"] and "Sorry" in found["output"] and found["why"] == 'The reply does not have "paid 5"', json.dumps(found, indent=2)
    assert paid.read_text() == "paid "


GOES_OUT = """
import os
import urllib.request

def run(message, context):
    context.step("Look")
    if message == "out":
        urllib.request.urlopen("https://example.com")
    if message == "key":
        return os.environ["SHOP_SECRET"]
    return context.use("shop_look", what=message)
"""


def test_nothing_goes_out_and_what_is_missing_is_said(server, tmp_path):
    folder = write_python(tmp_path / "agents")
    (folder / "agent.yaml").write_text("name: Sample\nframework: python\nentry: agent:run\nenv: [SHOP_SECRET]\n" + MCP, encoding="utf-8")
    (folder / "agent.py").write_text(GOES_OUT, encoding="utf-8")
    dock = server({"DOCK_EDIT": "1", "SHOP_KEY": "k", "SHOP_SECRET": "the-real-key"})
    said = reply_of(dock.send("sample", "c1", "tea"))
    [run] = dock.http.get("/agents/sample/runs").json()["runs"]
    assert attempt(dock, run=run["id"])["output"] == said
    dock.http.post("/agents/sample/tests", json={"run": run["id"]})
    [test] = yaml.safe_load((folder / "tests.yaml").read_text())

    without = {name: value for name, value in dock.environment.items() if name != "SHOP_SECRET"}
    done = subprocess.run([sys.executable, "-m", "dock", "test", "sample", "--practice"], env=without, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and done.stdout.splitlines() == ["ok      tea", "1 of 1 passed"], done.stdout + done.stderr

    def with_message(text: str) -> dict:
        (folder / "tests.yaml").write_text(yaml.safe_dump([{**test, "message": text}]))
        return attempt(dock, tests=True)

    out = with_message("out")
    assert not out["passed"] and any("example.com" in why for why in [out["why"], *out["also"]]), out
    assert with_message("key")["output"] == "sk-practice"
    (folder / "agent.py").write_text(GOES_OUT.replace("return context.use(", "context.use('shop_look', what='x'); return context.use("), encoding="utf-8")
    twice = with_message("tea")
    assert not twice["passed"] and "used shop_look more often" in twice["why"], twice
    (folder / "tests.yaml").write_text(yaml.safe_dump([{**test, "practice": "../../secret.json"}]))
    assert dock.http.get("/agents/sample/tests").json()["problem"]


def kept(text="", *calls, after=("hi",)) -> dict:
    return {"kind": "model", "name": "m", "gave": {"text": text, "calls": [{"name": name, "arguments": given} for name, given in calls]}, "like": [mark(one) for one in after]}


def test_each_form_is_read_by_the_library_of_its_provider(openai_agents_environment):
    """The library of OpenAI itself reads what stands in for its models, whole and in pieces. Run where it is installed."""
    code = f"""
import sys
sys.path.insert(0, {str(WORKER.parent)!r})
import _dock_practice
answers = {[kept("Hello", ("pay", {"amount": 5})) for _ in range(4)] + [kept("second", after=("a", "b")), kept("first", after=("a",))]!r}
_dock_practice.use(answers)
from openai import BadRequestError, OpenAI
client = OpenAI(api_key="x")
ask = dict(model="m", messages=[{{"role": "user", "content": "hi"}}])
one = client.chat.completions.create(**ask).choices[0]
assert one.message.content == "Hello" and one.message.tool_calls[0].function.arguments == '{{"amount": 5}}' and one.finish_reason == "tool_calls"
pieces = [p.choices[0].delta for p in client.chat.completions.create(**ask, stream=True) if p.choices]
assert "".join(p.content or "" for p in pieces) == "Hello" and [p for p in pieces if p.tool_calls]
whole = client.responses.create(model="m", input="hi")
assert whole.output_text == "Hello" and whole.output[1].name == "pay"
with client.responses.stream(model="m", input="hi") as events:
    kinds = [e.type for e in events]
    assert events.get_final_response().output_text == "Hello" and "response.function_call_arguments.done" in kinds
say = lambda *texts: client.chat.completions.create(model="m", messages=[{{"role": "user", "content": t}} for t in texts]).choices[0].message.content
assert say("a") == "first" and say("a", "b") == "second"  # by what was asked, not by the order
assert client.embeddings.create(model="e", input=["x", "y"], dimensions=8).data[1].embedding == client.embeddings.create(model="e", input="y", dimensions=8).data[0].embedding
try:
    say("a")
except BadRequestError as problem:
    assert "more often" in str(problem)
else:
    raise SystemExit("no answer was left")
"""
    python = EXAMPLES / "help-desk/.venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    done = subprocess.run([python, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-3000:]
