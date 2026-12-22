"""Streams its reply word by word from a fake model, after one other step."""

from typing import Annotated, TypedDict

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.graph import END, START, StateGraph, add_messages


class State(TypedDict):
    messages: Annotated[list, add_messages]


def think(state: State):
    return {}


async def answer(state: State):
    people = [m.content for m in state["messages"] if m.type == "human"]
    model = GenericFakeChatModel(messages=iter([AIMessage(content=f"Message {len(people)}: {people[-1]}")]))
    return {"messages": [await model.ainvoke(state["messages"])]}


builder = StateGraph(State)
builder.add_node("think", think)
builder.add_node("answer", answer)
builder.add_edge(START, "think")
builder.add_edge("think", "answer")
builder.add_edge("answer", END)
