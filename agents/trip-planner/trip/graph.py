"""The outer graph. The steps are in nodes.py, the graph for one topic is in research/graph.py."""

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from trip.nodes import approve, ask_city, check_budget, combine, finish, hotel, make_cheaper, spread_out, understand, weather
from trip.research.graph import research
from trip.state import Trip

builder = StateGraph(Trip)
builder.add_node("understand", understand)
builder.add_node("ask_city", ask_city)
builder.add_node("weather", weather)
builder.add_node("hotel", hotel, retry_policy=RetryPolicy(max_attempts=3, initial_interval=0.3))
builder.add_node("research", research.compile())
builder.add_node("combine", combine, defer=True)
builder.add_node("check_budget", check_budget)
builder.add_node("make_cheaper", make_cheaper)
builder.add_node("approve", approve)
builder.add_node("finish", finish)

builder.add_edge(START, "understand")
builder.add_conditional_edges("understand", spread_out, ["ask_city", "weather", "hotel", "research"])
builder.add_edge("weather", "combine")
builder.add_edge("hotel", "combine")
builder.add_edge("research", "combine")
builder.add_edge("combine", "check_budget")
builder.add_edge("make_cheaper", "check_budget")
builder.add_edge("finish", END)
