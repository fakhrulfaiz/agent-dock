"""Messages kept as tests, in `tests.yaml` of the agent. See docs/tests.md."""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from dataclasses import replace as replace_in
from pathlib import Path

import yaml

from dock import attachments, files
from dock.agents import TEST_FILES as FOLDER
from dock.agents import TESTS as FILE
from dock.files import FileProblem

MOST = 100


@dataclass(frozen=True)
class Case:
    message: str
    has: tuple[str, ...] = ()  # the reply must have these words
    lacks: tuple[str, ...] = ()  # and none of these
    before: str = ""  # what was said earlier in its conversation
    files: tuple[str, ...] = ()  # that go with it: paths in the agent's folder

    def written(self) -> dict:
        return {"message": self.message, **({"files": list(self.files)} if self.files else {}), **({"has": list(self.has)} if self.has else {}), **({"lacks": list(self.lacks)} if self.lacks else {}),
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
    if not isinstance(value, dict) or not isinstance(value.get("message"), str) or not value["message"].strip() or set(value) - {"message", "has", "lacks", "before", "files"}:
        raise FileProblem("a test has a message, and may have files, has, lacks and before")
    words = {}
    for name in ("has", "lacks"):
        given = value.get(name) or []
        given = [given] if isinstance(given, str) else given
        if not isinstance(given, list) or not all(isinstance(w, str | int | float) and str(w).strip() for w in given):
            raise FileProblem(f"{name} of a test is a list of words")
        words[name] = tuple(str(w).strip() for w in given)
    if not isinstance(value.get("before") or "", str):
        raise FileProblem("before of a test is text")
    paths = value.get("files") or []
    if not isinstance(paths, list) or len(paths) > attachments.MOST or not all(isinstance(path, str) for path in paths):
        raise FileProblem(f"files of a test is a list of at most {attachments.MOST} paths in the agent's folder")
    for path in paths:
        files.parts_of(path)
    return Case(value["message"], words["has"], words["lacks"], value.get("before") or "", tuple(paths))


def opened(directory: Path, one: Case, largest: int) -> list[dict]:
    """Its files, as they are sent. Raises attachments.Refused."""
    found = []
    for path in one.files:
        *folders, name = files.parts_of(path)
        try:
            with files.folder(directory, folders) as place, place.open(name) as opened:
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


def add(directory: Path, one: Case, sent: list[dict] = ()) -> None:
    """At the end, so what a person wrote in the file stays as it is. `sent`: the files of its message."""
    cases, version = read(directory)
    if len(cases) >= MOST:
        raise FileProblem(f"More than {MOST} tests is too many")
    if sent:
        one = replace_in(one, files=keep_files(directory, sent))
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
