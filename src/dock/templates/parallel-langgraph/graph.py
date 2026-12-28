"""Parallel workers: the work is split into parts, a worker does each at the same time, and one answer is made of them."""

import os
import re
from typing import Annotated, NotRequired, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_deepseek import ChatDeepSeek
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph, add_messages
from langgraph.types import Send


PROMPT = "You are a careful assistant. You work in small steps and say when you do not know something."

MODEL = "deepseek-flash"
MOST_PARTS = 4  # parts that one message is split into, at most
MOST_TOOL_ROUNDS = 5  # times one worker may use tools
TOOLS = []

SPLIT = """Split the work for the last message of the person into parts that can be done at the same time, because none needs
the result of another. Reply with a numbered list, one part on each line, and nothing else. Each part must be clear without the others.
One part is right when the work cannot be split. Parts at most: """
WORK = "Do the part you are given, and only that one. Reply with what you found or made, shortly."
JOIN = "Answer the last message of the person with one answer made of the parts below. Say what could not be done."


def gather(have: list | None, new: list | None) -> list:
    """The results of the workers come in one by one. None empties the list for a new message."""
    return [] if new is None else [*(have or []), *new]


class State(TypedDict):
    messages: Annotated[list, add_messages]
    parts: NotRequired[list[str]]
    left: NotRequired[list[str]]  # parts past the limit
    results: Annotated[list, gather]


class Part(TypedDict):
    """What one worker gets."""

    number: int
    part: str
    task: str


def chat_model(name: str):
    return ChatDeepSeek(model=name, api_key=os.environ["DEEPSEEK_API_KEY"], stream_usage=True)


def model_of(config: RunnableConfig):
    return chat_model(config["configurable"].get("model", MODEL))

def tools_note() -> str:
    """For a call without tools, which decides what others do with theirs."""
    names = "".join(f"\n- {one.name}: {one.description}" for one in TOOLS)
    return f"\n\nThe workers have these tools:{names}" if TOOLS else ""


def steps_in(text: str) -> list[str]:
    """The lines of a numbered or dashed list."""
    return [m[1] for line in text.splitlines() if (m := re.match(r"\s*(?:\d+[.)]|[-*•])\s+(.*\S)", line))]


def task_of(state: State) -> str:
    return next(m for m in reversed(state["messages"]) if m.type == "human").text


async def split(state: State, config: RunnableConfig):
    reply = await model_of(config).ainvoke([SystemMessage(f"{PROMPT}\n\n{SPLIT}{MOST_PARTS}{tools_note()}"), *state["messages"]])
    parts = steps_in(reply.text) or [task_of(state)]
    return {"parts": parts[:MOST_PARTS], "left": parts[MOST_PARTS:], "results": None}


def one_worker_each(state: State) -> list[Send]:
    return [Send("worker", {"number": i, "part": part, "task": task_of(state)}) for i, part in enumerate(state["parts"], 1)]


async def worker(part: Part, config: RunnableConfig):
    """A model with tools for one part. When it fails, the other parts are still joined, and this one says that it failed."""
    asked = f"The message of the person:\n{part['task']}\n\nYour part:\n{part['part']}"
    messages = [SystemMessage(f"{PROMPT}\n\n{WORK}"), HumanMessage(asked)]
    tools = {one.name: one for one in TOOLS}
    try:
        for used in range(MOST_TOOL_ROUNDS + 1):
            may_use = bool(tools) and used < MOST_TOOL_ROUNDS
            llm = model_of(config).bind_tools(TOOLS) if may_use else model_of(config)
            reply = await llm.ainvoke(messages)
            if not (may_use and reply.tool_calls):
                break
            messages += [reply, *[await tools[call["name"]].ainvoke(call) for call in reply.tool_calls]]
        result = reply.text
    except GraphBubbleUp:  # a tool that asks the person first
        raise
    except Exception as error:
        result = f"This part could not be done ({type(error).__name__})."
    return {"results": [{"number": part["number"], "part": part["part"], "result": result}]}


async def join(state: State, config: RunnableConfig):
    found = "\n".join(f"{one['number']}. {one['part']}\n   {one['result']}" for one in sorted(state["results"], key=lambda one: one["number"]))
    left = "".join(f"\n- {part}" for part in state["left"])
    system = f"{PROMPT}\n\n{JOIN}\n\nThe parts:\n{found}" + (f"\nNot done, as there may be no more parts:{left}" if left else "")
    return {"messages": [await model_of(config).ainvoke([SystemMessage(system), *state["messages"]])]}


builder = StateGraph(State)
builder.add_node("split", split)
builder.add_node("worker", worker)
builder.add_node("join", join)
builder.add_edge(START, "split")
builder.add_conditional_edges("split", one_worker_each, ["worker"])
builder.add_edge("worker", "join")
builder.add_edge("join", END)
