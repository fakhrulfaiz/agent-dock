"""One small agent of every kind, all with the same behaviour, for tests/test_contract.py.

The first word of the message says what it does: `slow` takes a second, `hang` a minute, `boom` fails, `crash` ends the
process, `give` gives the file chart.png. It notes `start <message>` in the file `lines`, does one step called Work and answers `got <message>`.
"""

from __future__ import annotations

import os
import shutil
import sys
import textwrap
from pathlib import Path

from helpers import write_agent, write_crew, write_with

# The fixture that installs the packages of a kind, for those that need more than the service has.
ENVIRONMENTS = {"crewai": "crew_environment", "adk": "adk_environment", "pydantic-ai": "pydantic_ai_environment", "openai-agents": "openai_agents_environment"}
HERE = "http://127.0.0.1:1"  # until the port of the service is known

ACT = """
import asyncio, os, sys, time

def note(line):
    while True:  # one at a time: on Windows two that write at once lose a line
        try:
            os.close(os.open("lines.lock", os.O_CREAT | os.O_EXCL))
            break
        except (FileExistsError, PermissionError):
            time.sleep(0.01)
    with open("lines", "a") as f:
        f.write(line + "\\n")
    os.unlink("lines.lock")

def act(text, sleep=time.sleep):
    note(f"start {text}")
    if text.startswith("boom"):
        raise ValueError("it broke")
    if text.startswith("crash"):
        os._exit(3)
    if text.startswith("give"):
        with open("chart.png", "wb") as f:
            f.write(b"\\x89PNG\\r\\n\\x1a\\n and more")
        if "dock_tools" in sys.modules:
            sys.modules["dock_tools"].give_file_and_wait("chart.png")
    return sleep(1 if text.startswith("slow") else 60 if text.startswith("hang") else 0)
"""

LANGGRAPH = """
from typing import TypedDict
from langgraph.graph import END, START, StateGraph
from act import act, asyncio

class State(TypedDict):
    text: str

async def work(state):
    await act(state["text"], asyncio.sleep)
    return {"text": "got " + state["text"]}

builder = StateGraph(State)
builder.add_node("Work", work)
builder.add_edge(START, "Work")
builder.add_edge("Work", END)
"""

CREWAI = """
from crewai import Agent, Crew, Task
from crewai.events.types.llm_events import LLMCallType
from crewai.llms.base_llm import BaseLLM, llm_call_context
from act import act

class Fake(BaseLLM):
    def call(self, messages, *args, from_task=None, **kwargs):
        text = from_task.description.split(": ", 1)[1]
        with llm_call_context():  # as real ones do
            self._emit_call_started_event([{"role": "user", "content": text}], from_task=from_task)
            act(text)
            answer = f"Thought: done\\nFinal Answer: got {text}"
            self._emit_call_completed_event(answer, LLMCallType.LLM_CALL, from_task=from_task)
        return answer

def build(model=None):
    worker = Agent(role="Work", goal="g", backstory="b", llm=Fake(model="fake"))
    return Crew(agents=[worker], tasks=[Task(description="Do: {message}", expected_output="text", agent=worker)])
"""

ADK = """
from google.adk.agents import LlmAgent
from google.adk.models import BaseLlm, LlmResponse
from google.genai import types
from act import act, asyncio

class Fake(BaseLlm):
    async def generate_content_async(self, request, stream=False):
        text = request.contents[-1].parts[-1].text
        await act(text, asyncio.sleep)
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=f"got {text}")]))

def build():
    return LlmAgent(name="Work", model=Fake(model="fake"))
"""

PYDANTIC_AI = """
from pydantic_ai import Agent
from pydantic_ai.models.function import FunctionModel
from act import act, asyncio

async def answer(messages, info):
    text = messages[-1].parts[-1].content
    await act(text, asyncio.sleep)
    yield f"got {text}"

def build():
    return Agent(FunctionModel(stream_function=answer), name="Work")
"""

OPENAI_AGENTS = """
from agents import Agent, Model
from agents.testing import ModelStep, ScriptedModel, assistant_message
from act import act, asyncio

async def answer(call):
    text = call.input[-1]["content"]
    await act(text, asyncio.sleep)
    return [assistant_message(f"got {text}")]

class Fake(Model):
    model = "fake"

    async def get_response(self, *args, **more):
        return await ScriptedModel([ModelStep.respond(answer)]).get_response(*args, **more)

    def stream_response(self, *args, **more):
        return ScriptedModel([ModelStep.respond(answer)]).stream_response(*args, **more)

def build():
    return Agent(name="Work", model=Fake())
"""

PYTHON = """
from act import act

def run(message, context):
    context.step("Work", message)
    act(message)
    context.gave({"said": f"got {message}"})
    return f"got {message}" + "".join(open(file["path"]).read() for file in context.files)
"""

