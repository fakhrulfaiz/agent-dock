"""Finished runs as traces for another tool, over OTLP: only to the address a person sets in DOCK_TRACES_URL. See docs/traces.md."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from collections.abc import Callable
from urllib.parse import unquote, urlsplit

import httpx

from dock import __version__

log = logging.getLogger("dock")

WAITING = 200  # runs that wait to be sent; more are left out, as traces must never slow an agent down
FAILED = {"failed", "stopped", "cancelled"}


def identity(*parts: str, size: int) -> str:
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:size]


def attributes(values: dict) -> list[dict]:
    kinds = {bool: "boolValue", int: "intValue", float: "doubleValue"}
    # Whole numbers are texts in the JSON of OTLP, as they may be larger than JSON can hold.
    return [{"key": key, "value": {kinds.get(type(v), "stringValue"): str(v) if type(v) is int else v}} for key, v in values.items() if v not in (None, "")]


def nano(seconds: float) -> str:
    return str(int(seconds * 1e9))


def said(role: str, text: str) -> str:
    return json.dumps([{"role": role, "parts": [{"type": "text", "content": text}]}], ensure_ascii=False)


def spans(agent_id: str, name: str, run: dict, words: bool) -> list[dict]:
    """The run, then its steps. Names and times only, unless `words`: what people wrote, and what went in and out of steps when that is recorded."""
    usage, caller = run["usage"] or {}, run["caller"] or {}
    trace, root = identity(caller.get("trace") or run["id"], size=32), identity(run["id"], "run", size=16)
    about = {
        "gen_ai.operation.name": "invoke_agent", "gen_ai.agent.id": agent_id, "gen_ai.agent.name": name, "gen_ai.conversation.id": run["context"],
        "gen_ai.request.model": run["model"], "gen_ai.usage.input_tokens": usage.get("input_tokens"), "gen_ai.usage.output_tokens": usage.get("output_tokens"),
        "gen_ai.usage.cache_read.input_tokens": usage.get("cached_tokens"), "agent_dock.status": run["status"], "agent_dock.version": run["version"], "agent_dock.asked_by": caller.get("agent"),
    }
    if words:
        about |= {"gen_ai.input.messages": said("user", run["message"] or ""), "gen_ai.output.messages": said("assistant", run["output"] or "")}

    def one(span: str, parent: str, title: str, started: float, ended: float, state: str, more: dict, problem: str = "") -> dict:
        return {"traceId": trace, "spanId": span, **({"parentSpanId": parent} if parent else {}), "name": title, "kind": 1, "startTimeUnixNano": nano(started), "endTimeUnixNano": nano(max(started, ended)),
                "attributes": attributes(more), "status": {"code": 2, **({"message": problem} if problem else {})} if state in FAILED else {}}

    above = identity(caller["run"], "run", size=16) if caller.get("trace") else ""  # of the agent that asked for it
    found = [one(root, above, f"invoke_agent {name}", run["started"], run["ended"], run["status"], about, (run["output"] or "") if words and run["status"] == "failed" else "")]
    known = {step["id"] for step in run["steps"]}
    for step in run["steps"]:
        parent = identity(run["id"], step["parent"], size=16) if step.get("parent") in known else root
        more = {"agent_dock.step": step.get("path"), "agent_dock.state": step["state"], **({"input.value": step.get("got"), "output.value": step.get("gave")} if words else {})}
        found.append(one(identity(run["id"], step["id"], size=16), parent, step["name"], step["started"], step["started"] + step.get("seconds", 0), step["state"], more))
    return found


class Traces:
    def __init__(self, address: str, headers: dict[str, str], words: bool) -> None:
        self.address, self.headers, self.words = address, headers, words
        self.waiting: asyncio.Queue[list[dict]] = asyncio.Queue(WAITING)
        self.quiet = False  # a problem is said once, until it works again

    @classmethod
    def from_env(cls) -> Traces | None:
        address = os.environ.get("DOCK_TRACES_URL")
        if not address:
            return None
        if urlsplit(address).scheme not in ("http", "https") or not urlsplit(address).hostname:
            raise SystemExit("DOCK_TRACES_URL must be an address such as http://localhost:4318/v1/traces")
        headers = {}
        for one in filter(str.strip, os.environ.get("DOCK_TRACES_HEADERS", "").split(",")):
            name, equals, value = one.partition("=")
            if not equals:
                raise SystemExit("DOCK_TRACES_HEADERS must look like Name=value, with commas between several")
            headers[name.strip()] = unquote(value.strip())
        return cls(address, headers, os.environ.get("DOCK_TRACES_TEXT") == "1")

    def of(self, agent_id: str, name: Callable[[], str]) -> Callable[[dict], None]:
        """What the ledger of an agent calls with each run that has ended."""

        def ended(run: dict) -> None:
            try:
                self.waiting.put_nowait(spans(agent_id, name(), run, self.words))
            except asyncio.QueueFull:
                pass
            except Exception:  # a trace is never worth a run
                log.exception("A run could not be made into a trace")

        return ended

    async def send_forever(self) -> None:
        async with httpx.AsyncClient(timeout=10, headers=self.headers) as http:
            while True:
                found = await self.waiting.get()
                while not self.waiting.empty() and len(found) < 1000:
                    found += self.waiting.get_nowait()
                await self.send(http, found)

    async def send(self, http: httpx.AsyncClient, found: list[dict]) -> None:
        body = {"resourceSpans": [{
            "resource": {"attributes": attributes({"service.name": "agent-dock", "service.version": __version__})}, "scopeSpans": [{"scope": {"name": "agent-dock"}, "spans": found}],
        }]}
        try:
            problem = "" if (answer := await http.post(self.address, json=body)).is_success else f"it answered {answer.status_code}"
        except httpx.HTTPError as error:
            problem = type(error).__name__
        if problem and not self.quiet:
            log.warning("Traces do not reach the address in DOCK_TRACES_URL: %s", problem)
        self.quiet = bool(problem)
