"""Reading and writing the text files of one agent, and nothing outside its folder.

Every folder on the way is opened without following links, and the file is opened from there. So a
link cannot lead out, also when one is put in place at the last moment.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import secrets
import stat
from pathlib import Path

MAX_SIZE = 512 * 1024
MAX_FILES = 500
MAX_DEPTH = 8
SKIPPED = {"__pycache__", "node_modules"}
# Names starting with a dot are refused as well: .env, .venv, .git.
REFUSED = re.compile(
    r"\.env$|\.(pem|key|p12|pfx|jks|keystore|asc|gpg|kdbx)$|^id_(rsa|dsa|ecdsa|ed25519)|\.(sqlite|sqlite3|db)([-.].*)?$"
    r"|^(credentials|secrets?)(\..*)?$", re.IGNORECASE,
)


class FileProblem(Exception):
    def __init__(self, message: str, status: int = 400, **more) -> None:
        super().__init__(message)
        self.status, self.more = status, more


def allowed(name: str) -> bool:
    return not name.startswith(".") and name not in SKIPPED and not REFUSED.search(name)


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
    """A descriptor of the folder that holds the file."""
    flags = os.O_RDONLY | os.O_DIRECTORY
    current = os.open(root, flags)
    try:
        for part in parts:
            if create:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(part, dir_fd=current)
            below = os.open(part, flags | os.O_NOFOLLOW, dir_fd=current)
            os.close(current)
            current = below
        yield current
    except FileNotFoundError:
        raise FileProblem("There is no such file", 404) from None
    except OSError as error:  # a link, or a file where a folder should be
        raise FileProblem("This file cannot be opened here", 403) from error
    finally:
        os.close(current)


def _read(fd: int, name: str) -> bytes:
    # Not blocking, as opening a pipe would wait for its other end.
    file = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(file, "rb") as opened:
        about = os.fstat(file)
        if not stat.S_ISREG(about.st_mode):
            raise FileProblem("This file cannot be opened here", 403)
        if about.st_size > MAX_SIZE:
            raise FileProblem("This file is too large to open here", 413)
        return opened.read(MAX_SIZE + 1)


def read(root: Path, path: str) -> dict:
    *folders, name = parts_of(path)
    with folder(root, folders) as fd:
        data = _read(fd, name)
    try:
        text = data.decode("utf-8")
        if "\0" in text:
            raise ValueError
    except ValueError:
        raise FileProblem("This is not a text file", 415) from None
    return {"path": path, "text": text, "version": version_of(data)}


def write(root: Path, path: str, text: str, version: str | None) -> dict:
    """Saves the file if it still is as the writer saw it. `version` None: it must not exist yet."""
    *folders, name = parts_of(path)
    data = encode(text)
    with folder(root, folders, create=version is None) as fd:
        mode = _same_version(fd, name, version)
        partial = f".dock-{secrets.token_hex(8)}.tmp"
        file = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=fd)
        try:
            with os.fdopen(file, "wb") as opened:
                opened.write(data)
                opened.flush()
                os.fsync(file)
            _same_version(fd, name, version)
            os.replace(partial, name, src_dir_fd=fd, dst_dir_fd=fd)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(partial, dir_fd=fd)
            raise
    return {"path": path, "version": version_of(data)}


def remove(root: Path, path: str, version: str, trash: Path) -> None:
    """Moves one file into the trash folder."""
    *folders, name = parts_of(path)
    with folder(root, folders) as fd:
        _same_version(fd, name, version)
        data = _read(fd, name)
        trash.mkdir(parents=True, mode=0o700)
        (trash / name).write_bytes(data)
        os.unlink(name, dir_fd=fd)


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


def _same_version(fd: int, name: str, version: str | None) -> int:
    """The file's mode, after checking that nobody changed it."""
    try:
        data = _read(fd, name)
        mode = stat.S_IMODE(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode)
    except FileNotFoundError:
        if version is None:
            return 0o644
        raise FileProblem("The file was removed meanwhile", 409, version=None) from None
    if version is None:
        raise FileProblem("There is already a file with this name", 409, version=version_of(data))
    if version_of(data) != version:
        raise FileProblem("The file was changed meanwhile", 409, version=version_of(data))
    return mode


def listing(root: Path) -> list[dict]:
    """The files that may be opened, sorted, agent.yaml first."""
    found = []
    for here, folders, names in os.walk(root):
        relative = Path(here).relative_to(root)
        folders[:] = sorted(f for f in folders if allowed(f) and len(relative.parts) < MAX_DEPTH - 1)
        for name in names:
            about = os.lstat(os.path.join(here, name))
            if allowed(name) and name != "uv.lock" and stat.S_ISREG(about.st_mode) and about.st_size <= MAX_SIZE:
                found.append({"path": (relative / name).as_posix(), "size": about.st_size})
        if len(found) >= MAX_FILES:
            break
    return sorted(found, key=lambda f: ("/" in f["path"], f["path"] != "agent.yaml", f["path"]))[:MAX_FILES]
