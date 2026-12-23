"""Run again from a step, for agents that are no graph of LangGraph (tests/test_again.py): their tools, their members and their tasks."""

import pytest

from helpers import reply_of, said, state_of, write_crew, write_with

NOTE = """
from pathlib import Path

def note(line):
    with open("lines", "a") as f:
        f.write(line + "\\n")

def looked(word):
    note(f"look {word}")
    if Path("broken").exists():
        raise ValueError("it broke")
    return f"found {word}"
"""

# The model of each asks for `look` with the message, or for `pay`, and then says what came back and how many messages it knows of.
ADK = NOTE + """
from google.adk.agents import LlmAgent, LoopAgent, ParallelAgent, SequentialAgent
from google.adk.models import BaseLlm, LlmResponse
from google.adk.tools.function_tool import FunctionTool
from google.adk.workflow import START, Workflow
from google.genai import types

class Fake(BaseLlm):
    async def generate_content_async(self, request, stream=False):
        note(f"{self.model} thinks")
        parts = [p for c in request.contents for p in c.parts]
        last, asked = parts[-1], sum(1 for p in parts if p.text and p.text.startswith("tea"))
        if last.text and last.text.startswith("tea") and request.tools_dict:
            name = "pay" if "pay" in last.text else "look"
            part = types.Part(function_call=types.FunctionCall(name=name, args={"word": last.text}))
        elif last.function_response:
            part = types.Part(text=f"{last.function_response.response['result']}, asked {asked}")
        else:
            part = types.Part(text=f"{self.model} knows {sum('knows' in (p.text or '') for p in parts)}")
            if Path("broken").exists() and self.model == "second":
                raise ValueError("it broke")
        yield LlmResponse(content=types.Content(role="model", parts=[part]))

def look(word: str) -> str:
    return looked(word)

def pay(word: str) -> str:
    return "paid"

def build():
    return LlmAgent(name="Work", model=Fake(model="one"), tools=[look, FunctionTool(pay, require_confirmation=True)])

def chain():
    return SequentialAgent(name="all", sub_agents=[LlmAgent(name=name, model=Fake(model=name)) for name in ("first", "second", "third")])

def around():
    return LoopAgent(name="all", max_iterations=2, sub_agents=[LlmAgent(name=name, model=Fake(model=name)) for name in ("first", "second")])

def middle(node_input):
    note("middle")
    return "from the middle"

def flow():
    return Workflow(name="all", edges=[(START, LlmAgent(name="first", model=Fake(model="first")), middle, LlmAgent(name="second", model=Fake(model="second")))])

def beside():
    return ParallelAgent(name="all", sub_agents=[LlmAgent(name=name, model=Fake(model=name)) for name in ("first", "second")])

def inside():
    return SequentialAgent(name="all", sub_agents=[LlmAgent(name="Work", model=Fake(model="one"), tools=[look]), LlmAgent(name="first", model=Fake(model="first"))])
"""

PYDANTIC_AI = NOTE + """
from pydantic_ai import Agent, Tool
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

async def answer(messages, info):
    note("one thinks")
    last = messages[-1].parts[-1]
    if last.part_kind == "user-prompt":
        name = "pay" if "pay" in last.content else "look"
        yield {0: DeltaToolCall(name=name, json_args='{"word": "%s"}' % last.content, tool_call_id=f"c{len(messages)}")}
    else:
        yield f"{last.content}, asked {sum(p.part_kind == 'user-prompt' for m in messages for p in m.parts)}"

def look(word: str) -> str:
    return looked(word)

def pay(word: str) -> str:
    return "paid"

def build():
    return Agent(FunctionModel(stream_function=answer), name="Work", tools=[look, Tool(pay, requires_approval=True)])
"""

OPENAI_AGENTS = NOTE + """
from agents import Agent, Model, function_tool
from agents.testing import ModelStep, ScriptedModel, assistant_message, function_call

class Fake(Model):
    def __init__(self, model):
        self.model = model

    def answer(self, call):
        note(f"{self.model} thinks")
        last, asked = call.input[-1], sum(i.get("role") == "user" for i in call.input)
        word = last.get("content") if last.get("role") == "user" else ""
        if call.handoffs:
            return [function_call(call.handoffs[0].tool_name, {}, call_id=f"c{len(call.input)}")]
        if word:
            return [function_call("pay" if "pay" in word else "look", {"word": word}, call_id=f"c{len(call.input)}")]
        if "assistant" in last["output"] and Path("broken").exists():
            raise ValueError("it broke")
        return [assistant_message(f"{last['output'] if 'assistant' not in last['output'] else self.model}, asked {asked}")]

    async def get_response(self, *args, **more):
        return await ScriptedModel([ModelStep.respond(self.answer)]).get_response(*args, **more)

    def stream_response(self, *args, **more):
        return ScriptedModel([ModelStep.respond(self.answer)]).stream_response(*args, **more)

@function_tool(failure_error_function=None)
def look(word: str) -> str:
    return looked(word)

@function_tool(needs_approval=True)
def pay(word: str) -> str:
    return "paid"

def build():
    return Agent(name="Work", model=Fake("one"), tools=[look, pay])

def desk():
    return Agent(name="first", model=Fake("first"), handoffs=[Agent(name="second", model=Fake("second"))])
"""

