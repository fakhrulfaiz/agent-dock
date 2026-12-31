"""Set up that repairs: an agent that does not load goes to the coding agent, which works in its copy, and the copy is loaded. See docs/admin-page.md.

One job for each agent, kept in memory, so it goes on when the page is closed. Each try is a new conversation that is told only what it needs, as
the same conversation sent again with every step is what costs. The agent itself does not change: a person saves what was done.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace

from dock import files, quick, waiting
from dock.agents import Agent
from dock.files import FileProblem
from dock.edit import Project
from dock.helper import Helper, texts
from dock.process import AgentError, Inspector
from dock.team import ATTENDED
from dock.ways import Ways, Wrong

log = logging.getLogger("dock")

MOST = 3  # tries
QUICK = 8  # repairs without a coding agent, each for the next thing that was wrong
MONEY = 0.10  # US dollars for all tries of a job
MINUTES = 15  # for one try, so that one whose cost nobody knows ends too
LOOK = 0.5  # seconds between looks at what a try costs so far
SAID = 500  # characters of what the coding agent said or asked
LOCKED = "Set up is repairing this agent. Stop that first"
LIGHT = """While an agent is set up, packages that are big to download (such as torch) and models that run on this computer are not there: stand-ins that do nothing take
their place, so that its graph shows first. The person has them installed later with a button. So do not install or download them yourself, and do not take them
out of the code or of pyproject.toml. Code that needs a real one while it is imported belongs in the function that uses it."""
SAME_AI = "Do not change which AI it asks: the provider and the model stay as they are in its code, also when that key is missing. That is for the person to choose."
BUSY = "The coding agent is busy in Ask. Answer or stop it there first"


def dollars(spent: dict | None) -> float | None:
    """None when nobody knows, as with a subscription."""
    cost = (spent or {}).get("cost")
    return cost["amount"] if cost and cost["currency"] == "USD" else None


WHOLE = """The message above is only where it stopped, and often not the only thing that is wrong. This is a guide, not a fence: a project can be anything, such as a web app, Streamlit,
a bot, a script, a worker or a notebook, in any framework, and what agent-dock read of it is only a hint. Look where you need to, and decide from what you find.
- Begin with README and AGENTS.md when they are there, then follow what is connected: what a person starts, the agent that has work there, and what that one uses. That is the real agent,
  also when an older or a simpler one is easier to load.
- When the entry is only a guess and that is another agent, make it the entry. When it needs something to be made first, such as a model, a database or settings, write a small file that
  makes it as the project itself does.
