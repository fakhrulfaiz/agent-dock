"""A check of each answer before anybody gets it: `check` in agent.yaml. See docs/check-answers.md and docs/design/check.md.

The agent answers, the check looks, and what is not right goes back to the agent, which answers again: until the answer passes or a limit is
reached. It is around the agent and not in it, so it is the same for every kind. What is right is said with the fields of a test (dock.cases).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from dock import cases, forms, judge
from dock.cases import Case, Seen
from dock.files import FileProblem
from dock.limits import cost_of

if TYPE_CHECKING:
    from dock.agents import Agent
    from dock.executor import Run
    from dock.process import Worker

KNOWN = ("judge", "has", "lacks", "uses", "avoids", "returns", "rounds")
ROUNDS, FEWEST, MOST = 3, 2, 5  # answers to one message
TOLD = """Your last answer is not right yet. What is wrong with it:
{wrong}

Answer the message below again, with this put right. Give the whole answer, also what was right already, and do not mention this check. Do not do again what is done already, such as sending or ordering something.
The message and your last answer are each between two lines with <<< and >>>.

The message:
<<<
{message}
>>>

Your last answer:
<<<
{answer}
>>>"""


@dataclass(frozen=True)
class Check:
    case: Case
    rounds: int = ROUNDS

    def written(self) -> dict:
        """As in agent.yaml."""
        found = {name: value for name, value in self.case.written().items() if name in KNOWN}
        return {**found, "rounds": self.rounds}

    @property
    def names(self) -> tuple[str, ...]:
        """Steps and tools it has to hear of."""
        return (*self.case.uses, *self.case.avoids)


def read(value) -> Check | None:
    """`check` in agent.yaml. Raises ValueError with one sentence."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - set(KNOWN):
        raise ValueError(f"check in agent.yaml takes {', '.join(KNOWN[:-1])} and {KNOWN[-1]}, such as {{judge: It names a source, rounds: {ROUNDS}}}")
    rounds = value.get("rounds", ROUNDS)
    if type(rounds) is not int or not FEWEST <= rounds <= MOST:
        raise ValueError(f"rounds under check in agent.yaml is a whole number from {FEWEST} to {MOST}, the most answers to one message")
    try:
        case = cases.case({**{name: one for name, one in value.items() if name != "rounds"}, "message": "-"})
    except FileProblem as problem:
        raise ValueError(f"check in agent.yaml: {str(problem).replace(' of a test', '')}") from None
    if not case.written().keys() - {"message"}:
        raise ValueError("check in agent.yaml says nothing about the answer. Give it judge, has, lacks, uses, avoids or returns")
    return Check(case, rounds)


def fits(agent: Agent) -> None:
    """Whether this agent can have its check. Raises ValueError with one sentence."""
    if agent.check is None:
        return
    if agent.takes:  # nothing in its fields could say what was wrong
        raise ValueError("An agent that takes fields cannot be told what is wrong with its answer. Remove check or takes")
    if agent.check.case.returns and not agent.returns:
        raise ValueError("returns under check needs returns in agent.yaml, which says what fields the answer has")
    if agent.check.case.judge and agent.judge is None:
        raise ValueError("judge under check needs a model. Give the agent a connection and a model, or name them under judge")


