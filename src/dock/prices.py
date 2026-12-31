"""What models cost: US dollars for a million tokens. See docs/limits.md.

Usual models ship with their prices as of AS_OF; a price set by the person (page, /price, or DOCK_PRICES) always counts first. Nothing is asked from a provider.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import secrets
from dataclasses import asdict, dataclass
from pathlib import Path

from dock import system

log = logging.getLogger("dock")

FILE = ".prices.json"  # with a dot, as the state of an agent begins with its id
MILLION = 1_000_000
MOST = 500
DATED = re.compile(r"-(?:\d{4}-\d{2}-\d{2}|\d{8})$")
AS_OF = "2026-12-31"


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cached: float | None = None  # for what the provider knew already; None: the same as input

    def cost(self, usage: dict) -> float:
        cached = min(usage.get("cached_tokens") or 0, usage["input_tokens"])
        known = self.input if self.cached is None else self.cached
        return ((usage["input_tokens"] - cached) * self.input + cached * known + (usage.get("output_tokens") or 0) * self.output) / MILLION


# US dollars for a million tokens as of AS_OF. DeepSeek is at peak; off-peak is half.
SHIPPED: dict[str, Price] = {
    "deepseek-flash": Price(0.3, 1.2, 0.006),
    "deepseek-v4-pro": Price(1.32, 3.96, 0.044),
    "gpt-4o-mini": Price(0.15, 0.6, 0.075),
    "gpt-4o": Price(2.5, 10.0, 1.25),
    "gpt-4.1": Price(2.0, 8.0, 0.5),
    "gpt-4.1-mini": Price(0.4, 1.6, 0.1),
    "gpt-5": Price(1.25, 10.0, 0.125),
    "gpt-5-mini": Price(0.25, 2.0, 0.025),
    "gpt-5-nano": Price(0.05, 0.4, 0.01),
    "gpt-5.4-mini": Price(0.75, 4.5, 0.075),
    "gpt-5.4-nano": Price(0.2, 1.25, 0.02),
    "claude-haiku-5-5": Price(0.1, 0.5, 0.01),
    "claude-sonnet-5-5": Price(2.0, 10.0, 0.1),
    "claude-sonnet-5-6": Price(2.0, 10.0, 0.1),
    "claude-opus-5-5": Price(4.0, 20.0, 0.2),
    "claude-opus-5-6": Price(4.0, 20.0, 0.2),
    "gemini-2.5-flash": Price(0.3, 2.5, 0.03),
    "gemini-2.5-flash-lite": Price(0.1, 0.4, 0.01),
    "gemini-2.5-pro": Price(1.25, 10.0, 0.125),
    "gemini-3.1-pro-preview": Price(2.0, 12.0, 0.2),
    "gemini-3.1-flash-lite-preview": Price(0.25, 1.5, 0.025),
}


def _candidates(model: str) -> tuple[str, str, str]:
    name = model.strip().lower()
    short = re.split(r"[/:]", name)[-1]
    return name, short, DATED.sub("", short)


def read(value) -> Price:
    """Raises ValueError with one sentence."""
    def number(name: str, needed: bool) -> float | None:
        one = value.get(name)
        if one is None and not needed:
            return None
        if isinstance(one, bool) or not isinstance(one, int | float) or not 0 <= one < math.inf:
            raise ValueError("A price is a number of US dollars for a million tokens, 0 or more")
        return one

    return Price(number("input", True), number("output", True), number("cached", False))


def typed(text: str) -> dict[str, Price]:
    """`DOCK_PRICES`: deepseek-flash=0.3/0.5/0.03, gpt-x=1/2. Input, output, and what was cached."""
    found = {}
    for one in filter(None, (part.strip() for part in text.split(","))):
        name, _, numbers = one.partition("=")
        try:
            some = [float(number) for number in numbers.split("/")]
            found[name.strip().lower()] = read(dict(zip(("input", "output", "cached"), some, strict=False)))
            if not name.strip() or len(some) not in (2, 3):
                raise ValueError
        except ValueError:
            raise ValueError("DOCK_PRICES must look like deepseek-flash=0.3/0.5/0.03: dollars for a million tokens of input, output, and cached input") from None
    return found


class Prices:
    def __init__(self) -> None:
        self.saved: dict[str, Price] = {}
        self.given: dict[str, Price] = {}  # what agent-dock was started with
        self.unknown: dict[str, None] = {}  # models that were asked and have no price, in their order
        self.path: Path | None = None

    def open(self, state_dir: Path) -> None:
        self.__init__()
        self.path = state_dir / FILE
        self.given = typed(os.environ.get("DOCK_PRICES", ""))
        try:
            self.saved = {name: read(price) for name, price in json.loads(self.path.read_text(encoding="utf-8")).items()}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError):
            log.exception("The saved prices could not be read")

    def custom(self, model: str | None) -> Price | None:
        """Only what the person set (on the page, with /price, or DOCK_PRICES), never the shipped list."""
        if not model:
            return None
        candidates = _candidates(model)
        for source in (self.saved, self.given):
            for one in candidates:
                if found := source.get(one):
                    return found
        return None

    def of(self, model: str | None) -> Price | None:
        """Also for a model with its provider in front, such as deepseek/deepseek-flash, or with the date of its version."""
        if not model:
            return None
        candidates = _candidates(model)
        for source in (self.saved, self.given, SHIPPED):
            for one in candidates:
                if found := source.get(one):
                    return found
        if len(self.unknown) < MOST:
            self.unknown[candidates[1]] = None
        return None

    def listed(self) -> dict:
        known = {**{name: ("start", price) for name, price in self.given.items()}, **{name: ("page", price) for name, price in self.saved.items()}}
        return {
            "prices": [{"model": name, **asdict(price), "from": where} for name, (where, price) in sorted(known.items())],
            "unknown": [name for name in list(self.unknown) if self.of(name) is None],
            "shipped": [{"model": name, **asdict(price)} for name, price in sorted(SHIPPED.items()) if name not in known],
            "as_of": AS_OF,
        }

    def put(self, model, value: dict) -> None:
        if not isinstance(model, str) or not (name := model.strip().lower()) or len(name) > 200 or not name.isprintable():
            raise ValueError("Name the model")
        if name not in self.saved and len(self.saved) >= MOST:
            raise ValueError(f"More than {MOST} prices is too many")
        self._write({**self.saved, name: read(value)})

    def remove(self, model) -> None:
        if model not in self.saved:
            raise ValueError("This price was not set on the page")
        self._write({name: price for name, price in self.saved.items() if name != model})

    def _write(self, saved: dict[str, Price]) -> None:
        partial = self.path.with_name(f"{FILE}.{secrets.token_hex(6)}")
        try:
            partial.write_text(json.dumps({name: asdict(price) for name, price in saved.items()}, ensure_ascii=False, indent=1), encoding="utf-8")
            system.retry(os.replace, partial, self.path)
        finally:
            partial.unlink(missing_ok=True)
        self.saved = saved


prices = Prices()  # one for the program, as the keys are
