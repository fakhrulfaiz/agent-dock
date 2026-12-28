"""Supervisor: one agent gives tasks to workers one at a time, reads their reports, and answers the person itself."""

import os
import re
from typing import Annotated, NotRequired, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_deepseek import ChatDeepSeek
from langgraph.graph import END, START, StateGraph, add_messages
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.prebuilt import ToolNode


PROMPT = "You are a careful assistant. You work in small steps and say when you do not know something."
RESEARCH = "You find things out and work out sums. Use your tools rather than guess. Report what you found, shortly."
WRITE = "You write texts. Report the text itself."
CHECK = "You check what was reported or written. Report exactly what is wrong, or that nothing is."

MODEL = "deepseek-flash"
MOST_ROUNDS = 5  # tasks given for one message, at most
MOST_TOOL_ROUNDS = 5  # times one research task may use tools
TOOLS = []

SUPERVISE = """You lead three workers: research (finds things out, with tools), write (writes a text), check (finds faults).
They see only the task you give and the reports so far, not the conversation.
To give one of them a task, reply with one line: the name, a colon and the task, such as
research: find the price of one box
When you can answer the person, reply with the answer itself and nothing else. Answer a simple message at once."""
NOW = "No more tasks can be given. Answer the person now with what was reported, and say what could not be done."
TASK = r"\s*\**(research|write|check)\**\s*:\s*(.+)"


class State(TypedDict):
    messages: Annotated[list, add_messages]
    of: NotRequired[str]  # the message that the reports are for
    worker: NotRequired[str]  # who has a task; empty when the answer was given
    task: NotRequired[str]
    reports: NotRequired[list[str]]
    work: Annotated[list, add_messages]  # the researcher and its tools


def chat_model(name: str):
    return ChatDeepSeek(model=name, api_key=os.environ["DEEPSEEK_API_KEY"], stream_usage=True)


def model_of(config: RunnableConfig):
    return chat_model(config["configurable"].get("model", MODEL))

def tools_note() -> str:
    """For a call without tools, which decides what others do with theirs."""
    names = "".join(f"\n- {one.name}: {one.description}" for one in TOOLS)
    return f"\n\nThe workers have these tools:{names}" if TOOLS else ""


def reported(reports: list[str]) -> str:
    return "Reported so far:\n" + ("\n\n".join(reports) or "nothing yet")


async def supervisor(state: State, config: RunnableConfig):
    """Gives the next task, or answers."""
    new = state.get("of") != state["messages"][-1].id
    reports = [] if new else state["reports"]
    may_give = len(reports) < MOST_ROUNDS
    system = f"{PROMPT}\n\n{SUPERVISE}{tools_note()}\n\n{reported(reports)}" + ("" if may_give else f"\n\n{NOW}")
    reply = (await model_of(config).ainvoke([SystemMessage(system), *state["messages"]])).text.strip()
    seen = {"of": state["messages"][-1].id, "reports": reports, "work": [RemoveMessage(REMOVE_ALL_MESSAGES)]}
    given = re.match(TASK, reply, re.IGNORECASE | re.DOTALL)
    if given and may_give:
        return {**seen, "worker": given[1].lower(), "task": given[2].strip()}
    if given:  # it asks for one more task after the last
        reply = "I could not finish. " + reported(reports)
    return {**seen, "worker": "", "messages": [AIMessage(reply)], "of": ""}


def who(state: State) -> str:
    return state["worker"] or END


def asked(state: State) -> list:
    return [HumanMessage(f"Your task:\n{state['task']}\n\n{reported(state['reports'])}")]


def report(state: State, text: str) -> list[str]:
    return [*state["reports"], f"{state['worker']}, asked to {state['task']}:\n{text}"]


async def research(state: State, config: RunnableConfig):
    llm = model_of(config)
    may_use = bool(TOOLS) and sum(bool(getattr(m, "tool_calls", None)) for m in state["work"]) < MOST_TOOL_ROUNDS
    if may_use:
        llm = llm.bind_tools(TOOLS)
    reply = await llm.ainvoke([SystemMessage(f"{PROMPT}\n\n{RESEARCH}"), *asked(state), *state["work"]])
    if may_use and reply.tool_calls:
        return {"work": [reply]}
    return {"reports": report(state, reply.text), "work": [RemoveMessage(REMOVE_ALL_MESSAGES)]}


def after_research(state: State) -> str:
    return "tools" if state["work"] else "supervisor"


async def write(state: State, config: RunnableConfig):
    reply = await model_of(config).ainvoke([SystemMessage(f"{PROMPT}\n\n{WRITE}"), *asked(state)])
    return {"reports": report(state, reply.text)}


async def check(state: State, config: RunnableConfig):
    reply = await model_of(config).ainvoke([SystemMessage(f"{PROMPT}\n\n{CHECK}"), *asked(state)])
    return {"reports": report(state, reply.text)}


builder = StateGraph(State)
builder.add_node("supervisor", supervisor)
builder.add_node("research", research)
builder.add_node("tools", ToolNode(TOOLS, messages_key="work"))
builder.add_node("write", write)
builder.add_node("check", check)
builder.add_edge(START, "supervisor")
builder.add_conditional_edges("supervisor", who, {"research": "research", "write": "write", "check": "check", END: END})
builder.add_conditional_edges("research", after_research, {"tools": "tools", "supervisor": "supervisor"})
builder.add_edge("tools", "research")
builder.add_edge("write", "supervisor")
builder.add_edge("check", "supervisor")
