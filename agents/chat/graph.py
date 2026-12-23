from typing import Annotated, TypedDict

from langchain_core.runnables import RunnableConfig
from langchain_deepseek import ChatDeepSeek
from langgraph.graph import END, START, StateGraph, add_messages


class State(TypedDict):
    messages: Annotated[list, add_messages]


async def model(state: State, config: RunnableConfig):
    name = config["configurable"].get("model", "deepseek-flash")
    llm = ChatDeepSeek(model=name, stream_usage=True)  # reads DEEPSEEK_API_KEY
    return {"messages": [await llm.ainvoke(state["messages"])]}


builder = StateGraph(State)
builder.add_node("model", model)
builder.add_edge(START, "model")
builder.add_edge("model", END)
