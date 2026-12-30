"""What a chat in the terminal costs, and the limit a person sets for each chat there."""

from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path

from dock import system
from dock.limits import dollars
from dock.prices import prices


class Purse:
    """The limit is one for all chats of this program, in US dollars for each."""

    def __init__(self, file: Path) -> None:
        self.file = file

    @property
    def limit(self) -> float | None:
        try:
            return float(json.loads(self.file.read_text(encoding="utf-8"))["chat"])
        except FileNotFoundError:
            return None

    def set(self, amount: float | None) -> None:
        if amount is None:
            self.file.unlink(missing_ok=True)
            return
        partial = self.file.with_suffix(".new")
        partial.write_text(json.dumps({"chat": amount}), encoding="utf-8")
        system.retry(os.replace, partial, self.file)

    def problem(self, paid: float, model: str | None) -> str | None:
        """Why this chat may not go on."""
        if (limit := self.limit) is None:
            return None
        if prices.of(model) is None:
            return f"There is no price for {model}, so the limit of ${dollars(limit)} cannot be checked. Set the price with /price, or /limit off"
        return f"This chat has reached its limit of ${dollars(limit)}. /limit sets another one" if paid >= limit else None


def amount(text: str) -> float | None:
    """What a person typed after /limit. None: no limit. Raises ValueError."""
    if text.lower() in ("off", "none", "no"):
        return None
    if not re.fullmatch(r"\$?\s*\d+([.,]\d+)?", text) or not (found := float(text.lstrip("$ ").replace(",", "."))) > 0 or math.isinf(found):
        raise ValueError("Write an amount in US dollars, such as /limit 2, or /limit off")
    return found


def price(text: str) -> dict:
    """What a person typed after /price: input, output, and cached input when that differs. Raises ValueError."""
    try:
        some = [float(one) for one in re.split(r"[\s/]+", text.replace("$", "").strip())]
    except ValueError:
        some = []
    if len(some) not in (2, 3):
        raise ValueError("Write US dollars for a million tokens of input, output, and cached input when that differs: /price 0.3 0.5 0.03")
    return dict(zip(("input", "output", "cached"), some, strict=False))


def cost(by: dict[str, dict | None], model: str | None) -> float | None:
    """Of the tokens by the name each model gives itself. One that has no price of its own counts as the chosen one."""
    total = 0.0
    for name, usage in by.items():
        if usage and (known := prices.of(name) or prices.of(model)):
            total += known.cost({"input_tokens": 0, **usage})
        elif usage:
            return None
    return total
