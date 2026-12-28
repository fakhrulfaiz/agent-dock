"""Plan and execute: a plan of steps, one step at a time, a second look at the plan after each, then the answer."""

import os
import re
from typing import Annotated, NotRequired, TypedDict

from langchain_core.messages import HumanMessage, RemoveMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_deepseek import ChatDeepSeek
from langgraph.graph import END, START, StateGraph, add_messages
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.prebuilt import ToolNode

PROMPT = "You are a careful assistant. You work in small steps and say when you do not know something."

MODEL = "deepseek-flash"
MOST_STEPS = 8  # steps done for one message, at most
MOST_REPLANS = 3  # times the plan may change for one message
MOST_TOOL_ROUNDS = 5  # times one step may use tools
TOOLS = []

PLAN = """Write the plan for the last message of the person as a numbered list, one step on each line, and nothing else.
Few steps: one is enough for a simple message. Each step must be clear without the others."""
EXECUTE = "Do the step you are given, and only that one. Reply with what you found or made, shortly."
REPLAN = """Look at what is done and what is left. Reply with one of these, and nothing else:
DONE when what is done is enough to answer the person.
KEEP when the steps that are left are still right.
A numbered list of the steps to do instead, one on each line, when they are not."""
ANSWER = "Answer the last message of the person with what was found in the steps below. Say what could not be done."


class State(TypedDict):
    messages: Annotated[list, add_messages]
    todo: NotRequired[list[str]]  # steps still to do
    done: NotRequired[list[dict]]  # {"step", "result"}
    changes: NotRequired[int]  # times the plan changed
    work: Annotated[list, add_messages]  # the model and its tools within one step


def chat_model(name: str):
    return ChatDeepSeek(model=name, api_key=os.environ["DEEPSEEK_API_KEY"], stream_usage=True)


def model_of(config: RunnableConfig):
    return chat_model(config["configurable"].get("model", MODEL))


def steps_in(text: str) -> list[str]:
    """The lines of a numbered or dashed list."""
    return [m[1] for line in text.splitlines() if (m := re.match(r"\s*(?:\d+[.)]|[-*•])\s+(.*\S)", line))]


def tools_note() -> str:
    """The plan and the answer are written by calls without tools, so they are told what the steps can do."""
    names = "".join(f"\n- {one.name}: {one.description}" for one in TOOLS)
    return f"\n\nThe steps can use these tools:{names}" if TOOLS else ""


def so_far(state: State) -> str:
    done = "\n".join(f"{i}. {one['step']}\n   {one['result']}" for i, one in enumerate(state.get("done") or [], 1))
    return f"Done so far:\n{done or 'nothing yet'}"


def task_of(state: State) -> str:
    return next(m for m in reversed(state["messages"]) if m.type == "human").text


async def plan(state: State, config: RunnableConfig):
    reply = await model_of(config).ainvoke([SystemMessage(f"{PROMPT}\n\n{PLAN}{tools_note()}"), *state["messages"]])
    steps = steps_in(reply.text) or [task_of(state)]
    return {"todo": steps, "done": [], "changes": 0, "work": [RemoveMessage(REMOVE_ALL_MESSAGES)]}


async def execute(state: State, config: RunnableConfig):
    """One call of the model for the first step of the list. It may ask for tools first."""
    llm = model_of(config)
    may_use = bool(TOOLS) and sum(bool(getattr(m, "tool_calls", None)) for m in state["work"]) < MOST_TOOL_ROUNDS
    if may_use:
        llm = llm.bind_tools(TOOLS)
    asked = f"The message of the person:\n{task_of(state)}\n\n{so_far(state)}\n\nYour step:\n{state['todo'][0]}"
    reply = await llm.ainvoke([SystemMessage(f"{PROMPT}\n\n{EXECUTE}"), HumanMessage(asked), *state["work"]])
    if may_use and reply.tool_calls:
        return {"work": [reply]}
    return {
        "todo": state["todo"][1:], "done": [*state["done"], {"step": state["todo"][0], "result": reply.text}],
        "work": [RemoveMessage(REMOVE_ALL_MESSAGES)],
    }


def after_execute(state: State) -> str:
    return "tools" if state["work"] else "replan"


async def replan(state: State, config: RunnableConfig):
    """Finished, or what is left changes. Past a limit the model is not asked."""
    todo, changes = state["todo"], state["changes"]
    if len(state["done"]) >= MOST_STEPS or (changes >= MOST_REPLANS and todo):
        return {"todo": todo}
    left = "\n".join(f"{i}. {step}" for i, step in enumerate(todo, 1))
    asked = f"The message of the person:\n{task_of(state)}\n\n{so_far(state)}\n\nLeft:\n{left or 'nothing'}"
    reply = (await model_of(config).ainvoke([SystemMessage(f"{PROMPT}\n\n{REPLAN}{tools_note()}"), HumanMessage(asked)])).text.strip()
    if reply.split("\n")[0].strip(" .*").upper() == "DONE":
        return {"todo": []}
    new = steps_in(reply)
    if not new or new == todo or changes >= MOST_REPLANS:
        return {"todo": todo}
    return {"todo": new, "changes": changes + 1}


def after_replan(state: State) -> str:
    return "execute" if state["todo"] and len(state["done"]) < MOST_STEPS else "answer"


async def answer(state: State, config: RunnableConfig):
    left = "".join(f"\n- {step}" for step in state["todo"])
    system = SystemMessage(f"{PROMPT}\n\n{ANSWER}{tools_note()}\n\n{so_far(state)}" + (f"\nNot done, as there may be no more steps:{left}" if left else ""))
    return {"messages": [await model_of(config).ainvoke([system, *state["messages"]])]}


builder = StateGraph(State)
builder.add_node("plan", plan)
builder.add_node("execute", execute)
builder.add_node("tools", ToolNode(TOOLS, messages_key="work"))
builder.add_node("replan", replan)
builder.add_node("answer", answer)
builder.add_edge(START, "plan")
builder.add_edge("plan", "execute")
builder.add_conditional_edges("execute", after_execute, {"tools": "tools", "replan": "replan"})
builder.add_edge("tools", "execute")
builder.add_conditional_edges("replan", after_replan, {"execute": "execute", "answer": "answer"})
builder.add_edge("answer", END)
