"""Messages kept as tests, in `tests.yaml` of the agent. See docs/tests.md."""

from __future__ import annotations

import base64
import binascii
import json
import math
from dataclasses import dataclass, field
from dataclasses import replace as replace_in
from pathlib import Path

import yaml

from dock import attachments, files
from dock.files import TEST_FILES as FOLDER
from dock.files import TESTS as FILE
from dock.files import FileProblem

MOST = 100
MOST_TIMES = 20  # that one test is sent


KNOWN = ("message", "files", "practice", "has", "lacks", "uses", "avoids", "returns", "within", "judge", "times", "passes", "kept_back", "before", "folder", "allow_commands")


@dataclass
class Seen:
    """What is known of one run, to compare a test with."""

    name: str = "The agent"
    reply: str = ""
    fields: dict | None = None  # the reply, for an agent that gives an object
    gives_fields: bool = False
    ran: set[str] = field(default_factory=set)  # names of steps and tools, in small letters
    held: set[str] = field(default_factory=set)  # those of them that were not used, as they ask a person first
    tools: set[str] = field(default_factory=set)  # it could use through agent-dock, so that not using one is known too
    tells_steps: bool = False
    seconds: float = 0
    tokens: int | None = None
    dollars: float | None = None
    no_price: str | None = None  # the model whose price is missing, when that is why nobody knows the dollars


@dataclass(frozen=True)
class Case:
    message: str
    has: tuple[str, ...] = ()  # the reply must have these words
    lacks: tuple[str, ...] = ()  # and none of these
    before: str = ""  # what was said earlier in its conversation
    files: tuple[str, ...] = ()  # that go with it: paths in the agent's folder
    practice: str = ""  # the file with the answers of models and tools, for a run that asks nobody
    uses: tuple[str, ...] = ()  # steps or tools that must run
    avoids: tuple[str, ...] = ()  # and those that must not
    returns: dict | None = None  # fields that the object must have, with their values
    within: dict | None = None  # the most seconds, tokens and dollars for one run
    judge: str = ""  # what a good reply does, for a model to decide
    times: int = 1  # it is sent, each time in a new conversation
    passes: int | None = None  # how many of them must pass; None: all
    kept_back: bool = False  # no coding agent hears of it, so that it shows whether a change helps for other messages too
    folder: str | None = None  # optional folder copied for the test, with DOCK_FOLDER pointed at the copy
    allow_commands: bool = False  # auto-approve commands and file changes inside the throwaway copy

    @property
    def needed(self) -> int:
        return self.passes or self.times

    def written(self) -> dict:
        found = {name: list(value) if isinstance(value := getattr(self, name), tuple) else value for name in KNOWN}
        return {name: value for name, value in found.items() if value and (name, value) != ("times", 1)}

    def wrong(self, seen: Seen) -> list[str]:
        """Why a run that came to its end does not pass, without what a judge says. A question is an answer too."""
        reply = seen.reply.casefold()
        return [
            *(f'The reply does not have "{w}"' for w in self.has if w.casefold() not in reply),
            *(f'The reply has "{w}"' for w in self.lacks if w.casefold() in reply),
            *self._wrong_fields(seen), *self._wrong_steps(seen), *self._over(seen),
        ]

    def _wrong_fields(self, seen: Seen) -> list[str]:
        if not self.returns:
            return []
        if not seen.gives_fields:
            return [f"{seen.name} replies with text, so the fields of the reply cannot be checked. Say in agent.yaml what it returns"]
        if seen.fields is None:
            return ["The reply is a question and not an object, so its fields cannot be checked"]
        return different(self.returns, seen.fields)

    def unknown(self, seen: Seen) -> str | None:
        """The first name of a step or tool of which nobody can know whether it ran."""
        return next((untold(seen, name) for name in (*self.uses, *self.avoids) if hidden(seen, name)), None)

    def _wrong_steps(self, seen: Seen) -> list[str]:
        found = []
        for name, must in (*((name, True) for name in self.uses), *((name, False) for name in self.avoids)):
            key = name.casefold()
            if key in seen.ran:
                if not must:
                    found.append(f"It wanted to use {name}, which was held back because it asks a person first" if key in seen.held else f"{name} ran, and it must not")
            elif hidden(seen, name):
                found.append(untold(seen, name))
            elif must:
                found.append(f"{name} did not run")
        return found

    def _over(self, seen: Seen) -> list[str]:
        most, found = self.within or {}, []
        if "seconds" in most and seen.seconds > most["seconds"]:
            found.append(f"It took {seen.seconds:.1f} seconds, and may take {most['seconds']:g}")
        if "tokens" in most:
            if seen.tokens is None:
                found.append("Nobody knows how many tokens it used, so that limit cannot be checked")
            elif seen.tokens > most["tokens"]:
                found.append(f"It used {seen.tokens:,} tokens, and may use {most['tokens']:,}")
        if "dollars" in most:
            if seen.dollars is None:
                why = "Nobody knows how many tokens it used" if seen.tokens is None else f"There is no price for {f'the model {seen.no_price}' if seen.no_price else 'a model it used'}"
                found.append(f"{why}, so the limit in dollars cannot be checked{'' if seen.tokens is None else '. Set the price under Keys and accounts'}")
            elif seen.dollars > most["dollars"]:
                found.append(f"It cost {dollars(seen.dollars)} US dollars, and may cost {dollars(most['dollars'])}")
        return found


