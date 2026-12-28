"""Windows: job objects, and folders that are held open and checked by their real path."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import errno
import logging
import msvcrt
import os
import secrets
import shutil
import stat
import subprocess
import sys
import time
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

from dock.system.heard import to_log
from dock.system.names import good_on_windows as good_name  # noqa: F401

log = logging.getLogger("dock")

# Without most of these, Python, sockets or the programs an agent starts do not work.
ENVIRONMENT = (
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "OS", "TEMP", "TMP", "HOME", "USERPROFILE",
    "HOMEDRIVE", "HOMEPATH", "USERNAME", "USERDOMAIN", "COMPUTERNAME", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
    "ALLUSERSPROFILE", "PUBLIC", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES",
    "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "TZ",
)
EXTRA = {"PYTHONUTF8": "1"}  # as on Linux; without it an agent that prints or saves a ✓ fails
VENV_PYTHON = Path("Scripts/python.exe")
LOCKS_FILES = True

HANDLE, DWORD, BOOL = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")


def _function(library, name: str, result, *arguments):
    function = getattr(library, name)
    function.restype, function.argtypes = result, arguments
    return function


CloseHandle = _function(kernel32, "CloseHandle", BOOL, HANDLE)
OpenProcess = _function(kernel32, "OpenProcess", HANDLE, DWORD, BOOL, DWORD)
CreateJobObject = _function(kernel32, "CreateJobObjectW", HANDLE, wintypes.LPVOID, wintypes.LPCWSTR)
AssignProcessToJobObject = _function(kernel32, "AssignProcessToJobObject", BOOL, HANDLE, HANDLE)
TerminateJobObject = _function(kernel32, "TerminateJobObject", BOOL, HANDLE, wintypes.UINT)
SetInformationJobObject = _function(
    kernel32, "SetInformationJobObject", BOOL, HANDLE, ctypes.c_int, wintypes.LPVOID, DWORD)
QueryInformationJobObject = _function(
    kernel32, "QueryInformationJobObject", BOOL, HANDLE, ctypes.c_int, wintypes.LPVOID, DWORD, wintypes.LPVOID)
# ResumeThread needs the handle of the thread, which Python's subprocess has closed by then. This takes the process.
NtResumeProcess = _function(ntdll, "NtResumeProcess", ctypes.c_long, HANDLE)
CreateFile = _function(
    kernel32, "CreateFileW", HANDLE, wintypes.LPCWSTR, DWORD, DWORD, wintypes.LPVOID, DWORD, DWORD, HANDLE)
GetFileType = _function(kernel32, "GetFileType", DWORD, HANDLE)
GetFileInformation = _function(
    kernel32, "GetFileInformationByHandleEx", BOOL, HANDLE, ctypes.c_int, wintypes.LPVOID, DWORD)
GetFinalPathName = _function(kernel32, "GetFinalPathNameByHandleW", DWORD, HANDLE, wintypes.LPWSTR, DWORD, DWORD)

INVALID_HANDLE = HANDLE(-1).value


def _problem(step: str) -> OSError:
    """The last error of Windows, as Python's own functions raise it, with the step that failed."""
    code = ctypes.get_last_error()
    return OSError(None, f"{step}: {ctypes.FormatError(code).strip()}", None, code)


# ---------- processes ----------

CREATE_SUSPENDED, CREATE_NO_WINDOW = 0x00000004, 0x08000000
PROCESS_TERMINATE, PROCESS_SET_QUOTA, PROCESS_SUSPEND_RESUME = 0x0001, 0x0100, 0x0800
JOB_ACCOUNTING, JOB_LIMITS = 1, 9
JOB_KILL_ON_CLOSE = 0x2000


class BasicLimits(ctypes.Structure):  # JOBOBJECT_BASIC_LIMIT_INFORMATION
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", DWORD), ("Affinity", ctypes.c_size_t), ("PriorityClass", DWORD), ("SchedulingClass", DWORD),
    ]