# It speaks the messages itself, as in docs/any-language.md, and leaves out all that may be left out.
PROGRAM = """
import json, sys, threading
from act import act

def send(**message):
    print(json.dumps(message), flush=True)

def work(run, text, files):
    send(type="step", run=run, id="1", node="Work", got=text)
    try:
        act(text)
        if text.startswith("give"):
            send(type="file", run=run, path="chart.png")
        text += "".join(open(file["path"]).read() for file in files)
        send(type="node", run=run, id="1", state="done", gave=f"got {text}")
        send(type="done", run=run, reply=f"got {text}")
    except Exception as error:
        send(type="error", run=run, message=str(error))

print("This is not a message")
for line in sys.stdin:
    asked = json.loads(line)
    if asked["op"] == "load":
        send(type="loaded", ok=True, protocol=1)
    elif asked["op"] == "run":
        threading.Thread(target=work, args=(asked["run"], asked["messages"][0]["text"], asked["messages"][0].get("files", [])), daemon=True).start()
"""


def write_langgraph(agents: Path) -> Path:
    return write_agent(agents, "sample", LANGGRAPH)


def write_crewai(agents: Path) -> Path:
    return write_crew(agents, "sample", CREWAI)


def write_adk(agents: Path) -> Path:
    return write_with(agents, "sample", ADK, "language-desk", "adk")


def write_openai_agents(agents: Path) -> Path:
    return write_with(agents, "sample", OPENAI_AGENTS, "help-desk", "openai-agents")


def write_pydantic_ai(agents: Path) -> Path:
    return write_with(agents, "sample", PYDANTIC_AI, "reminders", "pydantic-ai")


def write_python(agents: Path) -> Path:
    directory = agents / "sample"
    directory.mkdir(parents=True)
    (directory / "agent.yaml").write_text("framework: python\nentry: agent:run\n", encoding="utf-8")
    (directory / "agent.py").write_text(PYTHON, encoding="utf-8")
    return directory


def write_program(agents: Path) -> Path:
    directory = agents / "sample"
    directory.mkdir(parents=True)
    (directory / "agent.yaml").write_text(f"framework: program\ncommand: '\"{sys.executable}\" agent.py'\n", encoding="utf-8")
    (directory / "agent.py").write_text(PROGRAM, encoding="utf-8")
    return directory


def write_acp(agents: Path) -> Path:
    return write_coding(agents, "sample")


def write_a2a(agents: Path) -> Path:
    """The agent itself is beside it in the same service, which stands for another one. `tests/test_contract.py` writes the address."""
    write_python(agents).rename(agents / "there")
    directory = agents / "sample"
    directory.mkdir()
    (directory / "agent.yaml").write_text(f"framework: a2a\nurl: {HERE}/agents/there\ntoken: THERE_TOKEN\n", encoding="utf-8")
    return directory


def works_in(directory: Path) -> Path:
    """Where the code of the sample is."""
    there = directory.with_name("there")
    return there if there.is_dir() else directory


def write_coding(agents: Path, agent_id: str, extra: str = "", program: str = "opencode") -> Path:
    directory = agents / agent_id
    directory.mkdir(parents=True)
    (directory / "agent.yaml").write_text(f"name: {agent_id.title()}\nframework: acp\nprogram: {program}\n{extra}", encoding="utf-8")
    return directory


def fake_programs(folder: Path, *names: str, script: str = "fake_acp.py") -> dict[str, str]:
    """Puts stand-ins for coding agents on the PATH; returns the variables for the service."""
    folder.mkdir(exist_ok=True)
    fake = Path(__file__).with_name(script)
    if sys.platform != "win32" and folder.name != ".bin" and script == "fake_acp.py":  # as real ones are, so that a fence finds all of it
        folder = folder / "node_modules/.bin"
        folder.mkdir(parents=True, exist_ok=True)
        fake = Path(shutil.copy(fake, folder.parent))
    for name in names:
        if sys.platform == "win32":
            (folder / f"{name}.cmd").write_text(f'@"{sys.executable}" "{fake}" %*\n', encoding="utf-8")
        else:
            (folder / name).write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n', encoding="utf-8")
            (folder / name).chmod(0o755)
    return {"PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"}


WRITE = {"a2a": write_a2a, "acp": write_acp, "langgraph": write_langgraph, "crewai": write_crewai, "adk": write_adk, "pydantic-ai": write_pydantic_ai, "openai-agents": write_openai_agents, "python": write_python, "program": write_program}


def write_sample(kind: str, agents: Path) -> Path:
    directory = WRITE[kind](agents)
    (works_in(directory) / "act.py").write_text(textwrap.dedent(ACT), encoding="utf-8")
    return directory