def hidden(seen: Seen, name: str) -> bool:
    return not seen.tells_steps and name.casefold() not in seen.ran | seen.tools


def untold(seen: Seen, name: str) -> str:
    return f"{seen.name} does not tell its steps, so nobody can check whether {name} ran"


def dollars(amount: float) -> str:
    """With all that matters of a small amount, as one message often costs less than a cent."""
    return f"{float(f'{amount:.3g}'):.12f}".rstrip("0").rstrip(".") if amount < 1 else f"{amount:,.2f}"


def different(wanted: dict, found: dict, place: str = "") -> list[str]:
    """The fields that are missing or have another value. More fields than these are fine, inside of others too."""
    said = lambda value: text if len(text := json.dumps(value, ensure_ascii=False)) <= 200 else f"{text[:200]}…"  # noqa: E731
    wrong = []
    for name, value in wanted.items():
        where = f"{place}{name}"
        if name not in found:
            wrong.append(f"The reply has no field {where}")
        elif isinstance(value, dict) and isinstance(found[name], dict):
            wrong += different(value, found[name], f"{where}.")
        elif not same(value, found[name]):
            wrong.append(f"{where} is {said(found[name])}, and must be {said(value)}")
    return wrong


def same(one, other) -> bool:
    """As in JSON, where true is not 1, but 5 is 5.0."""
    if isinstance(one, bool) or isinstance(other, bool):
        return one is other
    if isinstance(one, list) and isinstance(other, list):
        return len(one) == len(other) and all(map(same, one, other))
    if isinstance(one, dict) and isinstance(other, dict):
        return one.keys() == other.keys() and all(same(one[name], other[name]) for name in one)
    return one == other


def case(value) -> Case:
    if not isinstance(value, dict) or not isinstance(value.get("message"), str) or not value["message"].strip() or set(value) - set(KNOWN):
        *most, last = KNOWN[1:]
        raise FileProblem(f"a test has a message, and may have {', '.join(most)} and {last}")
    lists = {}
    for name in ("has", "lacks", "uses", "avoids"):
        given = value.get(name) or []
        given = [given] if isinstance(given, str) else given
        what = "words" if name in ("has", "lacks") else "names of steps or tools"
        if not isinstance(given, list) or not all(isinstance(w, str | int | float) and str(w).strip() for w in given):
            raise FileProblem(f"{name} of a test is a list of {what}")
        lists[name] = tuple(str(w).strip() for w in given)
    for name, what in (("before", "text"), ("judge", "one sentence about what a good reply does")):
        if not isinstance(value.get(name) or "", str):
            raise FileProblem(f"{name} of a test is {what}")
    paths = value.get("files") or []
    if not isinstance(paths, list) or len(paths) > attachments.MOST or not all(isinstance(path, str) for path in paths):
        raise FileProblem(f"files of a test is a list of at most {attachments.MOST} paths in the agent's folder")
    for path in paths:
        files.parts_of(path)
    times, passes = (value.get(name) for name in ("times", "passes"))
    if times is not None and (type(times) is not int or not 1 <= times <= MOST_TIMES):
        raise FileProblem(f"times of a test is a whole number from 1 to {MOST_TIMES}")
    if passes is not None and (type(passes) is not int or not 1 <= passes <= (times or 1)):
        raise FileProblem("passes of a test is a whole number from 1 to its times")
    if not isinstance(value.get("kept_back"), bool | None):
        raise FileProblem("kept_back of a test is true or false")
    if not isinstance(value.get("allow_commands"), bool | None):
        raise FileProblem("allow_commands of a test is true or false")
    if not isinstance(folder := value.get("folder"), str | None):
        raise FileProblem("folder of a test is text")
    if isinstance(folder, str) and not folder.strip():
        folder = None
    if not isinstance(practice := value.get("practice") or "", str) or practice and (len(parts := files.parts_of(practice)) < 2 or parts[0] != FOLDER or not practice.endswith(".json")):
        raise FileProblem(f"practice of a test is a .json file in {FOLDER}")
    return Case(value["message"], practice=practice, before=value.get("before") or "", files=tuple(paths), **lists, returns=fields_of(value.get("returns")), within=limits_of(value.get("within")),
                judge=(value.get("judge") or "").strip(), times=times or 1, passes=passes, kept_back=bool(value.get("kept_back")), folder=folder, allow_commands=bool(value.get("allow_commands")))


