"""Appends one line to written.txt, then takes a while to answer."""

import asyncio
import os
from typing import TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.graph import END, START, StateGraph


class Counting(BaseChatModel):
    """A model that only reports token counts."""

    @property
    def _llm_type(self):
        return "counting"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        usage = {"input_tokens": 20, "output_tokens": 5, "total_tokens": 25}
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="ok", usage_metadata=usage))])


class State(TypedDict):
    request: str
    answer: str


def write(state: State):
    with open(os.path.join(os.path.dirname(__file__), "written.txt"), "a") as file:
        file.write(" ".join(state["request"].split()) + "\n")
    return {}


async def reply(state: State):
    await asyncio.sleep(4)
    await Counting().ainvoke("count me")
    return {"answer": f"Written: {state['request']}"}


builder = StateGraph(State)
builder.add_node("write", write)
builder.add_node("reply", reply)
builder.add_edge(START, "write")
builder.add_edge("write", "reply")
builder.add_edge("reply", END)