class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = [
        ("Basic", BasicLimits), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class Accounting(ctypes.Structure):  # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
    _fields_ = [
        ("TotalUserTime", ctypes.c_int64), ("TotalKernelTime", ctypes.c_int64),
        ("ThisPeriodTotalUserTime", ctypes.c_int64), ("ThisPeriodTotalKernelTime", ctypes.c_int64),
        ("TotalPageFaultCount", DWORD), ("TotalProcesses", DWORD), ("ActiveProcesses", DWORD),
        ("TotalTerminatedProcesses", DWORD),
    ]


class Group:
    """A job object. What a process in it starts is in it too and cannot leave. Windows ends all of them when the
    last handle of the job is closed. Only this service has one, so that also happens when the service is killed."""

    def __init__(self, pid: int) -> None:
        """Takes in a process that was started suspended, and lets it run."""
        self.writing: asyncio.Task | None = None
        self.job = CreateJobObject(None, None)  # child processes do not inherit this handle
        if not self.job:
            raise _problem("CreateJobObject")
        limits = Limits()
        limits.Basic.LimitFlags = JOB_KILL_ON_CLOSE
        if not SetInformationJobObject(self.job, JOB_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)):
            raise _problem("SetInformationJobObject")
        process = OpenProcess(PROCESS_TERMINATE | PROCESS_SET_QUOTA | PROCESS_SUSPEND_RESUME, False, pid)
        if not process:
            raise _problem("OpenProcess")
        try:
            if not AssignProcessToJobObject(self.job, process):
                raise _problem("AssignProcessToJobObject")
            if (status := NtResumeProcess(process)) < 0:
                raise OSError(f"NtResumeProcess: status {status & 0xFFFFFFFF:#x}")
        finally:
            CloseHandle(process)

    def kill(self) -> None:
        TerminateJobObject(self.job, 1)

    def active(self) -> int:
        about = Accounting()
        if not QueryInformationJobObject(self.job, JOB_ACCOUNTING, ctypes.byref(about), ctypes.sizeof(about), None):
            return 0
        return about.ActiveProcesses

    async def gone(self) -> None:
        """Waits until all have ended, as they keep their files locked until then, and their last words are logged."""
        deadline = time.monotonic() + 5
        while self.active():
            if time.monotonic() > deadline:
                log.warning("Processes of an agent are still ending after 5 seconds")
                break
            await asyncio.sleep(0.01)
        if self.writing is not None:
            await asyncio.wait([self.writing], timeout=1)

    def __del__(self) -> None:
        if getattr(self, "job", None):
            CloseHandle(self.job)
            self.job = None


async def start(*command: str, heard: Callable[[str], None] | None = None, private: bool = False, merged: bool = False, **options) -> tuple[asyncio.subprocess.Process, Group]:
    """Starts a program without a window, in a job of its own. What it writes to stderr goes to the service log, and to `heard`; with `private` nowhere."""
    # Suspended, so that it is in the job before it can start anything. This matters from the first moment: the
    # python.exe of a virtual environment does nothing but start the real one.
    # stderr is a pipe: a program without a window has another console, and cannot write to the one of the service.
    errors = asyncio.subprocess.STDOUT if merged else asyncio.subprocess.DEVNULL if private else asyncio.subprocess.PIPE
    process = await asyncio.create_subprocess_exec(
        *command, stderr=errors, creationflags=CREATE_SUSPENDED | CREATE_NO_WINDOW, **options)
    try:
        group = Group(process.pid)
    except BaseException:
        with contextlib.suppress(OSError):  # it may be gone already
            process.kill()
        raise
    if not private and not merged:
        group.writing = asyncio.create_task(to_log(process.stderr, heard))
    return process, group


def tied(command: list[str]) -> list[str]:
    """As it is: the job object ends it when we do."""
    return command


def listens_widely(port: int) -> bool:
    """Whether something listens on this port for other computers too."""
    try:
        said = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=20, creationflags=CREATE_NO_WINDOW).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    local = [parts[1] for parts in map(str.split, said.splitlines()) if len(parts) > 3 and parts[0] == "TCP" and parts[2].endswith(":0")]  # those that listen
    return any(one.endswith(f":{port}") and not one.startswith(("127.", "[::1]")) for one in local)


HANDS_OVER_LINKS = False


def browser(folder: Path) -> dict[str, str]:
    """Nothing: programs here open the browser of the person themselves."""
    return {}



# ---------- files ----------

ACCESS_DENIED, NOT_SAME_DEVICE, SHARING_VIOLATION, LOCK_VIOLATION = 5, 17, 32, 33
PATIENCE = 3.0  # a virus scanner or the search index opens new files for a moment
GENERIC_READ, GENERIC_WRITE, LIST_FOLDER, READ_ATTRIBUTES = 0x80000000, 0x40000000, 0x0001, 0x0080
SHARE_READ, SHARE_WRITE, SHARE_DELETE = 1, 2, 4
CREATE_NEW, OPEN_EXISTING = 1, 3
FOLDERS_TOO, LINK_ITSELF = 0x02000000, 0x00200000  # FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT
ATTRIBUTE_TAG_INFO, FILE_TYPE_DISK = 9, 1


class InUse(OSError):
    """Another program has the file open, or Windows does not let us change it."""


def roots() -> list[str]:
    return os.listdrives()


def with_folder(variable: str, folder: str, command: str) -> str:
    """For PowerShell."""
    folder = "'" + folder.replace("'", "''") + "'"
    return f"mkdir -Force {folder} | Out-Null; $env:{variable} = {folder}; {command}"


