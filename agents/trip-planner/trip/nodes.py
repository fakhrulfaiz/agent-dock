"""The steps of the outer graph."""

import asyncio
import re
from typing import Literal

from langgraph.runtime import Runtime
from langgraph.types import Command, Send, interrupt

from trip.state import Trip
from trip.tools.places import CITIES

TOPICS = ("food", "museums", "nature", "music")


def latest(pattern: str, text: str, otherwise: int) -> int:
    found = re.findall(pattern, text)
    return int(found[-1]) if found else otherwise


async def understand(state: Trip):
    text = state["request"].lower()
    return {
        "city": next((city for city in CITIES if city.lower() in text), ""),
        "days": max(1, min(14, latest(r"(\d+)[ -]*day", text, 3))),
        "budget": latest(r"(?:under|below|budget(?: of)?|max) *\$?(\d+)", text, 1000),
        "topics": [t for t in TOPICS if t.rstrip("s") in text] or ["food", "museums"],
        "found": None, "plan": [], "answer": "",
    }


def spread_out(state: Trip):
    """Without a city, asks. Otherwise starts everything at once: two steps, and one research for each topic."""
    if not state["city"]:
        return "ask_city"
    return ["weather", "hotel", *(Send("research", {"city": state["city"], "topic": topic}) for topic in state["topics"])]


async def ask_city(state: Trip) -> Command[Literal["understand"]]:
    city = interrupt(f"Which city? I know {', '.join(CITIES)}.")
    return Command(goto="understand", update={"request": f"{state['request']} {city}"})


async def weather(state: Trip):
    await asyncio.sleep(1)
    return {"weather": CITIES[state["city"]]["weather"]}


async def hotel(state: Trip, runtime: Runtime):
    """The first try always fails, to show that the graph tries again by itself."""
    await asyncio.sleep(0.4)
    if runtime.execution_info.node_attempt == 1:
        raise ConnectionError("The hotel list did not answer")
    return {"hotel": "good", "hotel_price": CITIES[state["city"]]["hotels"]["good"]}


async def combine(state: Trip):
    """Waits for all branches, however long each takes."""
    return {"plan": sorted(state["found"], key=lambda place: (TOPICS.index(place["topic"]), place["price"]))}


def cost(state: Trip) -> int:
    return state["hotel_price"] * state["days"] + sum(place["price"] for place in state["plan"])


async def check_budget(state: Trip) -> Command[Literal["make_cheaper", "approve"]]:
    can_save = state["hotel"] == "good" or any(place["price"] for place in state["plan"])
    return Command(goto="make_cheaper" if cost(state) > state["budget"] and can_save else "approve")


async def make_cheaper(state: Trip):
    """Saves in one place, then the budget is checked again."""
    await asyncio.sleep(0.3)
    if state["hotel"] == "good":
        return {"hotel": "simple", "hotel_price": CITIES[state["city"]]["hotels"]["simple"]}
    dearest = max(state["plan"], key=lambda place: place["price"])
    return {"plan": [place for place in state["plan"] if place != dearest]}


def written(state: Trip) -> str:
    total = cost(state)
    return "\n".join([
        f"{state['city']}, {state['days']} days. The weather: {state['weather']}.",
        f"- Hotel: {state['hotel']}, {state['hotel_price']} USD a night",
        *(f"- {place['topic'].capitalize()}: {place['name']}, {place['price']} USD" for place in state["plan"]),
        f"Total: {total} USD" + (f", over your budget of {state['budget']} USD" if total > state["budget"] else ""),
    ])


async def approve(state: Trip) -> Command[Literal["understand", "finish"]]:
    reply = interrupt(f"{written(state)}\n\nIs this good? Say yes, no, or what to change, such as \"add music\" or \"under 300\".").strip()
    word = reply.lower().rstrip(".!")
    if word in ("yes", "y", "ok"):
        return Command(goto="finish", update={"answer": f"Your trip is ready.\n\n{written(state)}"})
    if word in ("no", "n"):
        return Command(goto="finish", update={"answer": "Nothing was planned."})
    return Command(goto="understand", update={"request": f"{state['request']}, {reply}"})


async def finish(state: Trip):
    return {"answer": f"{state['answer']}\n\nThe places and prices are invented." if state["plan"] else state["answer"]}
