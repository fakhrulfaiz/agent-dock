"""Reading and writing the text files of one agent, and nothing outside its folder.

How a file is reached without following a link is in `dock.system`, as it differs between Linux and Windows.
"""

from __future__ import annotations

import contextlib
import glob
import hashlib
import mimetypes
import os
import re
import secrets
import stat
from pathlib import Path

from dock import system

MAX_SIZE = 512 * 1024
MAX_FILES = 500
MAX_PICTURE = 20 * 1024 * 1024
PICTURES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".avif": "image/avif",
    ".bmp": "image/bmp", ".ico": "image/x-icon", ".svg": "image/svg+xml",
}
MAX_DEPTH = 8
SKIPPED = {"__pycache__", "node_modules"}
# Names starting with a dot are refused as well: .env, .venv, .git.
REFUSED = re.compile(
    r"\.env$|\.(pem|key|p12|pfx|jks|keystore|asc|gpg|kdbx)$|^id_(rsa|dsa|ecdsa|ed25519)|\.(sqlite|sqlite3|db)([-.].*)?$"
    r"|^(credentials|secrets?)(\..*)?$", re.IGNORECASE,
)


TESTS = "tests.yaml"  # messages to try an agent with, see dock.cases; no part of its code
TEST_FILES = "test-files"  # the folder with files of those messages; no part of it either


LINK = ".dock-code"  # in the folder of an agent whose code is elsewhere, see dock.linked. Its name begins with a dot, so nothing that a page or a coding agent sends can write it
COMPILED = ".pycache"  # there too: what Python compiles of the code elsewhere
NAMED_PYTHON = ".python-version"  # the only file with a dot that counts: which Python uv takes for an agent
OURS = ("agent.yaml", TESTS, TEST_FILES)  # what stays in the agent's own folder then
GONE = "Its folder {} is not there any more"


class FileProblem(Exception):
    def __init__(self, message: str, status: int = 400, **more) -> None:
        super().__init__(message)
        self.status, self.more = status, more


# Without what this computer adds: Windows has them in its registry, where some program may have made a script a plain text, which no browser runs.
kinds = mimetypes.MimeTypes()
for _kind, _end in (("font/woff2", ".woff2"), ("font/woff", ".woff"), ("font/ttf", ".ttf"), ("font/otf", ".otf"), ("image/webp", ".webp"), ("text/markdown", ".md")):
    kinds.add_type(_kind, _end)


def allowed(name: str) -> bool:
    return name == NAMED_PYTHON or not name.startswith(".") and name not in SKIPPED and not REFUSED.search(name) and system.good_name(name)


def code_of(root: Path) -> Path:
    """Where the code of an agent is: in its own folder, or in the one it is linked to."""
    try:
        return Path((root / LINK).read_text(encoding="utf-8"))
    except (FileNotFoundError, NotADirectoryError):
        return root


def place_of(root: Path, name: str) -> Path:
    """The folder that has the file or folder `name` of an agent."""
    return root if name in OURS else code_of(root)


def parts_of(path: str) -> list[str]:
    parts = path.split("/")
    if (
        not path or len(path) > 300 or len(parts) > MAX_DEPTH or "\\" in path
        or any(not part or part != part.strip() or not part.isprintable() or not allowed(part) for part in parts)
    ):
        raise FileProblem("This file cannot be opened here", 403)
    return parts


def version_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@contextlib.contextmanager
def folder(root: Path, parts: list[str], create: bool = False):
    """The folder that holds the file. Links on the way are refused, see `dock.system`."""
    current = None
    try:
        current = system.Folder(root, parts, create)
        yield current
    except FileNotFoundError:
        raise FileProblem("There is no such file", 404) from None
    except system.InUse as error:
        raise FileProblem("Another program is using this file, or it is read-only. Close it there and try again", 423) from error
    except OSError as error:  # a link, or a file where a folder should be
        raise FileProblem("This file cannot be opened here", 403) from error
    finally:
        if current is not None:
            current.close()


def _read(place: system.Folder, name: str, most: int = MAX_SIZE) -> tuple[bytes, int]:
    """What is in the file, and its mode."""
    with place.open(name) as opened:
        about = os.fstat(opened.fileno())
        if not stat.S_ISREG(about.st_mode):
            raise FileProblem("This file cannot be opened here", 403)
        if about.st_size > most:
            raise FileProblem("This file is too large to open here", 413)
        return opened.read(most + 1), stat.S_IMODE(about.st_mode)


def read(root: Path, path: str) -> dict:
    *folders, name = parts_of(path)
    with folder(place_of(root, path.split("/")[0]), folders) as place:
        data, _ = _read(place, name)
    try:
        text = data.decode("utf-8")
        if "\0" in text:
            raise ValueError
    except ValueError:
        raise FileProblem("This is not a text file", 415) from None
    return {"path": path, "text": text, "version": version_of(data)}


def picture(root: Path, path: str) -> tuple[str, str, bytes]:
    """Its name, its type and what is in it. The type comes from the name: a file that is something else is a broken picture, never a page."""
    *folders, name = parts_of(path)
    kind = PICTURES.get(Path(name).suffix.lower())
    if kind is None:
        raise FileProblem("This is not a picture", 415)
    with folder(place_of(root, path.split("/")[0]), folders) as place:
        return name, kind, _read(place, name, MAX_PICTURE)[0]


def data(root: Path, path: str, most: int) -> bytes:
    """What is in one file, also when it is larger than what the page opens."""
    *folders, name = parts_of(path)
    with folder(place_of(root, path.split("/")[0]), folders) as place:
        return _read(place, name, most)[0]


