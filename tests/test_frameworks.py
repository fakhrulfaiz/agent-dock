"""What only Google ADK, Pydantic AI and the OpenAI Agents SDK do: their picture, their questions, and going on after a stop."""

import time

from helpers import EXAMPLES, reply_of, said, state_of, write_with

ADK = """
import asyncio, time
from google.adk.agents import LlmAgent, SequentialAgent, ParallelAgent
from google.adk.models import BaseLlm, LlmResponse
from google.adk.tools.function_tool import FunctionTool
from google.genai import types

class Fake(BaseLlm):
    async def generate_content_async(self, request, stream=False):
        said = [p for c in request.contents for p in c.parts]
        last = said[-1].text or ""
        call = lambda name, **a: LlmResponse(content=types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(name=name, args=a))]))
        if last.startswith("pay"):
            yield call("pay", amount=5)
        elif last.startswith("nap"):
            yield call("nap")
        elif last.startswith("move") and "transfer_to_agent" in request.tools_dict:
            yield call("transfer_to_agent", agent_name="second")
        else:
            words = [f"{self.model} saw ", str(sum(1 for p in said if p.text and p.text.startswith(("pay", "nap", "move", "hi"))))]
            for word in words if stream else []:
                yield LlmResponse(partial=True, content=types.Content(role="model", parts=[types.Part(text=word)]))
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text="".join(words))]),
                              usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=3, candidates_token_count=2))

def pay(amount: int) -> str:
    '''Pays an amount.'''
    return f"paid {amount}"

def nap() -> str:
    '''Sleeps.'''
    time.sleep(30)

def build(model: str | None):
    second = LlmAgent(name="second", model=Fake(model="two"), description="the second")
    return LlmAgent(name="first", model=Fake(model=model or "one"), instruction="Be kind", tools=[FunctionTool(pay, require_confirmation=True), nap], sub_agents=[second])

def flow():
    one = lambda name: LlmAgent(name=name, model=Fake(model=name), output_key=f"{name}_said")
    return SequentialAgent(name="all", sub_agents=[one("plan"), ParallelAgent(name="both", sub_agents=[one("left"), one("right")])])
"""

PYDANTIC_AI = """
from pydantic_ai import Agent, Tool
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

async def answer(messages, info):
    last = messages[-1].parts[-1]
    if last.part_kind == "user-prompt" and last.content.startswith("pay"):
        yield {0: DeltaToolCall(name="pay", json_args='{"amount": 5}', tool_call_id="c")}
    elif last.part_kind == "user-prompt":
        yield "you wrote "
        yield str(sum(p.part_kind == "user-prompt" for m in messages for p in m.parts))
    else:
        yield f"then: {last.content}"

def pay(amount: int) -> str:
    '''Pays an amount.'''
    return f"paid {amount}"

def build():
    return Agent(FunctionModel(stream_function=answer), name="payer", instructions="Be kind", tools=[Tool(pay, requires_approval=True)])
"""


OPENAI_AGENTS = """
import time
from agents import Agent, Model, Usage, function_tool, handoff
from agents.testing import ModelStep, ScriptedModel, assistant_message, function_call

class Fake(Model):
    def __init__(self, model):
        self.model = model

    def answer(self, call):
        last = call.input[-1]
        said = last.get("content") if last.get("role") == "user" else ""
        if said.startswith("pay"):
            made = [assistant_message("Let me see. "), function_call("pay", {"amount": 5}, call_id=f"c{len(call.input)}")]
        elif said == "nap":
            made = [function_call("nap", {}, call_id=f"c{len(call.input)}")]
        elif said == "move" and call.handoffs:
            made = [function_call(call.handoffs[0].tool_name, {}, call_id=f"c{len(call.input)}")]
        elif last.get("type") == "function_call_output" and "assistant" not in last["output"]:
            made = [assistant_message(f"{self.model} then: {last['output']}")]
        else:
            made = [assistant_message(f"{self.model} saw {sum(i.get('role') == 'user' for i in call.input)}")]
        return ModelStep(output=made, usage=Usage(requests=1, input_tokens=3, output_tokens=2, total_tokens=5))

    async def get_response(self, *args, **more):
        return await ScriptedModel([ModelStep.respond(self.answer)]).get_response(*args, **more)

    def stream_response(self, *args, **more):
        return ScriptedModel([ModelStep.respond(self.answer)]).stream_response(*args, **more)

@function_tool(needs_approval=True)
def pay(amount: int) -> str:
    '''Pays an amount.'''
    return f"paid {amount}"

@function_tool
def nap() -> str:
    time.sleep(30)

def build(model: str | None):
    second = Agent(name="second", model=Fake("two"), handoff_description="the second")
    first = Agent(name="first", model=Fake(model or "one"), instructions="Be kind", tools=[pay, nap], handoffs=[handoff(second)])
    second.handoffs.append(first)
    return first
"""


