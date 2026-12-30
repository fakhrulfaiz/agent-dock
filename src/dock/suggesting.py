"""Tests that a coding agent suggests for an agent. It reads the copy and answers with a list; a person takes what is good. See docs/tests.md.

It does so in a conversation of its own, so the coding agent that changes the code later does not know these tests. Nothing is saved here, and what it
changed in the copy meanwhile is taken back.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from dock import cases
from dock.agents import Agent
from dock.files import FileProblem
from dock.helper import Helper, texts
from dock.mending import BUSY, MINUTES, Mender
from dock.process import AgentError
from dock.ways import Wrong

log = logging.getLogger("dock")

MONEY = 0.25  # US dollars, at most
MOST = 8
LONGEST = 60_000  # characters of the answer that are read
WISH = 2_000  # characters a person can ask for
WHY = 200
WORKING = "The coding agent is thinking of tests. Stop that first"
FIELDS = ("message", "has", "lacks", "uses", "avoids", "returns", "judge")
REQUEST = """Suggest tests for this agent. This time you repair nothing and change no file: read the code, then answer. Do not run the agent.

A test is one message to the agent, sent in a new conversation, and what must be true of its reply. Suggest {fewest} to {most}, each for something else: what the
agent is for, each way its code can go, input that is empty, odd or out of its field, and a mistake that would hurt. Write messages as a person would really send them{form}.

Check only what every good reply has. A model words things differently each time, so prefer a number, a name or a step that must run to a whole sentence, and leave a
check out when you are not sure. What the code does now can be wrong: test what the agent should do.
A test runs the agent for real. Suggest no message that makes it send, buy, publish or delete something outside itself.

