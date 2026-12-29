"""What went in and out of the steps of a run, and of the models and tools in them, as the page shows it: also while the run goes on. See docs/agent-yaml.md."""

from __future__ import annotations

import json
import time

from dock.limits import cost_of

MOST = 1000  # calls of one run
MOST_KEPT = 20_000  # characters of one side of a call
MOST_OF_ALL = 2_000_000  # and of all calls of a run
MOST_OF_STATES = 2_000_000  # and of what changed in the state
KINDS = ("model", "tool")
COUNTS = ("input_tokens", "output_tokens", "cached_tokens")


def message(one: dict) -> dict:
    """Only what the page knows how to show, whoever sent it."""
    calls = [{"name": str(call.get("name")), "arguments": call.get("arguments")} for call in one.get("calls") or () if isinstance(call, dict)]
    skipped = one.get("skipped")
    return {"role": str(one.get("role") or "")[:40], "text": str(one.get("text") or ""), **({"calls": calls} if calls else {}), **({"name": str(one["name"])[:200]} if one.get("name") else {}),
            **({"skipped": skipped} if isinstance(skipped, int) else {})}


def side(value) -> str | list | None:
    if isinstance(value, list) and value and all(isinstance(one, dict) for one in value):
        return [message(one) for one in value]
    text = value if isinstance(value, str) else None if value is None else json.dumps(value, ensure_ascii=False)
    return text and (text if len(text) <= MOST_KEPT else f"{text[:MOST_KEPT]}\n… (the rest was not kept)")


class Calls:
    """The calls of one run."""

    def __init__(self) -> None:
        self.known: dict[str, dict] = {}
        self.size = 0
        self.changes: list[dict] = []  # of the state
        self.room = MOST_OF_STATES

    def take(self, event: dict) -> None:
        """The start or the end of one."""
        now = event["at"] if isinstance(event.get("at"), (int, float)) else time.time()
        key = str(event.get("id"))
        if (one := self.known.get(key)) is None:
            if len(self.known) >= MOST:
                return
            kind = event.get("kind")
            one = self.known[key] = {"id": key, "kind": kind if kind in KINDS else "tool", "name": str(event.get("name") or kind)[:200], "state": "running", "started": now,
                                     **({"parent": str(event["parent"])} if event.get("parent") else {})}
        for name in ("got", "gave"):
            if (value := side(event.get(name))) and self.size < MOST_OF_ALL:
                one[name] = value
                self.size += len(value) if isinstance(value, str) else len(json.dumps(value))
        if (state := event.get("state")) in ("done", "failed", "waiting", "stopped"):
            one |= {"state": state, "seconds": round(max(0, now - one["started"]), 3)}
        if event.get("json") is True and one["kind"] == "tool":
            one["json"] = True
        if isinstance(usage := event.get("usage"), dict):
            one["usage"] = {name: usage[name] if isinstance(usage.get(name), int) else 0 for name in COUNTS}

    def change(self, event: dict) -> None:
        """What became of the state after some steps. When there is no room any more, the rest is left out, as it would not fit together."""
        if self.room < 0:
            return
        one = {"kind": "state", "of": str(event.get("of") or ""), "after": [str(step) for step in event.get("after") or ()],
               **{side: event[side] for side in ("set", "add") if isinstance(event.get(side), dict) and event[side]}}
        self.room -= len(json.dumps(one))
        self.changes.append(one if self.room >= 0 else {"kind": "state", "of": "", "after": [], "cut": True})

    def end(self, state: str) -> list[dict]:
        """All of them, those still open closed with `state`, and the changes of the state."""
        for one in self.known.values():
            if one["state"] == "running":
                one |= {"state": state, "seconds": round(max(0, time.time() - one["started"]), 3)}
        return [*self.known.values(), *self.changes]


def whole(steps: list[dict], calls: list[dict]) -> list[dict]:
    """The steps and the calls, in the order they began."""
    known = {step["id"]: step["started"] for step in steps}
    found = [{**step, "kind": "step"} for step in steps]
    for one in calls:
        above = one.get("parent") if one.get("parent") in known else None
        # The process of the agent notes the time itself, so a call may seem to begin a little before its step.
        found.append({**one, "cost": cost_of(one.get("usage"), one["name"]) if one["kind"] == "model" else None, "parent": above, "started": max(one["started"], known.get(above, 0))})
    return sorted(found, key=lambda one: one["started"])


def state_after(changes: list[dict], step: str = "") -> dict | None:
    """The state after a step, and which fields it changed: a field with how much came at its end, or None for a new value. Without `step`, that at the end of the run."""
    own = [i for i, one in enumerate(changes) if step in one["after"]] if step else [i for i, one in enumerate(changes) if not one["of"] and "cut" not in one]
    if not own:
        return None
    values, changed = {}, {}
    for i, one in enumerate(changes[:own[-1] + 1]):
        if one["of"] != changes[own[0]]["of"]:
            continue
        here = bool(step) and i in own
        for name, value in one.get("set", {}).items():
            values[name] = value
            if here:
                changed[name] = None
        for name, more in one.get("add", {}).items():
            values[name] = [*values[name], *more] if isinstance(values.get(name), list) else more
            if here and changed.get(name, 0) is not None:
                changed[name] = changed.get(name, 0) + len(more)
    return {"values": values, "changed": changed, **({"cut": True} if not step and any("cut" in one for one in changes) else {})} if values else None


def state_before(changes: list[dict], step: str) -> dict:
    """The fields of the state with which a step began."""
    own = next((i for i, one in enumerate(changes) if step in one["after"]), len(changes))
    of = changes[own]["of"] if own < len(changes) else ""
    # What came before a step that never ended is all that there is: nothing follows it.
    before = [{**one, "after": ["before"]} for one in changes[:own] if one["of"] == of]
    return (state_after(before, "before") or {"values": {}})["values"]


def outline(items: list[dict]) -> list[dict]:
    """Without what went in and out, which may be long. `has` names what there is to read."""
    left_out = ("got", "gave", "work", "tries")
    return [{**{name: value for name, value in one.items() if name not in left_out and value is not None}, "has": [name for name in left_out if one.get(name)]} for one in items]