def steps(dock, agent="one", run=0):
    listed = dock.http.get(f"/agents/{agent}/runs").json()["runs"]
    return [(s["path"], s["state"]) for s in dock.http.get(f"/agents/{agent}/runs/{listed[run]['id']}").json()["steps"]]


def test_an_adk_agent_asks_hands_over_and_goes_on_after_a_stop(adk_environment, server, tmp_path):
    write_with(tmp_path / "agents", "one", ADK, "language-desk", "adk", "models: [one, three]\n")
    dock = server()
    graph = dock.http.get("/agents/one/inside").json()["graph"]
    nodes = {n["id"]: n for n in graph["nodes"]}
    assert list(nodes) == ["__start__", "first", "first tools", "second", "__end__"]
    assert nodes["first"]["prompts"] == [{"name": "Instructions", "text": "Be kind"}]
    assert [(t["name"], [(a["name"], a["type"]) for a in t["args"]]) for t in nodes["first tools"]["tools"]] == [("pay", [("amount", "integer")]), ("nap", [])]
    assert ("first", "second") in [(e["from"], e["to"]) for e in graph["edges"]]

    streamed = list(dock.stream("one", "c", "hi"))
    assert "".join(p["text"] for e in streamed if "artifactUpdate" in e for p in e["artifactUpdate"]["artifact"]["parts"]) == "one saw 1"
    asked = dock.send("one", "c", "pay")
    assert state_of(asked) == "INPUT_REQUIRED" and said(asked) == "Allow pay (amount: 5)? (yes or no)"
    assert [one["name"] for one in asked["metadata"]["ask"]["choices"]] == ["Allow", "Do not allow"]  # buttons
    assert steps(dock) == [("first", "waiting"), ("first tools", "waiting")]
    assert reply_of(dock.send("one", "c", "Allow", task_id=asked["id"])) == "one saw 2"
    assert reply_of(dock.send("one", "c", "move")) == "two saw 3"
    assert [path for path, _ in steps(dock)] == ["first", "first tools", "second"]
    assert reply_of(dock.send("one", "new", "hi", model="three")) == "three saw 1"

    napping = dock.stream("one", "new", "nap")
    task = next(napping)["task"]["id"]
    time.sleep(1.5)
    assert reply_of(dock.send("one", "beside", "hi")) == "one saw 1"  # a tool that blocks holds up nobody else
    dock.rpc("one", "CancelTask", {"id": task})
    assert state_of(list(napping)[-1]["statusUpdate"]) == "CANCELED"
    dock.stop()
    assert reply_of(server().send("one", "new", "hi")) == "one saw 2"  # without the message that was stopped


def test_the_flow_of_adk_agents_is_shown_and_reported(adk_environment, server, tmp_path):
    folder = write_with(tmp_path / "agents", "one", ADK, "language-desk", "adk")
    (folder / "agent.yaml").write_text("framework: adk\nentry: agent:flow\n")
    dock = server()
    graph = dock.http.get("/agents/one/inside").json()["graph"]
    assert [(e["from"], e["to"]) for e in graph["edges"]] == [("__start__", "plan"), ("plan", "both"), ("both", "__end__")]
    assert [n["id"] for n in graph["nodes"][2]["graph"]["nodes"]] == ["__start__", "left", "right", "__end__"]
    assert reply_of(dock.send("one", "c", "hi")) == "left saw 1\n\nright saw 1"
    assert sorted(steps(dock)) == [("both", "done"), ("both:left", "done"), ("both:right", "done"), ("plan", "done")]
    run = dock.http.get("/agents/one/runs").json()["runs"][0]["id"]
    after = {}
    for item in dock.http.get(f"/agents/one/runs/{run}/trace").json()["items"]:
        if item["kind"] == "step":
            after[item["name"]] = dock.http.get(f"/agents/one/runs/{run}/trace/{item['id']}").json()["state_after"]
    assert after["plan"] == {"values": {"plan_said": "plan saw 1"}, "changed": {"plan_said": None}} and after["left"]["changed"] == {"left_said": None}


