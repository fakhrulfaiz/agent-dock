from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt


class State(TypedDict):
    request: str
    summary: str
    answer: str


def read(state: State):
    return {"summary": " ".join(state["request"].split())[:200]}


def ask(state: State):
    reply = interrupt({"question": f"Approve this expense? {state['summary']}", "choices": ["Yes", "No"]})
    verdict = "Approved" if reply.strip().lower() in ("y", "yes") else "Rejected"
    return {"answer": f"{verdict}: {state['summary']}"}


builder = StateGraph(State)
builder.add_node("read", read)
builder.add_node("ask", ask)
builder.add_edge(START, "read")
builder.add_edge("read", "ask")
builder.add_edge("ask", END)
