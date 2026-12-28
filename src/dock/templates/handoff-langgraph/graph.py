"""Hand-off: agents give the whole conversation to each other. The one that has it answers the person, also the next time."""

import os
from typing import Annotated, NotRequired, TypedDict

from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_deepseek import ChatDeepSeek
from langgraph.graph import END, START, StateGraph, add_messages
from langgraph.prebuilt import ToolNode


PROMPT = "You are a careful assistant. You work in small steps and say when you do not know something."
FRONT = "You are the first to talk with the person. You handle greetings and general matters yourself."
FACTS = "You handle questions of fact, sums, dates and times. Use your tools rather than guess."
WRITER = "You write and improve texts."

MODEL = "deepseek-flash"
MOST_HANDOFFS = 2  # times the conversation may change hands for one message
MOST_TOOL_ROUNDS = 5  # times tools may be used for one message
TOOLS = []

PASS_ON = """When the last message is for another agent, call its tool to hand the conversation over, and say nothing else.
Otherwise answer it yourself."""
AGENTS = {"front": "greetings and general matters", "facts": "questions of fact, sums, dates and times", "writer": "writing and improving texts"}


class State(TypedDict):
    messages: Annotated[list, add_messages]
    holder: NotRequired[str]  # who has the conversation


def chat_model(name: str):
    return ChatDeepSeek(model=name, api_key=os.environ["DEEPSEEK_API_KEY"], stream_usage=True)


def model_of(config: RunnableConfig):
    return chat_model(config["configurable"].get("model", MODEL))


def hand_over_tools(mine: str) -> list[dict]:
    """A tool for each other agent. Calling one hands the conversation over."""
    return [
        {"type": "function", "function": {"name": f"hand_to_{name}", "description": f"Hands the conversation to the agent for {what}.", "parameters": {"type": "object", "properties": {}}}}
        for name, what in AGENTS.items() if name != mine
    ]


def since_the_message(messages: list) -> list:
    last = next(i for i in range(len(messages) - 1, -1, -1) if messages[i].type == "human")
    return messages[last + 1:]


async def agent(name: str, role: str, tools: list, state: State, config: RunnableConfig):
    """One turn of the agent that has the conversation: it answers, uses a tool, or hands over."""
    turn = since_the_message(state["messages"])
    handed = sum(m.type == "tool" and str(m.name).startswith("hand_to_") for m in turn)
    used = sum(any(not c["name"].startswith("hand_to_") for c in getattr(m, "tool_calls", None) or []) for m in turn)
    may_use = used < MOST_TOOL_ROUNDS
    offered = [*(tools if may_use else []), *(hand_over_tools(name) if handed < MOST_HANDOFFS else [])]
    llm = model_of(config).bind_tools(offered) if offered else model_of(config)
    reply = await llm.ainvoke([SystemMessage(f"{PROMPT}\n\n{role}\n\n{PASS_ON}"), *state["messages"]])
    to = next((c["name"].removeprefix("hand_to_") for c in reply.tool_calls if c["name"].startswith("hand_to_")), None)
    if to in AGENTS and to != name and handed < MOST_HANDOFFS:
        results = [  # every call needs a result, or a provider refuses the conversation next time
            ToolMessage(f"The conversation is now with {to}." if c["name"] == f"hand_to_{to}" else "Not done: the conversation was handed over.", tool_call_id=c["id"], name=c["name"])
            for c in reply.tool_calls
        ]
        return {"holder": to, "messages": [reply, *results]}
    if reply.tool_calls and not (tools and may_use and to is None):  # past a limit: only its words stay
        reply = AIMessage(reply.text or "I could not finish this.", id=reply.id)
    return {"holder": name, "messages": [reply]}


async def front(state: State, config: RunnableConfig):
    return await agent("front", FRONT, [], state, config)


async def facts(state: State, config: RunnableConfig):
    return await agent("facts", FACTS, TOOLS, state, config)


async def writer(state: State, config: RunnableConfig):
    return await agent("writer", WRITER, [], state, config)


def holder(state: State) -> str:
    return state.get("holder") or "front"


def next_turn(state: State) -> str:
    """A hand-over or a result goes to who has the conversation; a call of a tool to the tools; words end it."""
    last = state["messages"][-1]
    if last.type == "tool":
        return state["holder"]
    return "tools" if last.tool_calls else END


builder = StateGraph(State)
builder.add_node("front", front)
builder.add_node("facts", facts)
builder.add_node("writer", writer)
builder.add_node("tools", ToolNode(TOOLS))
builder.add_conditional_edges(START, holder, {"front": "front", "facts": "facts", "writer": "writer"})
builder.add_conditional_edges("front", next_turn, {"facts": "facts", "writer": "writer", END: END})
builder.add_conditional_edges("facts", next_turn, {"front": "front", "writer": "writer", "tools": "tools", END: END})
builder.add_conditional_edges("writer", next_turn, {"front": "front", "facts": "facts", END: END})
builder.add_edge("tools", "facts")
