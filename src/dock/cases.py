"""Messages kept as tests, in `tests.yaml` of the agent. See docs/tests.md."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from dock import files
from dock.agents import TESTS as FILE
from dock.files import FileProblem

MOST = 100


@dataclass(frozen=True)
class Case:
    message: str
    has: tuple[str, ...] = ()  # the reply must have these words
    lacks: tuple[str, ...] = ()  # and none of these
    before: str = ""  # what was said earlier in its conversation

    def written(self) -> dict:
        return {"message": self.message, **({"has": list(self.has)} if self.has else {}), **({"lacks": list(self.lacks)} if self.lacks else {}),
                **({"before": self.before} if self.before else {})}

    def wrong(self, state: str, output: str) -> str | None:
        """Why the result does not pass. A question is an answer too."""
        if state not in ("completed", "input_required"):
            return output or "It did not finish"
        reply = output.casefold()
        if missing := next((w for w in self.has if w.casefold() not in reply), None):
            return f'The reply does not have "{missing}"'
        if found := next((w for w in self.lacks if w.casefold() in reply), None):
            return f'The reply has "{found}"'
        return None


def case(value) -> Case:
    if not isinstance(value, dict) or not isinstance(value.get("message"), str) or not value["message"].strip() or set(value) - {"message", "has", "lacks", "before"}:
        raise FileProblem("a test has a message, and may have has, lacks and before")
    words = {}
    for name in ("has", "lacks"):
        given = value.get(name) or []
        given = [given] if isinstance(given, str) else given
        if not isinstance(given, list) or not all(isinstance(w, str | int | float) and str(w).strip() for w in given):
            raise FileProblem(f"{name} of a test is a list of words")
        words[name] = tuple(str(w).strip() for w in given)
    if not isinstance(value.get("before") or "", str):
        raise FileProblem("before of a test is text")
    return Case(value["message"], words["has"], words["lacks"], value.get("before") or "")


def read(directory: Path) -> tuple[list[Case], str | None]:
    """The tests and the version of their file, which is None when there is none yet."""
    try:
        found = files.read(directory, FILE)
    except FileProblem as problem:
        if problem.status == 404:
            return [], None
        raise
    try:
        value = yaml.safe_load(found["text"]) or []
        if not isinstance(value, list) or len(value) > MOST:
            raise FileProblem(f"it must be a list of at most {MOST} tests")
        return [case(one) for one in value], found["version"]
    except yaml.YAMLError as error:
        raise FileProblem(f"{FILE}: {str(error).splitlines()[0]}") from None
    except FileProblem as problem:
        raise FileProblem(f"{FILE}: {problem}") from None


def dumped(cases: list[Case]) -> str:
    return yaml.safe_dump([one.written() for one in cases], allow_unicode=True, sort_keys=False, width=10_000_000) if cases else ""


def add(directory: Path, one: Case) -> None:
    """At the end, so what a person wrote in the file stays as it is."""
    cases, version = read(directory)
    if len(cases) >= MOST:
        raise FileProblem(f"More than {MOST} tests is too many")
    if one in cases:
        raise FileProblem("There is already such a test")
    text = files.read(directory, FILE)["text"] if version else ""
    new = f"{text}{'' if not text or text.endswith(chr(10)) else chr(10)}{dumped([one])}" if cases else dumped([one])
    files.write(directory, FILE, new, version)
    try:
        kept, _ = read(directory)
    except FileProblem:
        kept = []
    if kept != [*cases, one]:  # it is written in another style, so all of it is written again
        files.write(directory, FILE, dumped([*cases, one]), read_version(directory))


def read_version(directory: Path) -> str:
    return files.read(directory, FILE)["version"]


def replace(directory: Path, values, version: str | None) -> None:
    if not isinstance(values, list) or len(values) > MOST:
        raise FileProblem("Send a list of tests")
    files.write(directory, FILE, dumped([case(one) for one in values]), version)
