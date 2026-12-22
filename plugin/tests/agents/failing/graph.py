from typing import TypedDict

from langgraph.graph import END, START, StateGraph


class State(TypedDict):
    request: str
    answer: str


def work(state: State):
    if "fail" in state["request"]:
        raise RuntimeError("The invoice could not be read\nsecond line of detail")
    return {"answer": f"Fine: {state['request']}"}


builder = StateGraph(State)
builder.add_node("work", work)
builder.add_edge(START, "work")
builder.add_edge("work", END)
