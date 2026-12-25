"""Files that come with a message, and files an agent gives back. See docs/design/files.md.

They are kept in `<agent>.files/<run>/` of the state folder, under names of our own, and go when the details of the run go. The name a file
came with is only shown, never used as a path.
"""

from __future__ import annotations

import mimetypes
import os
import re
import secrets
import stat
import tempfile
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from a2a.types import Message
from starlette.responses import FileResponse, Response

from dock.files import FileProblem, allowed, folder

KEY = "dock.files"  # where the files of a message are for the executor, beside the message
BASE = "dock.base"  # the address the service was asked under
MOST = 10  # files of one message, and the same for what an agent gives back for it
IN_MESSAGE = 200 * 1024  # bytes of text that become part of a message
PICTURES = ("image/png", "image/jpeg", "image/gif", "image/webp")
BEGINNINGS = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg", b"GIF87a": "image/gif", b"GIF89a": "image/gif", b"%PDF-": "application/pdf"}
KNOWN = {*PICTURES, "application/pdf"}  # types that are told from the first bytes
TYPE = re.compile(r"[\w.+-]+/[\w.+-]+")
WANTED = re.compile(r"(?:\*|[\w.+-]+)/(?:\*|[\w.+-]+)")
UNKNOWN = "application/octet-stream"
kinds = mimetypes.MimeTypes()  # without what this computer adds, so that it is the same everywhere


class Refused(ValueError):
    """One sentence for the person."""


def size(count: int) -> str:
    return f"{count // 1024 // 1024} MB" if count >= 1024 * 1024 else f"{max(1, count // 1024)} KB"


def is_text(data: bytes) -> bool:
    try:
        return "\0" not in data.decode("utf-8")
    except ValueError:
        return False


def type_of(data: bytes, said: str, name: str) -> str:
    """What a file is. For pictures and PDF its first bytes count, and not what somebody says about it."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if found := next((kind for begin, kind in BEGINNINGS.items() if data.startswith(begin)), None):
        return found
    said = said.split(";")[0].strip().lower()
    if not TYPE.fullmatch(said) or said == UNKNOWN:
        said = kinds.guess_type(name)[0] or UNKNOWN
    if said in KNOWN or said == UNKNOWN:
        return "text/plain" if is_text(data) else UNKNOWN
    return said


def clean(name: str) -> str:
    """A name to show: without folders, and without signs that change how a line looks."""
    name = "".join(c for c in re.split(r"[/\\]", name)[-1] if c.isprintable()).strip()
    stem, dot, ending = name.rpartition(".")
    return f"{stem[:100]}.{ending[:20]}" if dot and stem else name[:120] or "file"


def made(name: str, said: str, data: bytes) -> dict:
    name = clean(name or "")
    return {"name": name, "type": type_of(data, said or "", name), "data": data}


def total(files: list[dict], largest: int) -> None:
    """Raises when it is too much for one message, which may have twice the size of the largest file."""
    if len(files) > MOST:
        raise Refused(f"A message can have at most {MOST} files")
    for file in files:
        if len(file["data"]) > largest:
            raise Refused(f"{file['name']} is too large. A file can have at most {size(largest)}")
    if sum(len(file["data"]) for file in files) > 2 * largest:
        raise Refused(f"The files are too large together. A message can have at most {size(2 * largest)}")


def taken(message: Message, largest: int) -> list[dict] | Refused:
    """Takes the files out of a message, as it is saved with its task. What is wrong with them is said when the message is run."""
    files = []
    for part in message.parts:
        if part.WhichOneof("content") == "raw":
            files.append(made(part.filename, part.media_type, part.raw))
            part.raw = b""
    try:
        total(files, largest)
    except Refused as problem:
        return problem
    return files


def body_limit(largest: int) -> int:
    """The largest request: the files in base64, and 5 MB for the rest."""
    return 2 * largest * 4 // 3 + 5_000_000


# ---------- what an agent takes ----------


def read(value) -> list[str]:
    """`accepts` of agent.yaml."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(one, str) and WANTED.fullmatch(one) for one in value):
        raise ValueError("accepts in agent.yaml must be a list of file types, such as image/* and application/pdf")
    return list(dict.fromkeys(one.lower() for one in value))


def offer(agent) -> dict:
    """What a client may send. `any`: every file. `text`: text files, whatever `types` says."""
    paths = agent.kind.files == "path"
    return {"any": paths and not agent.accepts, "text": not paths and not agent.takes, "types": agent.accepts}


