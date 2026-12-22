"""Linux: process groups, and folders reached through descriptors."""

from __future__ import annotations

import asyncio
import contextlib
import os
import shlex
import shutil
import signal
import sys
from collections.abc import Callable
from pathlib import Path

from dock.system.heard import to_log

ENVIRONMENT = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LANGUAGE", "TZ", "TMPDIR")
EXTRA: dict[str, str] = {}
VENV_PYTHON = Path("bin/python")
LOCKS_FILES = False
FOLDER = os.O_RDONLY | os.O_DIRECTORY


class InUse(OSError):
    """Another program has the file open. Does not happen here."""


# ---------- processes ----------


class Group:
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.writing: asyncio.Task | None = None  # what it says is still being read

    def kill(self) -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(self.pid, signal.SIGKILL)

    async def gone(self) -> None:
        """Files that are open can be moved here, so only its last words are waited for."""
        if self.writing is not None:
            await asyncio.wait([self.writing], timeout=1)


async def start(*command: str, heard: Callable[[str], None] | None = None, **options) -> tuple[asyncio.subprocess.Process, Group]:
    """Starts a program in a group of its own. What it writes to stderr goes to the service log, and to `heard`."""
    process = await asyncio.create_subprocess_exec(*command, stderr=asyncio.subprocess.PIPE if heard else sys.stderr, start_new_session=True, **options)
    group = Group(process.pid)
    if heard:
        group.writing = asyncio.create_task(to_log(process.stderr, heard))
    return process, group


# ---------- files ----------


def with_folder(variable: str, folder: str, command: str) -> str:
    folder = shlex.quote(folder)
    return f"mkdir -p {folder} && {variable}={folder} {command}"


def good_name(name: str) -> bool:
    return True


def left_out(path: str) -> bool:
    return False


def retry(work, *args):
    return work(*args)


def move(source: Path, target: Path) -> None:
    shutil.move(source, target)


class Folder:
    """Every folder on the way is opened from the one above it without following links, and files are opened from
    there. So a link cannot lead out, also when one is put in place at the last moment. A link is an OSError."""

    def __init__(self, root: Path, parts: list[str], create: bool = False) -> None:
        self.fd = os.open(root, FOLDER)
        try:
            for part in parts:
                if create:
                    with contextlib.suppress(FileExistsError):
                        os.mkdir(part, dir_fd=self.fd)
                below = os.open(part, FOLDER | os.O_NOFOLLOW, dir_fd=self.fd)
                os.close(self.fd)
                self.fd = below
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        os.close(self.fd)

    def open(self, name: str):
        # Not blocking, as opening a pipe would wait for its other end.
        return os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd), "rb")

    def create(self, name: str, mode: int):
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        return os.fdopen(os.open(name, flags, mode, dir_fd=self.fd), "wb")

    def replace(self, name: str, new: str) -> None:
        os.replace(name, new, src_dir_fd=self.fd, dst_dir_fd=self.fd)

    def unlink(self, name: str) -> None:
        os.unlink(name, dir_fd=self.fd)
