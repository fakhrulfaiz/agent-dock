"""One small agent of every kind, all with the same behaviour, for tests/test_contract.py.

The first word of the message says what it does: `slow` takes a second, `hang` a minute, `boom` fails, `crash` ends the
process. It notes `start <message>` in the file `lines`, does one step called Work and answers `got <message>`.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

from helpers import write_agent, write_crew

ACT = """
import asyncio, os, time

def note(line):
    with open("lines", "a") as f:
        f.write(line + "\\n")

def act(text, sleep=time.sleep):
    note(f"start {text}")
    if text.startswith("boom"):
        raise ValueError("it broke")
    if text.startswith("crash"):
        os._exit(3)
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
from crewai.llms.base_llm import BaseLLM
from act import act

class Fake(BaseLLM):
    def call(self, messages, *args, from_task=None, **kwargs):
        text = from_task.description.split(": ", 1)[1]
        act(text)
        return f"Thought: done\\nFinal Answer: got {text}"

def build(model=None):
    worker = Agent(role="Work", goal="g", backstory="b", llm=Fake(model="fake"))
    return Crew(agents=[worker], tasks=[Task(description="Do: {message}", expected_output="text", agent=worker)])
"""


def write_langgraph(agents: Path) -> Path:
    return write_agent(agents, "sample", LANGGRAPH)


def write_crewai(agents: Path) -> Path:
    return write_crew(agents, "sample", CREWAI)


WRITE = {"langgraph": write_langgraph, "crewai": write_crewai}


def write_sample(kind: str, agents: Path) -> Path:
    directory = WRITE[kind](agents)
    (directory / "act.py").write_text(textwrap.dedent(ACT), encoding="utf-8")
    return directory