def check(agent, files: list[dict]) -> None:
    """Raises Refused when the agent cannot take one of them."""
    takes, text = offer(agent), 0
    if takes["any"]:
        return
    for file in files:
        if any(fnmatchcase(file["type"], one) for one in takes["types"]):
            continue
        if not takes["text"] or file["type"] in KNOWN or not is_text(file["data"]):
            also = "text files" if takes["text"] else ""
            named = " and ".join(filter(None, (also, ", ".join(takes["types"])))) or "no files"
            raise Refused(f"{agent.name} cannot take {file['name']}. It takes {named}. More can be turned on in its settings, under Files")
        text += len(file["data"])
        if text > IN_MESSAGE:
            raise Refused(f"{file['name']} is too large for {agent.name}. Text files become part of the message, with at most {size(IN_MESSAGE)}")


# ---------- where they are kept ----------


def ending(name: str, kind: str) -> str:
    if kind in KNOWN:
        return {"image/jpeg": ".jpg"}.get(kind, f".{kind.partition('/')[2]}")
    found = PurePosixPath(name).suffix.lower()
    return found if re.fullmatch(r"\.[a-z0-9]{1,8}", found) else ""


def save(place: Path, files: list[dict], by: str) -> list[dict]:
    """Writes files of a run into its folder. Returns what is remembered about them. `by` is person or agent."""
    place.mkdir(parents=True, exist_ok=True, mode=0o700)
    kept = []
    for file in files:
        key = secrets.token_hex(6)
        stored = key + ending(file["name"], file["type"])
        (place / stored).write_bytes(file["data"])
        kept.append({"id": key, "name": file["name"], "type": file["type"], "size": len(file["data"]), "by": by, "stored": stored})
    return kept


def shown(entry: dict, run: str) -> dict:
    """The same for a client."""
    return {"run": run, **{name: entry[name] for name in ("id", "name", "type", "size", "by")}}


def for_process(entry: dict, path: str, data: bytes) -> dict:
    """The same for an agent's process. `text`: it can be put into a message."""
    return {**{name: entry[name] for name in ("id", "name", "type", "size")}, "path": path,
            "text": entry["type"] not in KNOWN and len(data) <= IN_MESSAGE and is_text(data)}


def download(name: str, kind: str, content: Path | bytes) -> Response:
    """For saving, and never to be opened as a page of this service."""
    if isinstance(content, Path):
        answer = FileResponse(content, filename=name, media_type=kind, content_disposition_type="attachment")
    else:
        answer = Response(content, media_type=kind, headers={"Content-Disposition": f"attachment; filename*=utf-8''{quote(name, safe='')}"})
    answer.headers.update({"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store", "Content-Security-Policy": "default-src 'none'; sandbox"})
    return answer


def address(base: str, agent: str, run: str, entry: dict) -> str:
    return f"{base}/agents/{agent}/attachments/{run}/{entry['id']}"


# ---------- what an agent gives back ----------


def inside(path: str, start: str, roots: list[str], system=os.path) -> tuple[str, list[str]]:
    """The one of the folders a file is in, and the way from there. Raises Refused for all other files. `system`: how paths are written there."""
    path = system.normpath(system.join(start, path))
    for root in roots:
        for base in dict.fromkeys(one.rstrip(system.sep) for one in (system.abspath(root), system.realpath(root))) if system is os.path else (root,):
            if system.normcase(path).startswith(system.normcase(base + system.sep)):
                parts = path[len(base) + 1:].split(system.sep)
                if not all(map(allowed, parts)):
                    raise Refused(f"{clean(path)} cannot be given to anybody, as files with this name can hold secrets")
                return base, parts
    raise Refused(f"{clean(path)} is not in the agent's folder and not a temporary file")


def fetched(agent, path: str, largest: int, tmp: Path | None = None) -> bytes:
    """A file of an agent on this computer. Links are not followed. `tmp`: what is /tmp behind its fence."""
    roots = [str(agent.directory), *([agent.folder] if agent.folder else []), "/tmp" if tmp else tempfile.gettempdir()]
    root, [*folders, name] = inside(path, str(agent.directory), roots)
    if tmp and root in ("/tmp", os.path.realpath("/tmp")):
        root = str(tmp)
    try:
        with folder(Path(root), folders) as place, place.open(name) as opened:
            if not stat.S_ISREG(os.fstat(opened.fileno()).st_mode):
                raise Refused(f"{clean(path)} is not a file")
            data = opened.read(largest + 1)
    except FileProblem as problem:
        raise Refused(f"There is no file {clean(path)}" if problem.status == 404 else f"{clean(path)} could not be opened, or a link leads to it") from problem
    if len(data) > largest:
        raise Refused(f"{clean(path)} is too large. A file can have at most {size(largest)}")
    return data