def left_out(path: str) -> bool:
    """Symbolic links, junctions and everything else that stands for another place: a copy would bring in what is
    there, and making a link needs special rights."""
    return bool(os.lstat(path).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def retry(work, *args):
    deadline = time.monotonic() + PATIENCE
    while True:
        try:
            return work(*args)
        except OSError as error:
            if error.winerror not in (ACCESS_DENIED, SHARING_VIOLATION, LOCK_VIOLATION):
                raise
            if time.monotonic() > deadline:
                log.warning("Windows refuses %s: %s", getattr(work, "__name__", "an operation"), error)
                raise InUse(errno.EACCES, "In use by another program, or read-only") from error
        time.sleep(0.05)


def move(source: Path, target: Path) -> None:
    # Not shutil.move at once: with a folder that is in use, it copies all and then deletes only a part.
    try:
        retry(os.rename, source, target)
    except OSError as error:
        if error.winerror != NOT_SAME_DEVICE:
            raise
        # The target is on another drive. First a new name here, which works only when nothing is in use.
        leaving = Path(source).with_name(f".old-{secrets.token_hex(6)}")
        retry(os.rename, source, leaving)
        shutil.move(leaving, target)


class Handle:
    """An open file or folder; a link is opened itself, not what it leads to."""

    def __init__(self, path: str, access: int, share: int, how: int, follow: bool = False) -> None:
        flags = FOLDERS_TOO | (0 if follow else LINK_ITSELF)
        self.value = CreateFile(path, access | READ_ATTRIBUTES, share, None, how, flags, None)
        if self.value == INVALID_HANDLE:
            raise _problem("CreateFile")

    def close(self) -> None:
        CloseHandle(self.value)

    def attributes(self) -> int:
        found = (DWORD * 2)()  # FILE_ATTRIBUTE_TAG_INFO: the attributes, and the kind of link
        if GetFileType(self.value) != FILE_TYPE_DISK:
            raise OSError("Not a file on a disk")
        if not GetFileInformation(self.value, ATTRIBUTE_TAG_INFO, found, ctypes.sizeof(found)):
            raise _problem("GetFileInformationByHandleEx")
        return found[0]

    def path(self) -> str:
        r"""The real path, as \\?\C:\folder\file, with long names and with upper and lower case as on the disk."""
        text = ctypes.create_unicode_buffer(32768)
        length = GetFinalPathName(self.value, text, len(text), 0)
        if length == 0:
            raise _problem("GetFinalPathNameByHandle")
        if length >= len(text):
            raise OSError("The path is too long")
        return text.value


class Folder:
    """Every folder on the way is held open, so that nobody can rename or replace it, and must be a real folder.
    What is opened in it must have the very path that was asked for, letter by letter. So links, short names
    (SECRET~1) and another spelling (.ENV) lead nowhere. Each of them is an OSError."""

    def __init__(self, root: Path, parts: list[str], create: bool = False) -> None:
        self.held: list[Handle] = []
        try:
            # The agent's folder itself may be a link, as on Linux. Nothing below it may.
            self.path = self._hold(str(root), follow=True).path().rstrip("\\")
            for part in parts:
                below = f"{self.path}\\{part}"
                if create:
                    with contextlib.suppress(FileExistsError):
                        os.mkdir(below)
                if self._hold(below).path() != below:
                    raise OSError("Not a folder of the agent")
                self.path = below
        except BaseException:
            self.close()
            raise

    def _hold(self, path: str, follow: bool = False) -> Handle:
        # Without SHARE_DELETE, which is what keeps others from renaming it.
        handle = retry(Handle, path, LIST_FOLDER, SHARE_READ | SHARE_WRITE, OPEN_EXISTING, follow)
        self.held.append(handle)
        about = handle.attributes()
        if not about & stat.FILE_ATTRIBUTE_DIRECTORY or (about & stat.FILE_ATTRIBUTE_REPARSE_POINT and not follow):
            raise OSError("Not a folder of the agent")
        return handle

    def close(self) -> None:
        while self.held:
            self.held.pop().close()

    def _open(self, name: str, access: int, how: int, mode: str):
        path = f"{self.path}\\{name}"
        handle = retry(Handle, path, access, SHARE_READ | SHARE_WRITE | SHARE_DELETE, how)
        try:
            if (handle.attributes() & (stat.FILE_ATTRIBUTE_DIRECTORY | stat.FILE_ATTRIBUTE_REPARSE_POINT)
                    or handle.path() != path):
                raise OSError("Not a file of the agent")
            descriptor = msvcrt.open_osfhandle(handle.value, os.O_NOINHERIT | (os.O_RDONLY if mode == "rb" else 0))
        except BaseException:
            handle.close()
            raise
        return os.fdopen(descriptor, mode)  # closes the handle too

    def open(self, name: str):
        return self._open(name, GENERIC_READ, OPEN_EXISTING, "rb")

    def create(self, name: str, mode: int):
        return self._open(name, GENERIC_WRITE, CREATE_NEW, "wb")

    def replace(self, name: str, new: str) -> None:
        # `name` was opened here, so this folder is not empty, and only an empty one can be made a link.
        retry(os.replace, f"{self.path}\\{name}", f"{self.path}\\{new}")

    def unlink(self, name: str) -> None:
        retry(os.unlink, f"{self.path}\\{name}")


def fence_missing() -> str | None:
    return "A fence is only on Linux"


def fence_command(nests: bool) -> list[str]:
    raise OSError(fence_missing())
