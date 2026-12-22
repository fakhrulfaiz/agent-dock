"""What the graphs remember."""

from operator import add
from typing import Annotated, TypedDict

from langgraph.graph import add_messages


class Place(TypedDict):
    topic: str
    name: str
    price: int


def collect(before: list[Place] | None, new: list[Place] | None) -> list[Place]:
    """Joins what the parallel branches found. None starts again with an empty list."""
    return [] if new is None else [*(before or []), *new]


class Trip(TypedDict):
    request: str
    city: str
    days: int
    budget: int
    topics: list[str]
    weather: str
    hotel: str
    hotel_price: int
    found: Annotated[list[Place], collect]
    plan: list[Place]
    answer: str


class Research(TypedDict):
    """The graph inside: one topic in one city. `found` is the part the outer graph gets."""

    city: str
    topic: str
    tries: Annotated[int, add]
    messages: Annotated[list, add_messages]
    found: list[Place]


class ResearchResult(TypedDict):
    found: list[Place]
