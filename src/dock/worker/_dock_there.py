"""The part of agent-dock inside a sandbox. Python 3.11 and the standard library only, as it runs before anything is installed.

`setup` installs what an agent needs, `run` starts its process, `relay` passes its model requests back to agent-dock.
See docs/design/sandbox.md.
"""

from __future__ import annotations

import asyncio
import base64
import itertools
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # with agent/, worker/, state/ and what is installed
RUNNING = ROOT / "running"  # one file for each of ours, named after its process
UV = "uv==0.12.15"


class Problem(Exception):
    """One sentence, and what the program said."""

    def __init__(self, text: str, said: str = "") -> None:
        super().__init__(text)
        self.said = said


def find_programs() -> None:
    more = [str(ROOT / "programs/node_modules/.bin"), str(Path.home() / ".local/bin")]
    os.environ["PATH"] = os.pathsep.join([*more, os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")])


def kept(name: str) -> str:
    try:
        return (ROOT / name).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


def step(problem: str, *command: str, cwd: Path = ROOT) -> None:
    """Runs a program to its end. Our standard output is only for the answer, so its own goes to the log."""
    try:
        done = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except FileNotFoundError:
        raise Problem(f"{problem}: {command[0]} is not installed in the sandbox") from None
    except OSError as error:
        raise Problem(f"{problem}: {error.strerror or error}") from None
    said = done.stdout.decode("utf-8", "replace")
    sys.stderr.write(said)
    if done.returncode != 0:
        raise Problem(problem, said[-8000:])


def end_others() -> None:
    """Ends what is left of an agent-dock that was killed."""
    for note in RUNNING.glob("*"):
        try:
            if b"_dock_there.py" in Path(f"/proc/{note.name}/cmdline").read_bytes():
                os.kill(int(note.name), signal.SIGTERM)
        except (OSError, ValueError):
            pass
        note.unlink(missing_ok=True)


def remove_old_files() -> None:
    """Files of the agent that were sent before and are gone now. What it wrote itself stays."""
    now, before = kept("files.json"), kept("files.before.json")
    if now == before:
        return
    for path in set(json.loads(before or "[]")) - set(json.loads(now)):
        (ROOT / "agent" / path).unlink(missing_ok=True)
    (ROOT / "files.before.json").write_text(now, encoding="utf-8")


def python(name: str, packages: list[str]) -> str:
    if shutil.which("uv") is None:
        step("uv could not be installed in the sandbox", "python3", "-m", "pip", "install", "--quiet", "--user", "--break-system-packages", UV)
    agent, why = ROOT / "agent", f"Could not install the packages of {name} in the sandbox"
    if (agent / "pyproject.toml").is_file():
        step(why, "uv", "sync", "--quiet", "--project", str(agent))
        return str(agent / ".venv/bin/python")
    own, wanted = ROOT / "python", json.dumps(packages)
    if kept("python.json") != wanted:
        step(why, "uv", "venv", "--quiet", "--clear", "--python", ">=3.12,<3.15", str(own))
        if packages:
            step(why, "uv", "pip", "install", "--quiet", "--python", str(own), *packages)
        (ROOT / "python.json").write_text(wanted, encoding="utf-8")
    return str(own / "bin/python")


def setup(order: dict) -> dict:
    name = order["name"]
    for folder in ("agent", "state", "look", "running", "work"):
        (ROOT / folder).mkdir(exist_ok=True)
    if order["first"]:
        end_others()
    remove_old_files()
    if order["programs"] and kept("programs.json") != (wanted := json.dumps(order["programs"])):
        place = ROOT / "programs"
        place.mkdir(exist_ok=True)
        (place / ".npmrc").write_text("".join(f"allow-scripts={one}\n" for one in order["programs"]["scripts"]), encoding="utf-8")
        step(f"Could not install the program of {name} in the sandbox", "npm", "install", "--prefix", str(place), "--no-audit", "--no-fund", "--save-exact", *order["programs"]["packages"])
        (ROOT / "programs.json").write_text(wanted, encoding="utf-8")
    found = python(name, order["packages"]) if order["python"] else None
    if order["build"] and kept("built") != order["version"]:
        for command in order["build"]:
            step(f"Could not build {name}", *command, cwd=ROOT / "agent")
        (ROOT / "built").write_text(order["version"], encoding="utf-8")
    return {"ok": True, "python": found}


def note_us() -> Path:
    note = RUNNING / str(os.getpid())
    note.touch()
    return note


def run(folder: str, command: list[str]) -> int:
    """Starts a program in a group of its own, and ends the whole group with it, or when we are told to stop."""
    note, child = note_us(), None

    def end(*_) -> None:
        if child is not None:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except OSError:
                pass

    try:
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})  # until there is something to end
        signal.signal(signal.SIGTERM, end)
        try:
            child = subprocess.Popen(command, cwd=folder, start_new_session=True, preexec_fn=lambda: signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM}))
        except OSError as error:
            print(f"{command[0]} could not be started in the sandbox: {error.strerror or error}", file=sys.stderr)
            return 127
        finally:
            signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})
        code = child.wait()
        end()
        return code if code >= 0 else 128 - code
    finally:
        note.unlink(missing_ok=True)