Your whole answer is a JSON list and nothing else. Each item has:
- "why": what it finds out, in a few words
- "message": the message
- "has": words the reply must have, and "lacks": words it must not have; capital letters do not matter
- "uses": names of nodes or tools that must run, and "avoids": those that must not, exactly as in the code
{more}Leave out what a test does not need."""


def request(agent: Agent, wish: str) -> str:
    more = ""
    if agent.returns:
        more += '- "returns": fields of the object it answers with, and the values they must have\n'
    if agent.judge:
        more += '- "judge": one sentence about what a good reply does, for a model to decide. Only where words cannot say it\n'
    form = ". The message is JSON text with the fields under `takes` in agent.yaml" if agent.takes else ""
    asked = REQUEST.format(fewest=4, most=MOST, form=form, more=more)
    return f"{asked}\n\nWhat the person wants tested above all:\n{wish}" if wish else asked


def listed(text: str) -> list | None:
    """The list in an answer, also with words or a fence around it."""
    decoder = json.JSONDecoder()
    for start in re.finditer(r"\[\s*[{\]]", text):
        try:
            found, _ = decoder.raw_decode(text, start.start())
        except (ValueError, RecursionError):
            continue
        if isinstance(found, list) and all(isinstance(one, dict) for one in found):
            return found
    return None


def understood(text: str, agent: Agent, known: set[str]) -> list[dict] | None:
    """The tests in an answer, each with `why`. What is no proper test, or is there already, is left out. None when there is no list."""
    found = listed(text)
    if found is None:
        return None
    tests, seen = [], {one.strip().casefold() for one in known}
    for one in found:
        given = {name: one[name] for name in FIELDS if one.get(name)}
        if not agent.returns:
            given.pop("returns", None)
        if not agent.judge:
            given.pop("judge", None)
        if isinstance(given.get("message"), dict | list):  # JSON that was not put into text
            given["message"] = json.dumps(given["message"], ensure_ascii=False)
        try:
            test = cases.case(given)
        except FileProblem:
            continue
        if (key := test.message.strip().casefold()) in seen:
            continue
        seen.add(key)
        why = " ".join(one["why"].split())[:WHY] if isinstance(one.get("why"), str) else ""
        tests.append({"why": why, "test": {"has": [], "lacks": [], **test.written()}})
    return tests[:MOST]


@dataclass
class Job:
    running: bool = True
    why: str = ""  # it gave no tests
    by: str = ""
    cost: float | None = None
    conversation: str = ""
    tests: list[dict] = field(default_factory=list)
    task: asyncio.Task | None = None

    def for_page(self) -> dict:
        return {name: getattr(self, name) for name in ("running", "why", "by", "cost", "tests")}


class Suggester:
    """The latest suggestions for each agent, in memory."""

    failed = "No tests could be suggested for agent %s"

    def __init__(self, mender: Mender, helper: Helper, change: Callable[..., Awaitable]) -> None:
        self.mender, self.helper, self.change = mender, helper, change
        self.jobs: dict[str, Job] = {}

    def running(self, agent_id: str) -> bool:
        job = self.jobs.get(agent_id)
        return job is not None and job.running

    def state(self, agent_id: str) -> dict | None:
        job = self.jobs.get(agent_id)
        return job.for_page() if job else None

    def start(self, agent: Agent, wish: str) -> dict:
        return self.begin(agent, Job(), lambda job: self._suggest(job, agent, wish), WORKING)

    def begin(self, agent: Agent, job, work: Callable, working: str) -> dict:
        """`work` returns why it came to nothing, or nothing."""
        if self.mender.closed:
            raise FileProblem("agent-dock is ending", 503)
        if self.running(agent.id):
            raise FileProblem(working, 409)
        if self.mender.running(agent.id) or self.helper.busy(agent):
            raise FileProblem(BUSY, 409)
        if self.helper.state(agent)["choice"] is None:
            raise FileProblem("There is no coding agent on this computer. Add one under New agent first")
        self.jobs[agent.id] = job
        job.task = asyncio.create_task(self._work(job, agent, work))
        return job.for_page()

    async def stop(self, agent_id: str) -> None:
        """Ends it, and waits until nothing of it runs."""
        if self.running(agent_id):
            job = self.jobs[agent_id]
            if not job.task.cancelling():
                job.task.cancel()
            await asyncio.wait([job.task])

    def forget(self, agent_id: str) -> None:
        self.jobs.pop(agent_id, None)

    async def close(self) -> None:
        await asyncio.gather(*(self.stop(agent_id) for agent_id in list(self.jobs)))

    async def _work(self, job, agent: Agent, work: Callable) -> None:
        try:
            job.why = await work(job)
        except asyncio.CancelledError:
            job.why = "Stopped"
        except (FileProblem, AgentError, Wrong) as problem:
            job.why = str(problem)
        except Exception:
            log.exception(self.failed, agent.id)
            job.why = "agent-dock could not go on. Its log says why"
        finally:
            job.running = False

    async def _suggest(self, job: Job, agent: Agent, wish: str) -> str:
        """Returns why there are no tests, or nothing."""
        coding = await self.change(self.helper.load, None, agent.id)  # which brings the copy up to date too
        job.by = f"{coding.name}, {coding.model}" if coding.model else coding.name
        copy = self.helper.copy_of(agent)
        before = {path: one["text"] for path, one in (await asyncio.to_thread(texts, copy)).items()}
        entry = await self.helper.host(agent)
        try:
            state, said = await self.mender.ask(job, agent, entry, MONEY, request(agent, wish), "tests", LONGEST)
        finally:
            await self.change(self.helper.restore, agent, before)
        if state == "limit":
            return f"It reached the limit of ${MONEY:.2f}"
        if state == "late":
            return f"The coding agent took longer than {MINUTES} minutes"
        if state == "cancelled":
            return "Stopped"
        short = said if len(said) <= 300 else f"{said[:300]}…"
        if state != "completed":
            return f"The coding agent {'asks' if state == 'input_required' else 'did not finish'}: {short}"
        known = {one.message for one in (await asyncio.to_thread(cases.read, agent.directory))[0]}
        found = understood(said, agent, known)
        if found is None:
            return f"Its answer has no tests: {short}" if short else "It gave no answer"
        job.tests = found
        return "" if found else "It found no test that is not there already"