def test_a_pydantic_ai_agent_asks_and_remembers(pydantic_ai_environment, server, tmp_path):
    write_with(tmp_path / "agents", "one", PYDANTIC_AI, "reminders", "pydantic-ai")
    dock = server()
    nodes = {n["id"]: n for n in dock.http.get("/agents/one/inside").json()["graph"]["nodes"]}
    assert nodes["payer"]["prompts"][0]["text"] == "Be kind" and nodes["payer tools"]["tools"][0]["args"][0]["type"] == "integer"
    assert reply_of(dock.send("one", "c", "hi")) == "you wrote 1"
    asked = dock.send("one", "c", "pay")
    assert state_of(asked) == "INPUT_REQUIRED" and said(asked) == "Allow pay (amount: 5)? (yes or no)"
    assert [one["name"] for one in asked["metadata"]["ask"]["choices"]] == ["Allow", "Do not allow"]  # buttons
    dock.stop()
    dock = server()  # the question is still there
    assert reply_of(dock.send("one", "c", "yes", task_id=asked["id"])) == "then: paid 5"
    assert steps(dock)[-1] == ("payer tools", "done")
    assert "denied" in reply_of(dock.send("one", "c", "no", task_id=dock.send("one", "c", "pay")["id"]))
    assert reply_of(dock.send("one", "c", "hi")) == "you wrote 4"


def test_an_agent_of_openai_agents_asks_hands_over_and_goes_on(openai_agents_environment, server, tmp_path):
    write_with(tmp_path / "agents", "one", OPENAI_AGENTS, "help-desk", "openai-agents", "models: [one, three]\n")
    dock = server()
    graph = dock.http.get("/agents/one/inside").json()["graph"]
    nodes = {n["id"]: n for n in graph["nodes"]}
    assert list(nodes) == ["__start__", "first", "first tools", "second", "__end__"]
    assert nodes["first"]["prompts"] == [{"name": "Instructions", "text": "Be kind"}] and nodes["second"]["about"] == "the second"
    assert nodes["first tools"]["tools"][0]["args"][0]["type"] == "integer"
    assert {("first", "second"), ("second", "first")} <= {(e["from"], e["to"]) for e in graph["edges"]}

    assert reply_of(dock.send("one", "c", "hi")) == "one saw 1"
    asked = dock.send("one", "c", "pay")
    assert state_of(asked) == "INPUT_REQUIRED" and said(asked) == "Allow pay (amount: 5)? (yes or no)"
    assert [one["name"] for one in asked["metadata"]["ask"]["choices"]] == ["Allow", "Do not allow"]  # buttons
    assert steps(dock) == [("first", "waiting")]
    dock.stop()
    dock = server()  # the question is still there
    assert reply_of(dock.send("one", "c", "yes", task_id=asked["id"])).endswith("one then: paid 5")
    [answered, question, *_] = dock.http.get("/agents/one/runs").json()["runs"]
    assert answered["output"] == "one then: paid 5" and answered["usage"]["input_tokens"] == question["usage"]["input_tokens"] == 3  # each counts its own
    assert steps(dock) == [("first", "done"), ("first tools", "done")]
    assert "did not allow" in reply_of(dock.send("one", "c", "no", task_id=dock.send("one", "c", "pay")["id"]))
    assert reply_of(dock.send("one", "c", "move")) == "two saw 4"
    assert steps(dock) == [("first", "done"), ("second", "done")]
    assert reply_of(dock.send("one", "c", "hi")) == "two saw 5"  # the one that spoke last goes on
    assert reply_of(dock.send("one", "new", "hi", model="three")) == "three saw 1"

    dock.send("one", "new", "pay")  # nobody answers this one
    napping = dock.stream("one", "beside", "nap")
    task = next(napping)["task"]["id"]
    time.sleep(1.5)
    assert reply_of(dock.send("one", "other", "hi")) == "one saw 1"  # a tool that blocks holds up nobody else
    dock.rpc("one", "CancelTask", {"id": task})
    assert state_of(list(napping)[-1]["statusUpdate"]) == "CANCELED"
    assert reply_of(dock.send("one", "beside", "hi")) == "one saw 1"  # without the message that was stopped


def test_the_examples_load(adk_environment, pydantic_ai_environment, openai_agents_environment, server, tmp_path):
    from helpers import link
    import shutil

    for name in ("language-desk", "reminders", "help-desk"):
        shutil.copytree(EXAMPLES / name, tmp_path / "agents" / name, ignore=shutil.ignore_patterns(".venv", "__pycache__"))
        link(tmp_path / "agents" / name / ".venv", EXAMPLES / name / ".venv")
    dock = server({"DEEPSEEK_API_KEY": "k", "GOOGLE_API_KEY": "k"})
    for name, count in (("language-desk", 5), ("reminders", 4), ("help-desk", 7)):
        inside = dock.http.get(f"/agents/{name}/inside").json()
        assert inside["ok"] and len(inside["graph"]["nodes"]) == count, inside
