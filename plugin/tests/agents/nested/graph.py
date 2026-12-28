"""A graph with another graph as one of its steps."""

import asyncio
from typing import TypedDict

from langgraph.graph import END, START, StateGraph


class State(TypedDict):
    request: str
    answer: str


async def search(state: State):
    await asyncio.sleep(1.1)
    return {"answer": "found"}


def same(state: State):
    return {"answer": state.get("answer") or "none"}


inner = StateGraph(State)
inner.add_node("search", search)
inner.add_node("read", same)
inner.add_edge(START, "search")
inner.add_edge("search", "read")
inner.add_edge("read", END)

builder = StateGraph(State)
builder.add_node("plan", same)
builder.add_node("research", inner.compile())
builder.add_edge(START, "plan")
builder.add_edge("plan", "research")
builder.add_edge("research", END)