@dataclass
class Checking:
    """The check of the answers to one message. It goes on when the agent asks the person something in between."""

    check: Check
    message: str
    round: int = 1
    ran: set[str] = field(default_factory=set)  # steps and tools of this answer, in small letters
    ever: set[str] = field(default_factory=set)  # and of all answers: what was looked up stays known
    held: set[str] = field(default_factory=set)
    answer: str | None = None  # the last one that was looked at
    wrong: list[str] = field(default_factory=list)  # with it, the most important first
    why: str = ""  # it ended without a right answer; empty while it goes on, and when the answer is right
    looked: int = 0

    @classmethod
    def of(cls, agent: Agent, message: str) -> Checking | None:
        return cls(agent.check, message) if agent.check else None

    def asked(self, question: str, answer: str) -> None:
        """The person answered a question of the agent. That belongs to what the judge has to know."""
        self.message += f"\n\nThe agent asked:\n{question}\n\nThe answer to that:\n{answer}"

    def note(self, event: dict) -> None:
        """Takes in what the agent did."""
        if event["type"] in ("step", "node", "used"):
            self.use(*(event[name] for name in ("node", "path", "name") if isinstance(event.get(name), str)))

    def use(self, *names: str) -> None:
        self.ran |= {name.casefold() for name in names if name}

    async def look(self, agent: Agent, worker: Worker, answer: str) -> list[tuple[dict | None, dict | None]]:
        """Finds out whether it is right. Returns what the judge used and cost, when one was asked."""
        before, self.answer, self.wrong, self.why = self.answer, answer, [], ""
        self.looked += 1
        self.ever |= self.ran
        seen = Seen(name=agent.name, reply=answer, ran=self.ran, held=self.held, tells_steps="steps" in worker.info["abilities"],
                    tools={name.casefold() for tool in worker.tools.values() for name in (tool.name, tool.original)}, gives_fields=agent.returns is not None)
        if unknown := self.check.case.unknown(replace(seen, ran=self.ever)):
            self.why = f"This answer could not be checked: {unknown}"
            return []
        try:
            seen.fields = forms.returned(agent, answer)
        except ValueError:
            self.wrong = ["The answer does not have the fields it must have, as JSON and nothing else"]
        else:
            self.wrong = [*replace(self.check.case, uses=()).wrong(seen), *Case("-", uses=self.check.case.uses).wrong(replace(seen, ran=self.ever))]
        asked = []
        if self.check.case.judge and not self.wrong:  # it costs money, so only when all else is right
            try:
                verdict = await judge.ask(agent.judge, agent.budget, self.check.case.judge, self.message, answer)
            except judge.NoVerdict as problem:
                self.why = f"This answer could not be checked: {problem}"
                return []
            asked = [(verdict.usage, cost_of(verdict.usage, verdict.model))]
            if not verdict.good:
                self.wrong = [verdict.reason or f"It must be so: {self.check.case.judge}"]
        if self.wrong:
            if before is not None and before.split() == answer.split():
                self.why = "The same answer came twice, and it is not right:"
            elif self.round >= self.check.rounds:
                self.why = f"Still not right after {self.round} answers:"
            elif problem := agent.budget.problem():
                self.stop(problem)
        return asked

    def stop(self, problem: str) -> None:
        """No better answer comes, because of `problem`."""
        self.why = f"This answer is not right, and there is no better one: {problem}"

    @property
    def goes_on(self) -> bool:
        return bool(self.wrong) and not self.why

    def again(self) -> str:
        """What to say to the agent, for its next answer. All of it, as not every agent remembers."""
        self.round += 1
        self.ran, self.held = set(), set()
        return TOLD.format(wrong="\n".join(f"- {one}" for one in self.wrong), message=self.message, answer=self.answer)

    def told(self, answer: str) -> str:
        """The answer as the person gets it: with what is not right about it, when nothing better came."""
        if not self.why:
            return answer
        return "\n".join([answer, "", "---", f"**{self.why}**" if self.wrong else self.why, *(f"- {one}" for one in self.wrong)])

    def about(self) -> dict:
        """For whoever reads the reply with a program."""
        return {"answers": self.looked, "right": not self.why, "wrong": self.wrong, "why": self.why or None}

    # As a step of the run, so that it is seen while it goes on and stays with the run.

    def begins(self, run: Run) -> dict:
        key = f"check-{run.id[:8]}-{self.looked + 1}"
        self.step = run.steps[key] = {"id": key, "path": "check", "name": f"Check {self.looked + 1}", "state": "running", "started": time.time(), "again": False}
        return self.step

    def ends(self, run: Run) -> dict:
        found = "The answer is right" if not self.wrong and not self.why else self.wrong[0] if self.wrong else self.why
        self.step |= {"state": "failed" if self.wrong or self.why else "done", "seconds": round(time.time() - self.step["started"], 3), "about": found}
        if self.wrong:  # the person does not get this answer, or gets it as one that is not right
            run.keep(self.step["id"], got=self.answer, gave="\n".join(self.wrong))
        return self.step