def page(root: Path, path: str) -> tuple[str, bytes]:
    """A file of an agent's own pages, and its type."""
    *folders, name = parts_of(path)
    with folder(place_of(root, path.split("/")[0]), folders) as place:
        data = _read(place, name, MAX_PICTURE)[0]
    kind = kinds.guess_type(name)[0] or "application/octet-stream"
    return f"{kind}; charset=utf-8" if kind.startswith("text/") or kind.endswith(("javascript", "json", "svg+xml")) else kind, data


def write(root: Path, path: str, text: str, version: str | None) -> dict:
    """Saves the file if it still is as the writer saw it. `version` None: it must not exist yet."""
    *folders, name = parts_of(path)
    data = encode(text)
    with folder(place_of(root, path.split("/")[0]), folders, create=version is None) as place:
        _, mode = _same_version(place, name, version)
        partial = f".dock-{secrets.token_hex(8)}.tmp"
        file = place.create(partial, mode)
        try:
            with file as opened:
                opened.write(data)
                opened.flush()
                os.fsync(opened.fileno())
            _same_version(place, name, version)
            place.replace(partial, name)
        except BaseException:
            with contextlib.suppress(OSError):
                place.unlink(partial)
            raise
    forget_compiled(place_of(root, path.split("/")[0]) / path, root / COMPILED)
    return {"path": path, "version": version_of(data)}


def forget_compiled(file: Path, apart: Path) -> None:
    """Python takes its compiled copy for the new one when both have the same size and were saved within the same second. `apart`: where those of a linked agent are."""
    if file.suffix != ".py":
        return
    name, folder = f"{glob.escape(file.stem)}.*.pyc", file.parent / "__pycache__"
    found = [] if leads_out(str(folder)) else list(folder.glob(name))
    if apart.is_dir() and not leads_out(str(apart)):  # it has the whole path below it, which Windows writes in another way
        found += [one for one in apart.rglob(name) if one.parent.name == file.parent.name]
    for compiled in found:
        with contextlib.suppress(OSError):
            compiled.unlink()


def remove(root: Path, path: str, version: str, trash: Path) -> None:
    """Moves one file into the trash folder."""
    *folders, name = parts_of(path)
    with folder(place_of(root, path.split("/")[0]), folders) as place:
        data, _ = _same_version(place, name, version)
        trash.mkdir(parents=True, mode=0o700)
        (trash / name).write_bytes(data)
        place.unlink(name)


def apply(root: Path, changes: list[dict], trash: Path) -> None:
    """Writes and removes several files, each only when it still has the `version` that was shown. Adds to each what it is `saved` as."""
    # agent.yaml names the entry, so what it names comes first.
    for number, change in enumerate(sorted(changes, key=lambda c: c["path"] == "agent.yaml")):
        if change["after"] is None:
            remove(root, change["path"], change["version"], trash.with_name(f"{trash.name}-{number}"))
            change["saved"] = None
        else:
            change["saved"] = write(root, change["path"], change["after"], change["version"])["version"]


def encode(text: str) -> bytes:
    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError:
        raise FileProblem("The text has characters that cannot be saved") from None
    if b"\0" in data:
        raise FileProblem("The text has characters that cannot be saved")
    if len(data) > MAX_SIZE:
        raise FileProblem("The text is too large", 413)
    return data


def _same_version(place: system.Folder, name: str, version: str | None) -> tuple[bytes, int]:
    """What is in the file and its mode, after checking that nobody changed it."""
    try:
        data, mode = _read(place, name)
    except FileNotFoundError:
        if version is None:
            return b"", 0o644
        raise FileProblem("The file was removed meanwhile", 409, version=None) from None
    if version is None:
        raise FileProblem("There is already a file with this name", 409, version=version_of(data))
    if version_of(data) != version:
        raise FileProblem("The file was changed meanwhile", 409, version=version_of(data))
    return data, mode


def made_by_tool(folder: str) -> bool:
    """Whether a tool can make the folder again: one that it marks, as cargo does with `target`, or what setuptools
    writes beside the code when uv installs the agent as a package."""
    return os.path.isfile(os.path.join(folder, "CACHEDIR.TAG")) or folder.endswith(".egg-info") and os.path.isfile(os.path.join(folder, "PKG-INFO"))


def leads_out(folder: str) -> bool:
    try:
        return system.left_out(folder)
    except OSError:  # it is gone by now
        return True


def listing(root: Path, largest: int = MAX_SIZE, most: int = MAX_FILES, pictures: int = 0) -> list[dict]:
    """The files that may be opened, sorted, agent.yaml first. `pictures`: how large a picture may be, when that is more."""
    if (code := code_of(root)) != root:
        theirs = [one for one in _listing(code, largest, most, pictures) if one["path"].split("/")[0] not in OURS]
        ours = [one for one in _listing(root, largest, most, pictures) if one["path"].split("/")[0] in OURS]
        return sorted([*ours, *theirs], key=_first)[:most]
    return _listing(root, largest, most, pictures)


def _first(one: dict) -> tuple:
    return "/" in one["path"], one["path"] != "agent.yaml", one["path"]


def _listing(root: Path, largest: int, most: int, pictures: int) -> list[dict]:
    found = []
    for here, folders, names in os.walk(root):
        relative = Path(here).relative_to(root)
        folders[:] = sorted(
            f for f in folders
            if allowed(f) and len(relative.parts) < MAX_DEPTH - 1 and not made_by_tool(os.path.join(here, f)) and not leads_out(os.path.join(here, f)))
        for name in names:
            about = os.lstat(os.path.join(here, name))
            if allowed(name) and name != "uv.lock" and stat.S_ISREG(about.st_mode) and about.st_size <= (max(largest, pictures) if Path(name).suffix.lower() in PICTURES else largest):
                found.append({"path": (relative / name).as_posix(), "size": about.st_size})
        if len(found) >= most:
            break
    return sorted(found, key=_first)[:most]
