"""Linux: process groups, and folders reached through descriptors."""

from __future__ import annotations

import asyncio
import contextlib
import os
import shlex
import shutil
import signal
import subprocess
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


async def start(*command: str, heard: Callable[[str], None] | None = None, private: bool = False, merged: bool = False, **options) -> tuple[asyncio.subprocess.Process, Group]:
    """Starts a program in a group of its own. What it writes to stderr goes to the service log, and to `heard`; with `private` nowhere,
    and with `merged` into its stdout."""
    errors = asyncio.subprocess.STDOUT if merged else asyncio.subprocess.DEVNULL if private else asyncio.subprocess.PIPE if heard else sys.stderr
    process = await asyncio.create_subprocess_exec(*command, stderr=errors, start_new_session=True, **options)
    group = Group(process.pid)
    if heard and not private:
        group.writing = asyncio.create_task(to_log(process.stderr, heard))
    return process, group


def tied(command: list[str]) -> list[str]:
    """The command, so that it ends when we do, also when we are killed. It needs a pipe as its stdin, held open."""
    return [sys.executable, "-I", str(Path(__file__).parents[1] / "worker" / "_dock_served.py"), *command]


def listens_widely(port: int) -> bool:
    """Whether something listens on this port for other computers too. False where that cannot be seen."""
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = Path(name).read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            local, _, state = line.split()[1:4]
            address, _, found = local.partition(":")
            loopback = address.endswith("7F") or address in ("00000000000000000000000001000000", "0000000000000000FFFF00000100007F")
            if state == "0A" and int(found, 16) == port and not loopback:
                return True
    return False


HANDS_OVER_LINKS = True


def browser(folder: Path) -> dict[str, str]:
    """A "browser" that only writes the address down. Programs start what BROWSER names, with the address after it."""
    link, script = shlex.quote(str(folder / "link")), folder / "browser"
    script.write_text(f'#!/bin/sh\nprintf "%s" "$1" > {link}.new && mv {link}.new {link}\n', encoding="utf-8")
    script.chmod(0o700)
    return {"BROWSER": str(script)}


# ---------- a fence around a program ----------


_fence: dict[str, tuple[str | None, bool]] = {}  # by the path of bwrap: why it cannot, and whether it can forbid namespaces inside


def bwrap_path() -> str | None:
    return os.environ.get("DOCK_BWRAP") or shutil.which("bwrap")


def installing() -> str:
    try:
        about = Path("/etc/os-release").read_text(encoding="utf-8")
    except OSError:
        about = ""
    words = {line.split("=", 1)[0]: line.split("=", 1)[1].strip('"') for line in about.splitlines() if "=" in line}
    known = f"{words.get('ID', '')} {words.get('ID_LIKE', '')}".split()
    for names, command in ((("debian", "ubuntu"), "sudo apt install bubblewrap"), (("fedora", "rhel"), "sudo dnf install bubblewrap"), (("arch",), "sudo pacman -S bubblewrap")):
        if set(names) & set(known):
            return f". Install it with: {command}"
    return ""


def _try(bwrap: str, *more: str) -> bool:
    """Tries it once for real: a setting of the system, or a container around us, can refuse."""
    command = [bwrap, "--unshare-all", "--unshare-user", *more, "--ro-bind", "/", "/", "--proc", "/proc", "--dev", "/dev", "--", "/bin/sh", "-c", "exit 0"]
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _fence_here() -> tuple[str | None, bool]:
    if not sys.platform.startswith("linux"):
        return "A fence is only on Linux", False
    bwrap = bwrap_path()
    if bwrap is None or not os.access(bwrap, os.X_OK):
        return f"A fence needs bubblewrap, which is not installed{installing()}", False
    if bwrap not in _fence:
        if not _try(bwrap):
            _fence[bwrap] = ("A fence needs namespaces of its own, which this system refuses (an AppArmor setting of Ubuntu, or a container)", False)
        else:
            _fence[bwrap] = (None, _try(bwrap, "--disable-userns"))
    return _fence[bwrap]


def fence_missing() -> str | None:
    """Why no fence can be made here, in one sentence."""
    return _fence_here()[0]


def fence_command(nests: bool) -> list[str]:
    """The beginning of a command that runs behind a fence. `nests`: what runs there makes namespaces of its own."""
    return [
        bwrap_path(), "--die-with-parent", "--new-session", "--unshare-all", "--unshare-user", "--cap-drop", "ALL",
        *(["--disable-userns"] if _fence_here()[1] and not nests else []),
    ]


# ---------- files ----------


def with_folder(variable: str, folder: str, command: str) -> str:
    folder = shlex.quote(folder)
    return f"mkdir -p {folder} && {variable}={folder} {command}"


def roots() -> list[str]:
    return ["/"]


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