async def relay() -> None:
    """A port here whose connections go through our standard input and output, one JSON object for each piece."""
    ids, open_ = itertools.count(1), {}

    def say(**message) -> None:
        sys.stdout.write(json.dumps(message) + "\n")
        sys.stdout.flush()

    async def arrived(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        number = next(ids)
        open_[number] = writer
        say(id=number)
        try:
            while data := await reader.read(65536):
                say(id=number, data=base64.b64encode(data).decode())
        except OSError:
            pass
        finally:
            open_.pop(number, None)
            say(id=number, end=True)
            writer.close()

    server = await asyncio.start_server(arrived, "127.0.0.1", 0)
    say(port=server.sockets[0].getsockname()[1])
    lines: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def read() -> None:
        for line in sys.stdin:
            loop.call_soon_threadsafe(lines.put_nowait, line)
        os._exit(0)

    threading.Thread(target=read, daemon=True).start()
    while True:
        message = json.loads(await lines.get())
        if writer := open_.get(message["id"]):
            if "data" in message:
                writer.write(base64.b64decode(message["data"]))
            else:
                writer.close()


def give(folder: str, path: str, largest: int) -> dict:
    """A file for the service, which checks its name. Only from the agent's folder and the temporary one."""
    roots = [os.path.realpath(one) for one in (folder, tempfile.gettempdir())]
    real = os.path.realpath(os.path.join(folder, path))
    if not any(real.startswith(root + os.sep) for root in roots):
        return {"problem": "is not in the agent's folder and not a temporary file"}
    try:
        if not os.path.isfile(real):
            return {"problem": "is not a file"}
        if os.path.getsize(real) > largest:
            return {"problem": f"is too large. A file can have at most {largest // 1024 // 1024} MB"}
        return {"path": real, "roots": roots, "data": base64.b64encode(Path(real).read_bytes()).decode()}
    except OSError:
        return {"problem": "could not be opened"}


def main() -> int:
    find_programs()
    what, *rest = sys.argv[1:]
    if what == "setup":
        try:
            answer = setup(json.loads(rest[0]))
        except Problem as problem:
            answer = {"ok": False, "problem": str(problem), "said": problem.said}
        print(json.dumps(answer))
        return 0
    if what == "give":
        print(json.dumps(give(rest[0], rest[1], int(rest[2]))))
        return 0
    if what == "run":
        return run(rest[0], rest[1:])
    note = note_us()
    signal.signal(signal.SIGTERM, lambda *_: (note.unlink(missing_ok=True), os._exit(0)))
    asyncio.run(relay())
    return 0


if __name__ == "__main__":
    sys.exit(main())