- Then follow one plain chat message through the code to the answer, and repair what would stop it on the way.
- End your answer with a line `Still needed:` and below it one line for each thing that only the person can give, with its exact place: a key by its name, a file by its path in this
  folder and what has to be in it, an account. Write `Still needed: nothing` when there is none."""


def still_needed(said: str) -> list[str]:
    """What the coding agent says that only the person can give."""
    found = list(re.finditer(r"^[\s#*_>-]*still needed[\s*_]*:?[\s*_]*(.*)", said, re.IGNORECASE | re.MULTILINE))
    if not found:
        return []
    first, rest = found[-1][1], said[found[-1].end():].splitlines()
    lines = [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).replace("**", "").replace("`", "").strip() for line in [first, *rest]]
    lines = [line for line in lines if line]
    return [] if not lines or re.match(r"(nothing|none)\b", lines[0], re.IGNORECASE) else [cut(line, 300) for line in lines[:8]]


def cut(text: str, longest: int) -> str:
    return text if len(text) <= longest else f"{text[:longest]}…"


def request(problem: str, where: dict | None, changed: list[str], before: list[str], missing: list[str], use: str | None = None, project: str = "", did: list[str] = ()) -> str:
    at = f" ({where['file']}, line {where['line']})" if where else ""
    parts = [f"This agent does not load in agent-dock: {problem}{at}\nRepair it, so that it does its work here.", *([project] if project else []), WHOLE]
    if did:
        parts.append("Already repaired without a coding agent in this copy (keep these unless they caused the error):\n" + "\n".join(f"- {one}" for one in did))
    if changed:
        parts.append(f"Files that were changed already, by tries before this one: {', '.join(changed)}")
    if before:
        parts.append("Problems before this one, so do not go back to what caused them:\n" + "\n".join(f"- {one}" for one in before))
    if missing:
        parts.append(f"Variables in env of agent.yaml that have no value: {', '.join(missing)}. Take out only what its code does not use. "
                     "The others may stay without a value: the person gives them later, and it is enough that the agent loads.")
    parts.append(f"The person chose another AI for it: where it asks a model, let it use the provider whose key is in {use}, and no other one." if use else SAME_AI)
    parts.append(LIGHT)
    parts.append("Nobody is there to answer. When only a person can do what is left, such as giving a key or a password, change nothing and say what.")
    return "\n\n".join(parts)


def values_request(missing: list[str], use: str | None, changed: list[str], detail: str) -> str:
    """For an agent that only lacks values the person does not have."""
    parts = [f"This agent has no value for {', '.join(missing)}, and the person has none to give. Change it so that it works without: "
             + (f"where it asks a model, let it use the provider whose key is in {use}. That is the person's choice, so take no other one."
                if use else f"do without what it can do without. {SAME_AI}")
             + " Take the names it no longer needs out of env in agent.yaml, and leave only what nothing else can do.",
             "Then follow one plain chat message through the code, as only its text and a thread_id come in. Where a step reads something else from its config or its state, "
             "such as a tenant or a user, give that a sensible default. Change as little as this needs."]
    if detail:
        parts.append(f"Loading it without them says: {detail}")
    if changed:
        parts.append(f"Files that were changed already, by tries before this one: {', '.join(changed)}")
    return "\n\n".join([*parts, LIGHT, "Nobody is there to answer. When it cannot be done, change nothing and say why."])


@dataclass
class Job:
    doing: str | None = "loading"  # or "repairing"
    round: int = 0
    end: str | None = None  # "ready", "repaired", "failed" or "stopped"
    why: str = ""
    problem: str = ""
    where: dict | None = None
    files: list[str] = field(default_factory=list)  # that differ in the copy
    cost: float | None = None
    conversation: str = ""  # of the try, in Ask
    by: str = ""  # the coding agent and its model
    left: list[str] = field(default_factory=list)  # what only the person can give, as the coding agent says
    ai: dict | None = None  # when the copy asks another maker's model: `from` and `to`
    whole: bool = False  # also what is big to download
    did: list[str] = field(default_factory=list)  # what was repaired without a coding agent
    fixing: bool = False  # that is under way, in the copy
    task: asyncio.Task | None = None

    def found(self, found: dict) -> None:
        self.problem, self.where = found["problem"], found.get("where")

    def finish(self, end: str, why: str = "") -> None:
        self.doing, self.end, self.why = None, end, why

    def for_page(self) -> dict:
        names = ("doing", "round", "end", "why", "problem", "where", "files", "cost", "conversation", "by", "ai", "left", "whole", "did")
        return {**{name: getattr(self, name) for name in names}, "most": MOST, "choice": quick.choice(self.problem) if self.end == "failed" else None}


class Mender:
    """The latest job of each agent. `change` runs what touches files, one at a time."""

    def __init__(self, inspector: Inspector, helper: Helper, ways: Ways, change: Callable[..., Awaitable]) -> None:
        self.inspector, self.helper, self.ways, self.change = inspector, helper, ways, change
        self.jobs: dict[str, Job] = {}
        self.closed = False

    def running(self, agent_id: str) -> bool:
        job = self.jobs.get(agent_id)
        return job is not None and job.task is not None and not job.task.done()

    def repairing(self, agent_id: str) -> bool:
        return self.running(agent_id) and (self.jobs[agent_id].doing == "repairing" or self.jobs[agent_id].fixing)

    def start(self, agent: Agent, money: float, repair: bool = False, whole: bool = False, values: bool = False, use: str | None = None) -> dict:
        """`values`: repair it also when it only lacks values, `use` is the key for another model, when the person chose one."""
        if self.closed:
            raise FileProblem("agent-dock is ending", 503)
        if self.running(agent.id):
            raise FileProblem("It is being set up already", 409)
        if repair and self.helper.busy(agent):
            raise FileProblem(BUSY, 409)
        job = self.jobs[agent.id] = Job(whole=whole)
        job.task = asyncio.create_task(self._work(job, agent, money, repair, values, use))
        return job.for_page()

    def state(self, agent_id: str) -> dict | None:
        job = self.jobs.get(agent_id)
        return job.for_page() if job else None

    async def stop(self, agent_id: str) -> None:
        """Ends a job, and waits until nothing of it runs."""
        if not self.running(agent_id):
            return
        job = self.jobs[agent_id]
        loading = job.doing == "loading"
        if not job.task.cancelling():  # a second time would cut short the stopping of its try
            job.task.cancel()
        if loading:  # its look goes on by itself otherwise, and installing can take minutes
            await self.inspector.close(agent_id)
        await asyncio.wait([job.task])
        if job.end is None:
            job.finish("stopped")

    def forget(self, agent_id: str) -> None:
        self.jobs.pop(agent_id, None)

    async def close(self) -> None:
        self.closed = True
        await asyncio.gather(*(self.stop(agent_id) for agent_id in list(self.jobs)))

    # ---------- the job ----------

    async def _work(self, job: Job, agent: Agent, money: float, repair: bool, values: bool, use: str | None) -> None:
        try:
            await self._set_up(job, agent, money, repair, values, use)
        except (FileProblem, AgentError, Wrong) as problem:
            job.finish("failed", str(problem))
        except Exception:
            log.exception("Agent %s could not be set up", agent.id)
            job.finish("failed", "agent-dock could not go on. Its log says why")

    async def _load(self, agent: Agent, whole: bool) -> dict:
        if agent.problem:  # agent.yaml cannot be read, so there is nothing to start
            return waiting.tried(self.inspector.state_dir, agent.id, {"ok": False, "problem": agent.problem, "where": {"file": "agent.yaml", "line": 1}})
        found = await self.inspector.look(agent, fresh=True, whole=whole)
        if asyncio.current_task().cancelling():  # the look was closed together with this job
            raise asyncio.CancelledError
        return found

    async def _set_up(self, job: Job, agent: Agent, money: float, repair: bool, values: bool, use: str | None) -> None:
        found = await self._load(agent, job.whole)
        lacks = agent.missing() if repair and values and (found["ok"] or found.get("needs")) else []
        detail = found.get("detail") or ""
        if lacks:
            found = {"problem": f"Needs values: {', '.join(lacks)}", "where": None}
        elif found["ok"] or found.get("needs"):
            return job.finish("ready")
        job.found(found)
        try:
            repair = repair and self.helper.state(agent)["choice"] is not None
        except FileProblem:  # an agent without code of its own
            return job.finish("failed")
        if not lacks:
            now = await self._quick(job, agent, found, keep=repair)
            asks = quick.choice(now["problem"]) if job.did and not now["ok"] else None
            if now["ok"] or now.get("needs") or asks:
                job.files = [c["path"] for c in (await self.change(self.helper.changes, agent))["changes"]]
                job.left = [*await self.change(self.helper.lacks, agent), *(["Which field the message goes in" if asks["setting"] == "input" else "Which field is the reply"] if asks else [])]
                return job.finish("repaired")
            if job.did and not repair:
                return job.finish("failed", f"{'. '.join(job.did)}. Then: {now['problem']}")
            found = now
            job.found(found)
        if not repair:
            return job.finish("failed")

        # The copy has other paths, which must not make the same problem look like another one.
        places = (str(self.helper.copy_of(agent)), str(agent.code))
        same = lambda text: text.replace(places[0], "").replace(places[1], "")  # noqa: E731
        seen = [found["problem"]]
        limit = f"It reached the limit of ${money:.2f}"
        for number in range(1, MOST + 1):
            if money == 0 or self._over(job, money):
                return job.finish("stopped", limit)
            if self.helper.busy(agent):
                return job.finish("failed", BUSY)
            job.doing, job.round = "repairing", number
            coding = await self.change(self.helper.load, None, agent.id)  # which brings the copy up to date too
            job.by = f"{coding.name}, {coding.model}" if coding.model else coding.name
            before = (await self.change(self.helper.changes, agent))["changes"]
            entry = await self.helper.host(agent)
            if self.helper.busy(agent):
                return job.finish("failed", BUSY)
            files = [c["path"] for c in before]
            # When its change does not load, the next try is about that.
            text = values_request(lacks, use, files, detail) if lacks and number == 1 else request(job.problem, job.where, files, seen[:-1], agent.missing(), use, await self.change(self.helper.project, agent), job.did)
            state, said = await self.ask(job, agent, entry, money, text, longest=20_000)
            job.left, said = still_needed(said) if state == "completed" else [], cut(said, SAID)
            after = (await self.change(self.helper.changes, agent))["changes"]
            job.files = [c["path"] for c in after]
            if state == "limit":
                return job.finish("stopped", limit)
            if state == "late":
                return job.finish("failed", f"The coding agent took longer than {MINUTES} minutes")
            if state == "cancelled":  # by a person in Ask
                return job.finish("stopped")
            if state == "input_required":
                return job.finish("failed", f"The coding agent asks: {said}")
            if state != "completed":
                return job.finish("failed", f"The coding agent did not finish: {said}")
            changed = after != before
            # The first time also what was there before the job may have repaired it.
            if after and (changed or number == 1):
                found = await self.helper.check(agent, job.whole)
                if found["ok"] or found.get("needs"):
                    job.ai = await self.change(self.helper.other_ai, agent)
                    left = await self.change(self.helper.lacks, agent) if lacks else []
                    return job.finish("repaired", f"Still needs {', '.join(left)}" if left else "")
            if not changed:
                return job.finish("failed", f"The coding agent changed nothing{f': {said}' if said else ''}")
            job.found(found)
            if same(job.problem) in map(same, seen):
                return job.finish("failed", "The same problem came back")
            seen.append(job.problem)
        job.finish("failed", f"It was not repaired in {MOST} tries")

    async def _quick(self, job: Job, agent: Agent, found: dict, keep: bool) -> dict:
        """What can be repaired without a coding agent, one thing after the other. Returns how the copy loads then. When it does not, only `keep` leaves the changes there."""
        if not agent.kind.code or self.helper.busy(agent):
            return found
        job.fixing = True
        before = None
        try:
            await self.change(self.helper.renew, agent)
            if (await self.change(self.helper.changes, agent))["changes"]:  # work of a person and a coding agent, which is not ours to change
                return found
            before = await self.change(texts, self.helper.copy_of(agent))
            seen, loads = {found["problem"]}, False
            try:
                while len(job.did) < QUICK and (done := await self.change(self._fix, agent, found.get("detail") or found["problem"])):
                    job.did.append(done)
                    found = await self.helper.check(agent, job.whole)
                    loads = bool(found["ok"] or found.get("needs") or quick.choice(found["problem"]))  # with values missing, `detail` can say that it wants more of them
                    if found["ok"] or (said := found.get("detail") or found["problem"]) in seen:
                        break
                    seen.add(said)
            finally:
                if not loads and not (keep and not asyncio.current_task().cancelling()) and job.did:
                    self.helper.restore(agent, {path: one["text"] for path, one in before.items()})
            return found
        finally:
            job.fixing = False

    def _fix(self, agent: Agent, problem: str) -> str | None:
        copy = self.helper.copy_of(agent)
        project = Project(copy)
        try:
            done = quick.fix(project, problem, lambda name: bool(agent.value_of(name)))
        except FileProblem:
            return None
        for one in project.changes() if done else ():
            (copy / one["path"]).write_bytes(files.encode(one["after"]))
        return done

    @staticmethod
    def _over(job, money: float) -> bool:
        return job.cost is not None and job.cost > 0 and job.cost >= money

    async def ask(self, job, agent: Agent, entry, money: float, text: str, name: str = "set-up", longest: int = SAID) -> tuple[str, str]:
        """One try: a message to the coding agent in a conversation of its own. Returns how it ended, and what it said or asked. `job` keeps `conversation` and `cost`."""
        conversation = job.conversation = f"{name}-{secrets.token_hex(8)}"
        talk = self.ways.talk(agent, entry, conversation, str(uuid.uuid4()), text, None, inside={ATTENDED: False})
        ending = asyncio.create_task(talk.end())
        earlier, mine, until = job.cost, None, time.monotonic() + MINUTES * 60

        def count(amount: float | None) -> None:
            nonlocal mine
            if amount is not None:
                mine = max(mine or 0, amount)
                job.cost = round((earlier or 0) + mine, 9)

        try:
            while not ending.done():
                await asyncio.wait([ending], timeout=LOOK)
                if run := entry.executor.busy.get(conversation):
                    now = dollars(run.whole)
                    count(now if now is not None or run.worker is None else dollars({"cost": run.worker.paid()}))
                if not ending.done() and self._over(job, money):
                    return "limit", ""
                if not ending.done() and time.monotonic() > until:
                    return "late", ""
            # The reply is read as text, whatever the agent that is repaired returns.
            found = self.ways.outcome(replace(agent, returns=None), ending.result(), talk)
            said = str(found.get("question") or found.get("problem") or found.get("output") or "").strip()
            return found["state"], said if len(said) <= longest else f"{said[:longest]}…"
        finally:
            ending.cancel()
            # Also a question is closed: nobody would see it, and it would hold the coding agent.
            halting = asyncio.create_task(self._halt(agent, entry, conversation))
            try:
                await asyncio.shield(halting)
            except asyncio.CancelledError:
                await halting
                raise
            finally:
                amounts = [amount for run in entry.ledger.runs_in(conversation) if (amount := dollars(run["spent"])) is not None]
                count(sum(amounts) if amounts else None)

    async def _halt(self, agent: Agent, entry, conversation: str) -> None:
        """Ends what runs or waits in a conversation, also a message that has only just been sent."""
        going = lambda: any(key[:2] == (agent.id, conversation) and not talk.over for key, talk in self.ways.talks.items())  # noqa: E731
        try:
            while not await self.ways.stopped(entry, conversation) and going():
                await asyncio.sleep(0.02)
        except Wrong as problem:
            log.error("The coding agent for %s could not be stopped: %s", agent.id, problem)