def fields_of(value) -> dict | None:
    if not value and value is not False and value != 0:
        return None
    try:
        if not isinstance(value, dict) or json.loads(json.dumps(value, allow_nan=False)) != value:
            raise ValueError
    except (TypeError, ValueError):  # such as a date, which YAML makes of 2026-01-31 without quotes
        raise FileProblem("returns of a test has the fields of the reply with their values, such as allowed: true. Put quotes around a date") from None
    return value


def limits_of(value) -> dict | None:
    if value is None or value == {}:
        return None
    if not isinstance(value, dict) or set(value) - {"seconds", "tokens", "dollars"}:
        raise FileProblem("within of a test can have seconds, tokens and dollars")
    for name, most in value.items():
        if isinstance(most, bool) or not isinstance(most, int if name == "tokens" else int | float) or not 0 < most < math.inf:
            raise FileProblem(f"{name} under within of a test is a {'whole ' if name == 'tokens' else ''}number above 0")
    return value


def opened(directory: Path, one: Case, largest: int) -> list[dict]:
    """Its files, as they are sent. Raises attachments.Refused."""
    found = []
    for path in one.files:
        *folders, name = files.parts_of(path)
        try:
            with files.folder(files.place_of(directory, path.split("/")[0]), folders) as place, place.open(name) as opened:
                found.append(attachments.made(name, "", opened.read(largest + 1)))
        except FileProblem as problem:
            raise attachments.Refused(f"There is no file {path}" if problem.status == 404 else f"{path} cannot be opened") from problem
    return found


def keep_files(directory: Path, sent: list[dict]) -> tuple[str, ...]:
    """Copies the files of a message beside the tests. One that is there already is used again."""
    paths = []
    for file in sent:
        name = file["name"]
        try:
            files.parts_of(f"{FOLDER}/{name}")
        except FileProblem:  # such as .env, which nobody could open here
            name = f"file{attachments.ending(name, file['type'])}"
        stem, dot, ending = name.rpartition(".")
        with files.folder(directory, [FOLDER], create=True) as place:
            for number in range(1, 1000):
                tried = name if number == 1 else f"{stem}-{number}.{ending}" if dot else f"{name}-{number}"
                try:
                    with place.create(tried, 0o600) as opened:
                        opened.write(file["data"])
                    break
                except FileExistsError:
                    with place.open(tried) as opened:
                        if opened.read(len(file["data"]) + 1) == file["data"]:
                            break
            else:
                raise FileProblem(f"There are too many files with the name {name} in {FOLDER}")
        paths.append(f"{FOLDER}/{tried}")
    return tuple(paths)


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


def add(directory: Path, one: Case, sent: list[dict] = (), answers: bytes = b"") -> None:
    """At the end, so what a person wrote in the file stays as it is. `sent`: the files of its message, `answers`: those for its practice runs."""
    cases, version = read(directory)
    if len(cases) >= MOST:
        raise FileProblem(f"More than {MOST} tests is too many")
    if sent:
        one = replace_in(one, files=keep_files(directory, sent))
    if any(replace_in(known, practice="") == one for known in cases):
        raise FileProblem("There is already such a test")
    if answers:
        one = replace_in(one, practice=keep_files(directory, [{"name": "practice.json", "type": "application/json", "data": answers}])[0])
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


def replace(directory: Path, values, version: str | None, largest: int) -> None:
    """All tests as they are typed. A file that is not in the agent's folder yet comes as {name, data}, in base64."""
    if not isinstance(values, list) or len(values) > MOST:
        raise FileProblem("Send a list of tests")
    found = []
    for value in values:
        listed = value.get("files") if isinstance(value, dict) and isinstance(value.get("files"), list) else []
        new = [sent(file) for file in listed if isinstance(file, dict)]
        try:
            attachments.total(new, largest)
        except attachments.Refused as problem:
            raise FileProblem(str(problem)) from None
        found.append((case({**value, "files": [file for file in listed if not isinstance(file, dict)]} if new else value), new))
        if len(listed) > attachments.MOST:
            raise FileProblem(f"A message can have at most {attachments.MOST} files")
    if read(directory)[1] != version:
        raise FileProblem("The tests were changed meanwhile", 409)
    kept = [replace_in(one, files=(*one.files, *keep_files(directory, new))) if new else one for one, new in found]
    files.write(directory, FILE, dumped(kept), version)


def sent(file: dict) -> dict:
    try:
        return attachments.made(file["name"], "", base64.b64decode(file["data"], validate=True))
    except (KeyError, TypeError, AttributeError, binascii.Error, ValueError):
        raise FileProblem("A file of a test has name, and data in base64") from None