CREW = NOTE + """
from crewai import Agent, Crew, Task
from crewai.llms.base_llm import BaseLLM

class Fake(BaseLLM):
    def call(self, messages, *args, from_task=None, from_agent=None, **kwargs):
        note(f"{from_agent.role} thinks")
        if from_agent.role == "second" and Path("broken").exists():
            raise ValueError("it broke")
        known = [word for word in ("first said tea", "second said tea") if word in str(messages)]
        return f"Thought: done\\nFinal Answer: {from_agent.role} said {from_task.description.split(': ')[1]} after {len(known)}"

def build():
    members = [Agent(role=role, goal="g", backstory="b", llm=Fake(model="fake")) for role in ("first", "second", "third")]
    crew = Crew(agents=members, tasks=[Task(description="Do: {message}", expected_output="text", agent=one) for one in members])
    crew.before_kickoff_callbacks.append(lambda inputs: {"message": inputs["message"] + "!"})
    return crew
"""


CREW_WITH_MORE = CREW.replace("def build", "def plain") + """
from crewai.tasks.conditional_task import ConditionalTask
from pydantic import BaseModel

class Word(BaseModel):
    word: str

def never(output):
    note("decides")
    return False

def build():
    one = Agent(role="first", goal="g", backstory="b", llm=Fake(model="fake"))
    crew = Crew(agents=[one], tasks=[
        Task(name="object", description="Do: {message}", expected_output="text", agent=one, output_pydantic=Word, guardrail=lambda output: (True, Word(word="tea"))),
        ConditionalTask(name="maybe", description="Do: {message}", expected_output="text", agent=one, condition=never),
        Task(name="last", description="Do: {message}", expected_output="text", agent=one)])
    crew.after_kickoff_callbacks.append(lambda result: note(str([one.pydantic and one.pydantic.word for one in result.tasks_output])) or result)
    return crew
"""


class Sample:
    def __init__(self, server, directory):
        self.lines_file, self.broken, self.directory = directory / "lines", directory / "broken", directory
        self.dock = server({"DOCK_EDIT": "1"})

    def send(self, context, text, **more):
        """(the task, what it did)"""
        before = len(self.lines())
        return self.dock.send("one", context, text, **more), self.lines()[before:]

    def again(self, context, run, name, last=True):
        found = [s["id"] for s in run["steps"] if s["name"] == name]
        return self.send(context, "", again={"run": run["id"], "step": found[-1 if last else 0]})

    def lines(self):
        return self.lines_file.read_text(encoding="utf-8").splitlines() if self.lines_file.exists() else []

    def latest(self):
        found = self.dock.http.get("/agents/one/runs").json()["runs"][0]
        return self.dock.http.get(f"/agents/one/runs/{found['id']}").json()

    def broke(self, context, text):
        """A run that failed, whose cause is gone."""
        self.broken.touch()
        task, _ = self.send(context, text)
        self.broken.unlink()
        assert state_of(task) == "FAILED" and said(task).endswith("it broke")
        return self.latest()


def write(kind, tmp_path, entry="build"):
    code, example = {"adk": (ADK, "language-desk"), "pydantic-ai": (PYDANTIC_AI, "reminders"), "openai-agents": (OPENAI_AGENTS, "help-desk")}[kind]
    directory = write_with(tmp_path / "agents", "one", code, example, kind)
    about = directory / "agent.yaml"
    about.write_text(about.read_text(encoding="utf-8").replace("agent:build", f"agent:{entry}"), encoding="utf-8")
    return directory


@pytest.fixture(params=["adk", "pydantic-ai", "openai-agents"])
def one(request, server, tmp_path):
    request.getfixturevalue({"adk": "adk_environment", "pydantic-ai": "pydantic_ai_environment", "openai-agents": "openai_agents_environment"}[request.param])
    return Sample(server, write(request.param, tmp_path))


def test_a_tool_runs_again_without_asking_the_model_for_it(one):
    assert reply_of(one.send("c", "tea one")[0]) == "found tea one, asked 1"
    failed = one.broke("c", "tea two")
    assert [s["again"] for s in failed["steps"] if s["name"] == "look"] == [True]

    task, did = one.again("d", failed, "look")
    assert reply_of(task) == "found tea two, asked 2" and did == ["look tea two", "one thinks"]
    latest = one.latest()
    assert latest["message"] == "tea two" and latest["origin"] == {"run": failed["id"], "context": "c", "step": "look"}

    # From what ran again, once more, and from the agent itself: the message anew, with the conversation before it.
    task, did = one.again("e", latest, "look")
    assert reply_of(task) == "found tea two, asked 2" and did == ["look tea two", "one thinks"]
    task, did = one.again("f", failed, "Work")
    assert reply_of(task) == "found tea two, asked 2" and did == ["one thinks", "look tea two", "one thinks"]
    for context in ("d", "f"):  # each goes on by itself
        assert reply_of(one.send(context, "tea three")[0]) == "found tea three, asked 3"


