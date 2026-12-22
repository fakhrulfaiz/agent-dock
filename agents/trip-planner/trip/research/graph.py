"""The graph inside: searches with tools, and searches again with a higher price when it finds too little."""

import json
import uuid

from langchain_core.messages import AIMessage
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode

from trip.state import Research, ResearchResult
from trip.tools.places import opening_days, search_places


async def choose_tools(state: Research):
    """A model would decide this. Here a rule does, so the example needs no key."""
    first = not state.get("tries")
    about = {"city": state["city"], "topic": state["topic"]}
    calls = [{"name": "search_places", "args": about | {"most": 20 if first else 100}, "id": str(uuid.uuid4())}]
    if first:
        calls.append({"name": "opening_days", "args": about, "id": str(uuid.uuid4())})
    return {"messages": [AIMessage("", tool_calls=calls)], "tries": 1}


async def read_results(state: Research):
    latest = [m for m in state["messages"] if m.type == "tool" and m.name == "search_places"][-1]
    return {"found": [{"topic": state["topic"], "name": name, "price": price} for name, price in json.loads(latest.content)]}


def enough(state: Research) -> str:
    return "enough" if len(state["found"]) >= 2 or state["tries"] >= 2 else "too few"


research = StateGraph(Research, output_schema=ResearchResult)
research.add_node("choose_tools", choose_tools)
research.add_node("tools", ToolNode([search_places, opening_days]))
research.add_node("read_results", read_results)
research.add_edge(START, "choose_tools")
research.add_edge("choose_tools", "tools")
research.add_edge("tools", "read_results")
research.add_conditional_edges("read_results", enough, {"enough": END, "too few": "choose_tools"})
