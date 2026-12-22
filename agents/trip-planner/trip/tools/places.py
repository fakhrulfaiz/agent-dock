"""Tools that look things up in the invented data."""

import asyncio
import json
from pathlib import Path

from langchain_core.tools import tool

CITIES = json.loads((Path(__file__).parents[1] / "data" / "cities.json").read_text(encoding="utf-8"))


@tool
async def search_places(city: str, topic: str, most: int) -> str:
    """Finds places for a topic in a city, up to a price."""
    await asyncio.sleep(0.6)
    return json.dumps([[name, price] for name, price in CITIES[city]["places"].get(topic, []) if price <= most])


@tool
async def opening_days(city: str, topic: str) -> str:
    """Says when places for a topic are open."""
    await asyncio.sleep(0.3)
    return "Closed on Mondays" if topic == "museums" else "Open every day"
