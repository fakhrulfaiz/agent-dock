"""Works for a few seconds, then records that it finished. A stopped run records nothing."""

import asyncio
import os
from typing import TypedDict

from langgraph.graph import END, START, StateGraph


class State(TypedDict):
    request: str
    answer: str


async def work(state: State):
    words = state["request"].split()
    seconds = float(words[-1]) if words[-1].replace(".", "").isdigit() else 0
    with open(os.path.join(os.path.dirname(__file__), "log.txt"), "a") as log:
        log.write(f"start {state['request']!r}\n")
    for _ in range(int(seconds * 10)):
        await asyncio.sleep(0.1)
    with open(os.path.join(os.path.dirname(__file__), "log.txt"), "a") as log:
        log.write(f"end {state['request']!r}\n")
    return {"answer": f"Done: {state['request']}"}


builder = StateGraph(State)
builder.add_node("work", work)
builder.add_edge(START, "work")
builder.add_edge("work", END)
