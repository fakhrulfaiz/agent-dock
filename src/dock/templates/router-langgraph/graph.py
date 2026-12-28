"""Router: one short call picks the specialist, and only that one answers."""

import os
from typing import Annotated, NotRequired, TypedDict

from langchain_core.messages import RemoveMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_deepseek import ChatDeepSeek
from langgraph.graph import END, START, StateGraph, add_messages
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.prebuilt import ToolNode


PROMPT = "You are a careful assistant. You work in small steps and say when you do not know something."
FACTS = "You answer questions of fact and work out sums. Use your tools rather than guess, and give the result first."
WRITING = "You write and improve texts. Reply with the text itself, in the tone that fits."
TALK = "You chat with the person: warm and short."

MODEL = "deepseek-flash"
MOST_TOOL_ROUNDS = 5  # times the facts specialist may use tools for one message
TOOLS = []

ROUTE = """Which specialist is right for the last message of the person? Reply with one word, and nothing else:
facts: a question of fact, a sum, a date or time, something to look up
writing: writing or changing a text
talk: greetings, chat, and all else"""
WAYS = ("facts", "writing", "talk")


class State(TypedDict):
    messages: Annotated[list, add_messages]
    way: NotRequired[str]
    work: Annotated[list, add_messages]  # the facts specialist and its tools


def chat_model(name: str):
    return ChatDeepSeek(model=name, api_key=os.environ["DEEPSEEK_API_KEY"], stream_usage=True)


def model_of(config: RunnableConfig):
    return chat_model(config["configurable"].get("model", MODEL))


async def route(state: State, config: RunnableConfig):
    reply = await model_of(config).ainvoke([SystemMessage(ROUTE), *state["messages"]])
    word = reply.text.strip().split(maxsplit=1)[0].strip(" .:*\"'").lower() if reply.text.strip() else ""
    return {"way": word if word in WAYS else "talk", "work": [RemoveMessage(REMOVE_ALL_MESSAGES)]}


def chosen(state: State) -> str:
    return state["way"]


async def facts(state: State, config: RunnableConfig):
    llm = model_of(config)
    may_use = bool(TOOLS) and sum(bool(getattr(m, "tool_calls", None)) for m in state["work"]) < MOST_TOOL_ROUNDS
    if may_use:
        llm = llm.bind_tools(TOOLS)
    reply = await llm.ainvoke([SystemMessage(f"{PROMPT}\n\n{FACTS}"), *state["messages"], *state["work"]])
    if may_use and reply.tool_calls:
        return {"work": [reply]}
    reply.tool_calls = []  # one that asks for tools past the limit must not stay in the conversation
    reply.additional_kwargs.pop("tool_calls", None)
    return {"messages": [reply], "work": [RemoveMessage(REMOVE_ALL_MESSAGES)]}


def after_facts(state: State) -> str:
    return "tools" if state["work"] else END


async def writing(state: State, config: RunnableConfig):
    return {"messages": [await model_of(config).ainvoke([SystemMessage(f"{PROMPT}\n\n{WRITING}"), *state["messages"]])]}


async def talk(state: State, config: RunnableConfig):
    return {"messages": [await model_of(config).ainvoke([SystemMessage(f"{PROMPT}\n\n{TALK}"), *state["messages"]])]}


builder = StateGraph(State)
builder.add_node("route", route)
builder.add_node("facts", facts)
builder.add_node("tools", ToolNode(TOOLS, messages_key="work"))
builder.add_node("writing", writing)
builder.add_node("talk", talk)
builder.add_edge(START, "route")
builder.add_conditional_edges("route", chosen, {"facts": "facts", "writing": "writing", "talk": "talk"})
builder.add_conditional_edges("facts", after_facts, {"tools": "tools", END: END})
builder.add_edge("tools", "facts")
builder.add_edge("writing", END)
builder.add_edge("talk", END)