def test_a_tool_that_asked_asks_again(one):
    task, _ = one.send("c", "tea pay")
    assert state_of(task) == "INPUT_REQUIRED"
    assert reply_of(one.send("c", "yes", task_id=task["id"])[0]) == "paid, asked 1"
    answered = one.latest()
    task, did = one.again("d", answered, "pay")
    assert state_of(task) == "INPUT_REQUIRED" and "pay" in said(task) and did == []
    assert one.latest()["message"] == "tea pay"
    assert reply_of(one.send("d", "yes", task_id=task["id"])[0]) == "paid, asked 1"


@pytest.mark.usefixtures("adk_environment")
def test_a_chain_of_adk_goes_on_in_the_middle(server, tmp_path):
    one = Sample(server, write("adk", tmp_path, "chain"))
    failed = one.broke("c", "tea")
    task, did = one.again("d", failed, "second")
    assert reply_of(task) == "third knows 2" and did == ["second thinks", "third thinks"]
    assert [s["name"] for s in one.latest()["steps"]] == ["second", "third"]
    assert reply_of(one.send("d", "tea")[0]) == "third knows 5"


@pytest.mark.usefixtures("adk_environment")
def test_a_loop_of_adk_goes_on_in_its_round(server, tmp_path):
    one = Sample(server, write("adk", tmp_path, "around"))
    one.send("c", "tea")
    run = one.latest()
    assert one.again("d", run, "second")[1] == ["second thinks"]
    assert one.again("e", run, "second", last=False)[1] == ["second thinks", "first thinks", "second thinks"]


@pytest.mark.usefixtures("adk_environment")
def test_a_tool_inside_a_chain_of_adk(server, tmp_path):
    one = Sample(server, write("adk", tmp_path, "inside"))
    task, did = one.again("d", one.broke("c", "tea"), "look")
    assert reply_of(task) == "first knows 0" and did == ["look tea", "one thinks", "first thinks"]


@pytest.mark.usefixtures("adk_environment")
def test_a_workflow_of_adk_goes_on_with_a_node(server, tmp_path):
    one = Sample(server, write("adk", tmp_path, "flow"))
    failed = one.broke("c", "tea")
    task, did = one.again("d", failed, "second")
    assert reply_of(task) == "second knows 0" and did == ["second thinks"]
    task, did = one.again("e", one.latest(), "second")
    assert reply_of(task) == "second knows 0" and did == ["second thinks"]
    assert [s["name"] for s in one.latest()["steps"]] == ["second"]
    task, did = one.again("f", failed, "middle")
    assert reply_of(task) == "second knows 0" and did == ["middle", "second thinks"]
    assert one.again("g", failed, "first")[1] == ["first thinks", "middle", "second thinks"]
    assert reply_of(one.send("d", "tea")[0]) == "second knows 0"


@pytest.mark.usefixtures("adk_environment")
def test_agents_of_adk_side_by_side_run_again_together(server, tmp_path):
    one = Sample(server, write("adk", tmp_path, "beside"))
    one.send("c", "tea")
    task, did = one.again("d", one.latest(), "second")
    assert sorted(did) == ["first thinks", "second thinks"] and reply_of(task) == "first knows 0\n\nsecond knows 0"


@pytest.mark.usefixtures("openai_agents_environment")
def test_the_agent_that_took_over_goes_on(server, tmp_path):
    one = Sample(server, write("openai-agents", tmp_path, "desk"))
    task, did = one.again("d", one.broke("c", "tea"), "second")
    assert reply_of(task) == "second, asked 1" and did == ["second thinks"]


@pytest.mark.usefixtures("crew_environment")
def test_a_crew_begins_with_a_later_task(server, tmp_path):
    one = Sample(server, write_crew(tmp_path / "agents", "one", CREW))
    failed = one.broke("c", "tea")
    task, did = one.again("d", failed, "second")
    assert reply_of(task) == "third said tea! after 2" and did == ["second thinks", "third thinks"]
    latest = one.latest()
    assert latest["message"] == "tea" and [s["name"] for s in latest["steps"]] == ["second", "third"]
    assert one.again("e", latest, "third")[1] == ["third thinks"]
    code = one.directory / "crew.py"
    code.write_text(code.read_text(encoding="utf-8").replace('"first", "second"', '"second", "first"'), encoding="utf-8")
    assert said(one.again("f", failed, "second")[0]) == "What came before this step is no longer there, or the agent has changed too much"


@pytest.mark.usefixtures("crew_environment")
def test_a_crew_knows_objects_and_tasks_it_left_out(server, tmp_path):
    one = Sample(server, write_crew(tmp_path / "agents", "one", CREW_WITH_MORE))
    task, did = one.send("c", "tea")
    assert did == ["first thinks", "decides", "first thinks", "['tea', None, None]"], said(task)
    run = one.latest()
    assert one.dock.send("one", "d", "", again={"run": run["id"], "step": run["steps"][-1]["id"]})
    assert one.lines()[len(did):] == ["first thinks", "['tea', None, None]"]
