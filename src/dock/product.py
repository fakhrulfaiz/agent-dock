"""A harness as a program of its own: one file that installs a command with its name. Agent-dock need not be there.

The file is a wheel with the harness, the part of agent-dock that runs it, and what both need. `uv tool install` puts it into an environment of its own.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import time
import zipfile
from collections.abc import Callable
from dataclasses import asdict
from importlib import metadata
from pathlib import Path

from dock import harness, limits, packing, system
from dock.agents import Agent
from dock.files import FileProblem
from dock.process import AgentError
from dock.prices import prices, read as read_price

COMMAND = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")
LEFT_OUT = {"page", "skills", "__pycache__"}  # of agent-dock: the web page, and what coding agents read
STAMP = "stamp.json"
SETTINGS = "harness.yaml"
UPDATE_CHECK_FILE = "update-check.json"
UPDATE_CHECK_TTL = 24 * 3600
UPDATE_CHECK_TIMEOUT = 1.5


# ---------- making the file ----------


def hindrance(agent: Agent) -> str | None:
    """Why it cannot be a program of its own."""
    if not agent.kind.harness:
        return "Only a harness can become a program"
    if agent.problem:
        return agent.problem
    if "DOCK_FOLDER" not in (agent.directory / "harness.py").read_text(encoding="utf-8"):
        return f"The harness.py of {agent.name} is from before programs. It has to take DOCK_FOLDER as its folder, see docs/harness.md"
    if agent.in_sandbox:
        return f"{agent.name} runs in a sandbox, so it cannot work in a folder of another computer. Remove runs_in from its agent.yaml first"
    if agent.agents:
        return f"{agent.name} asks other agents, which would not be there. Remove agents from its agent.yaml first"
    return None


def requirements() -> list[str]:
    """What agent-dock needs, with its part for the terminal."""
    found = []
    for one in metadata.requires("agent-dock") or []:
        needed, _, when = one.partition(";")
        if "extra" not in when:
            found.append(one)
        elif "terminal" in when:
            found.append(needed.strip())
    return found


COLORS = {"", "blue", "green", "amber", "purple", "coral", "teal"}


def clean_look(look: dict | None) -> dict:
    """Validates optional CLI look settings: title, color, greeting."""
    if not look:
        return {}
    if not isinstance(look, dict):
        raise FileProblem("look must be an object with title, color and greeting")
    title = " ".join(str(look.get("title") or "").split())[:60]
    color = str(look.get("color") or "").strip().lower()
    if color and color not in COLORS and not re.fullmatch(r"#[0-9a-f]{6}", color):
        raise FileProblem("color must be one of blue, green, amber, purple, coral, teal, or #rrggbb")
    greeting = " ".join(str(look.get("greeting") or "").split())[:200]
    return {k: v for k, v in (("title", title), ("color", color), ("greeting", greeting)) if v}


def made(agent: Agent, command: str, memory: bool = False, update: dict | None = None, look: dict | None = None, runs: dict | None = None) -> tuple[str, bytes, str]:
    """The name and the content of the file, and a mark that is the same as long as nothing in it changes. `memory`: with what it remembers, which may be private.
    `update`: the `address` where `<command> update` asks for a newer one, and its `key`. `look`: optional title, color, greeting. `runs`: opt-in reporting to Agent dock."""
    if why := hindrance(agent):
        raise FileProblem(why)
    from dock.helper import of_tests
    from dock.improving import LESSONS

    if not COMMAND.fullmatch(command) or len(command) > 40:
        raise FileProblem("The command must be small letters, digits and single hyphens, and begin with a letter")
    style = clean_look(look)
    module, project = f"harness_{command.replace('-', '_')}", f"agent-dock-harness-{command}"
    now = time.gmtime()
    version = f"{now.tm_year}.{now.tm_mon}.{now.tm_mday}.{now.tm_hour * 3600 + now.tm_min * 60 + now.tm_sec}"
    contents: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory() as scratch:
        target = Path(scratch)
        packing.copy(agent, target)
        for file in sorted(one for one in target.rglob("*") if one.is_file()):
            path, data = file.relative_to(target).as_posix(), file.read_bytes()
            if path.split("/")[0] == "work" or path.startswith("memory/") and not memory or path == LESSONS or of_tests(path):
                continue
            if path == "agent.yaml":  # it works in the folder where it is started
                data = re.sub(rb"(?m)^folder:.*\n?", b"", data)
            contents[f"{module}/files/{path}"] = data
    if not memory and (agent.directory / "memory/MEMORY.md").is_file():
        contents[f"{module}/files/memory/MEMORY.md"] = b"# What to remember\n"
    contents[f"{module}/__init__.py"] = b"from pathlib import Path\n\n\ndef main():\n    from dock.product import main\n\n    main(Path(__file__).parent)\n"
    ours = Path(__file__).parent
    for file in sorted(ours.rglob("*")):
        inside = file.relative_to(ours)
        if file.is_file() and inside.parts[0] not in LEFT_OUT and "__pycache__" not in inside.parts:
            contents[f"dock/{inside.as_posix()}"] = file.read_bytes()
    costs = {name: asdict(price) for name in filter(None, (agent.model, *agent.models)) if (price := prices.custom(name))}
    about = {"id": agent.id, "command": command, "name": agent.name, "prices": costs, **({"look": style} if style else {})}
    mark = hashlib.sha256(json.dumps([about, requirements(), sorted((path, hashlib.sha256(data).hexdigest()) for path, data in contents.items())]).encode()).hexdigest()
    contents[f"{module}/about.json"] = json.dumps({**about, "version": version, "mark": mark, "update": update, **({"runs": runs} if runs else {})}, ensure_ascii=False).encode()
    info = f"{project.replace('-', '_')}-{version}.dist-info"
    summary = " ".join((agent.description or agent.name).split())
    contents[f"{info}/METADATA"] = "\n".join([
        "Metadata-Version: 2.1", f"Name: {project}", f"Version: {version}", f"Summary: {summary}", "Requires-Python: >=3.12,<3.15", *(f"Requires-Dist: {one}" for one in requirements()), "",
    ]).encode()
    contents[f"{info}/WHEEL"] = b"Wheel-Version: 1.0\nGenerator: agent-dock\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    contents[f"{info}/entry_points.txt"] = f"[console_scripts]\n{command} = {module}:main\n".encode()
    seal = lambda data: base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    record = "".join(f"{path},sha256={seal(data)},{len(data)}\n" for path, data in contents.items()) + f"{info}/RECORD,,\n"
    with tempfile.TemporaryFile() as out:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as wheel:
            for path, data in (*contents.items(), (f"{info}/RECORD", record.encode())):
                wheel.writestr(path, data)
        out.seek(0)
        return f"{project.replace('-', '_')}-{version}-py3-none-any.whl", out.read(), mark


# ---------- the program ----------


def home_of(command: str) -> Path:
    """Where its settings, memory, keys and chats are on this computer. An update of the program keeps them."""
    if given := os.environ.get("HARNESS_HOME"):
        return Path(given).expanduser().resolve() / command
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / "agent-dock-harness" / command


def settle(shipped: Path, about: dict, home: Path) -> Path:
    """Puts the files of this version into its home. What it remembers and the switches of the person stay. Returns the folder with the agent."""
    folder, stamp = home / "agents" / about["id"], home / STAMP
    try:
        before = json.loads(stamp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        before = {"version": None, "files": [], "settings": None}
    if before["version"] == about["version"]:
        return folder
    seal = lambda file: hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else None
    new = {file.relative_to(shipped).as_posix() for file in shipped.rglob("*") if file.is_file() and "__pycache__" not in file.parts}
    kept = {SETTINGS} if before["settings"] and seal(folder / SETTINGS) not in (None, before["settings"]) else set()
    for path in set(before["files"]) - new:
        if not path.startswith("memory/"):
            (folder / path).unlink(missing_ok=True)
    for path in new - kept:
        if path.startswith("memory/") and (folder / path).exists():
            continue
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(shipped / path, folder / path)
    for one in (home, home / "agents"):
        one.chmod(0o700)
    partial = stamp.with_suffix(".new")
    partial.write_text(json.dumps({"version": about["version"], "files": sorted(new), "settings": seal(shipped / SETTINGS)}), encoding="utf-8")
    system.retry(os.replace, partial, stamp)
    return folder


def unlock(home: Path) -> None:
    """Opens the keys that were set here. They are sealed with a token that only this person can read."""
    from dock.keys import keys

    file = home / "token"
    if not file.exists():
        with os.fdopen(os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
            out.write(secrets.token_hex(32))
    keys.open(home / "state", file.read_text(encoding="utf-8").strip())


def update(about: dict, home: Path) -> None:
    """Asks the agent-dock it comes from for a newer one, and has uv install that. Ends the program."""
    import subprocess

    import httpx

    command = about["command"]
    if not (where := about.get("update")):
        raise SystemExit(f"This {command} was made without updates. Get it again in agent-dock, with updates on")
    try:
        got = httpx.get(where["address"], params={"mark": about["mark"], "from": where["address"]}, headers={"Authorization": f"Bearer {where['key']}"}, timeout=120)
    except httpx.HTTPError as problem:
        raise SystemExit(f"agent-dock at {httpx.URL(where['address']).host} does not answer: {str(problem) or type(problem).__name__}. {command} stays as it is") from None
    if got.status_code == 204:
        raise SystemExit(f"{command} is up to date")
    name = got.headers.get("x-name", "")
    if got.status_code != 200 or not re.fullmatch(r"[a-z0-9_.-]+\.whl", name):
        try:
            why = got.json()["error"]
        except (ValueError, KeyError, TypeError):
            why = f"It answered with {got.status_code}"
        raise SystemExit(f"{why}. {command} stays as it is")
    place = home / "update"
    shutil.rmtree(place, ignore_errors=True)
    place.mkdir(parents=True, mode=0o700)
    (place / name).write_bytes(got.content)
    install = ["uv", "tool", "install", "--python", "3.14", "--force", str(place / name)]
    if os.name == "nt":  # a program that runs cannot be replaced there
        raise SystemExit(f"The new version is here. Install it with:\n{subprocess.list2cmdline(install)}")
    if (uv := shutil.which("uv")) is None:
        raise SystemExit(f"uv is not found. Install the new version with:\n{' '.join(install)}")
    sys.stdout.flush()
    os.execv(uv, install)  # takes the place of this program, whose files it replaces


def _update_target(stamp: dict) -> tuple[str, str | None] | None:
    raw = stamp.get("updates") or stamp.get("update")
    if isinstance(raw, dict):
        url, key = raw.get("address"), raw.get("key")
    elif isinstance(raw, str):
        url, key = raw, None
    else:
        return None
    if not isinstance(url, str) or not url:
        return None
    return url, key if isinstance(key, str) and key else None


def _fetch_update(url: str, stamp: dict, key: str | None) -> dict | None:
    import httpx

    headers = {"Authorization": f"Bearer {key}"} if key else {}
    params = {"mark": stamp["mark"], "from": url} if stamp.get("mark") else {}
    response = httpx.get(url, params=params or None, headers=headers or None, timeout=UPDATE_CHECK_TIMEOUT)
    if response.status_code == 204:
        return {"version": stamp.get("version")}
    if response.status_code != 200:
        return None
    if response.headers.get("content-type", "").startswith("application/json"):
        data = response.json()
        return data if isinstance(data, dict) else None
    name = response.headers.get("x-name", "")
    if name.endswith(".whl"):
        parts = name[:-4].split("-")
        return {"version": parts[1] if len(parts) >= 3 and parts[1] else name}
    try:
        data = response.json()
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def check_update(
    stamp: dict,
    state_dir: Path,
    fetch: Callable[[str], dict] | None = None,
    now: float | None = None,
) -> str | None:
    """Checks for a newer CLI version once every 24 hours and returns a notice line if one exists."""
    command, current, target = stamp.get("command"), stamp.get("version"), _update_target(stamp)
    if not isinstance(command, str) or not command or not isinstance(current, str) or not current or target is None:
        return None
    now_ts = time.time() if now is None else float(now)
    cache_file = Path(state_dir) / UPDATE_CHECK_FILE
    latest: str | None = None
    try:
        cached = json.loads(cache_file.read_text(encoding="utf-8"))
        if isinstance(cached, dict):
            checked_at, cached_latest = cached.get("checked_at"), cached.get("latest")
            if isinstance(checked_at, (int, float)) and isinstance(cached_latest, str) and cached_latest and 0 <= (now_ts - checked_at) < UPDATE_CHECK_TTL:
                latest = cached_latest
    except (OSError, ValueError, TypeError):
        pass
    if latest is None:
        url, key = target
        try:
            result = fetch(url) if fetch is not None else _fetch_update(url, stamp, key)
        except Exception:
            return None
        if not isinstance(result, dict):
            return None
        candidate = result.get("version")
        if not isinstance(candidate, str) or not candidate:
            return None
        latest = candidate
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            partial = cache_file.with_suffix(".new")
            partial.write_text(json.dumps({"checked_at": now_ts, "latest": latest}), encoding="utf-8")
            system.retry(os.replace, partial, cache_file)
        except OSError:
            pass
    if latest != current:
        return f"Update available \u2014 run {command} update"
    return None


def uninstall(about: dict, home: Path) -> None:
    """Takes the command away, and its data when the person says so. Ends the program."""
    import subprocess

    command, there = about["command"], sys.stdin.isatty()
    remove = ["uv", "tool", "uninstall", f"agent-dock-harness-{command}"]
    line = subprocess.list2cmdline(remove)
    if os.name != "nt" and (uv := shutil.which("uv")) is None:
        raise SystemExit(f"uv is not found, so nothing was removed. {command} is removed with:\n{line}")
    data = False
    if home.is_dir() and there:
        data = input(f"Delete its chats, memory, settings and keys too? They are in {home}. Your projects stay. (yes or no) > ").strip().lower() in ("y", "yes")
    # The command first: when that fails, nothing is lost. Windows cannot remove a program that runs.
    if os.name != "nt" and subprocess.run([uv, *remove[1:]]).returncode:
        raise SystemExit(f"{command} could not be removed. Its data is still there")
    if data:
        try:
            system.retry(shutil.rmtree, home)
        except OSError as problem:
            raise SystemExit(f"Not all of its data could be deleted: {problem}. Close {command} everywhere, then delete {home}") from None
        print("Its data is deleted")
    elif home.is_dir():
        print(f"Its data stays in {home}")
    if os.name == "nt":
        print(f"Remove the command with:\n{line}")
    raise SystemExit(0)


async def once(about: dict, settings, folder: Path, message: str, model: str | None) -> int:
    """One answer on standard output, everything else beside it. In a terminal it asks, otherwise what asks is refused."""
    from dock.terminal import Session

    there, say = sys.stdin.isatty(), lambda text: print(text, file=sys.stderr, flush=True)

    async def yes(question: str) -> bool:
        return there and (await asyncio.to_thread(input, f"\n{question} (yes or no) > ")).strip().lower() in ("y", "yes")

    session = Session(settings.agents_dir, about["id"], folder, settings.state_dir,
                      lambda tool, arguments: yes(f"Use {tool.original} of {tool.server.name}: {json.dumps(arguments, ensure_ascii=False)}?"), lambda host, port: yes(f"Reach {host}:{port}?"),
                      runs=about.get("runs"))
    session.model = model
    try:
        if model and not session.agent().offers(model):
            say(f"{about['name']} does not offer the model {model}")
            return 1
        while True:
            shown, asked = "", None
            async for event in session.say(message):
                if event["type"] == "token":
                    shown += event["text"]
                    print(event["text"], end="", flush=True)
                elif event["type"] in ("step", "node") and event.get("tool") and event["state"] == "running":
                    say(f"[{event['tool']} {event.get('about') or ''}]".replace(" ]", "]"))
                elif event["type"] == "fenced":
                    say(event["text"])
                elif event["type"] == "error":
                    say(event["message"])
                    return 1
                elif event["type"] == "done":
                    print("" if shown.endswith(event["reply"]) and shown else ("\n" if shown else "") + event["reply"])
                    return 0
                elif event["type"] == "interrupt":
                    asked = (event.get("ask") or {}).get("text") or event["question"]
            if not there:
                print(f"\n{asked}" if shown else asked)
                return 0
            message = await asyncio.to_thread(input, f"\n{asked}\n> ")
    except AgentError as problem:
        say(str(problem))
        return 1
    finally:
        await session.close()


def _validate_skill_name(name: str) -> str | None:
    if not name or not harness.NAME.fullmatch(name) or len(name) > 64:
        return "Skill name must use lowercase letters, digits, and single hyphens (e.g. my-skill)"
    return None


def _copy_skill_source(src: Path, dest: Path) -> None:
    """Copies a local skill directory or single SKILL.md file to `dest`, rejecting escaping symlinks."""
    try:
        resolved_src = src.resolve()
        if src.is_symlink() and not resolved_src.is_relative_to(src.parent.resolve()):
            raise ValueError(f"Refusing symlink that escapes its parent directory: {src}")
    except (OSError, RuntimeError) as err:
        raise ValueError(f"Invalid skill source path: {err}") from None
    if src.is_file():
        if src.name != "SKILL.md":
            raise ValueError("Source file must be named SKILL.md (or pass a skill directory containing SKILL.md)")
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest / "SKILL.md")
        return
    if not src.is_dir():
        raise ValueError(f"Source does not exist: {src}")
    if not (src / "SKILL.md").is_file():
        raise ValueError(f"Skill directory must contain SKILL.md: {src}")
    for base, dirs, files in os.walk(src, followlinks=False):
        base_path = Path(base)
        for entry_name in (*dirs, *files):
            entry = base_path / entry_name
            try:
                if entry.is_symlink() and not entry.resolve().is_relative_to(resolved_src):
                    raise ValueError(f"Refusing symlink that escapes source directory: {entry}")
            except (OSError, RuntimeError) as err:
                raise ValueError(f"Invalid symlink in skill source: {entry} ({err})") from None
    shutil.copytree(src, dest, symlinks=False)


def skills_cli(argv: list[str], about: dict, agent_dir: Path, state_dir: Path, folder: Path | None = None) -> int:
    """Handles `<command> skills list|add|remove` subcommands."""
    import yaml

    from dock.terminal import list_runtime_skills

    parser = argparse.ArgumentParser(prog=f"{about['command']} skills", description="Manage runtime skills")
    sub = parser.add_subparsers(dest="action", required=True)

    sub.add_parser("list", help="list all active skills")

    add_p = sub.add_parser("add", help="add a skill from a local path or scaffold a new one")
    add_p.add_argument("source", nargs="?", default=None, help="path to a skill folder or SKILL.md file")
    add_p.add_argument("--name", default=None, help="override skill name")
    add_p.add_argument("--new", dest="new_name", default=None, help="scaffold a new blank skill with this name")
    add_p.add_argument("--about", default="", help="description for --new skill")
    add_p.add_argument("--project", action="store_true", help="install into <folder>/.agents/skills/ instead of user skills")

    rm_p = sub.add_parser("remove", help="remove a user or project skill")
    rm_p.add_argument("name", help="name of the skill to remove")
    rm_p.add_argument("--project", action="store_true", help="remove from <folder>/.agents/skills/ instead of user skills")

    args = parser.parse_args(argv)
    command = about.get("command")

    if args.action == "list":
        found = list_runtime_skills(agent_dir, state_dir, folder, command=command)
        if not found:
            print("No active skills.")
            return 0
        for one in found:
            desc = f" — {one['description']}" if one["description"] else ""
            print(f"[{one['source']}] {one['name']}{desc}")
        return 0

    if args.project and folder is None:
        print("No project folder available for --project", file=sys.stderr)
        return 1
    if args.project:
        folder_resolved = Path(folder).resolve()
        target_root = Path(folder) / ".agents" / "skills"
        try:
            if not target_root.resolve().is_relative_to(folder_resolved):
                print("Invalid project skills directory", file=sys.stderr)
                return 1
        except (OSError, RuntimeError):
            print("Invalid project skills directory", file=sys.stderr)
            return 1
    else:
        target_root = Path(state_dir) / "skills"

    if args.action == "add":
        if args.new_name is not None:
            if problem := _validate_skill_name(args.new_name):
                print(problem, file=sys.stderr)
                return 1
            dest = target_root / args.new_name
            if not dest.resolve().is_relative_to(target_root.resolve()):
                print("Invalid skill path", file=sys.stderr)
                return 1
            if dest.exists():
                print(f"Skill '{args.new_name}' already exists at {dest}", file=sys.stderr)
                return 1
            dest.mkdir(parents=True, exist_ok=True)
            about_text = " ".join((args.about or "").split()) or "When to use this skill"
            frontmatter = yaml.safe_dump({"name": args.new_name, "description": about_text}, sort_keys=False, allow_unicode=True).strip()
            title = args.new_name.replace("-", " ").capitalize()
            (dest / "SKILL.md").write_text(f"---\n{frontmatter}\n---\n\n# {title}\n", encoding="utf-8")
            print(f"Created skill '{args.new_name}' at {dest}")
            return 0

        if not args.source:
            print("Provide a skill path or --new <name>", file=sys.stderr)
            return 1
        src = Path(args.source).expanduser()
        if not src.exists():
            print(f"Source does not exist: {src}", file=sys.stderr)
            return 1
        try:
            resolved_src = src.resolve()
            if src.is_symlink() and not resolved_src.is_relative_to(src.parent.resolve()):
                print(f"Refusing symlink that escapes its parent directory: {src}", file=sys.stderr)
                return 1
        except (OSError, RuntimeError) as problem:
            print(f"Invalid skill source path: {problem}", file=sys.stderr)
            return 1
        skill_name = args.name
        if not skill_name:
            if src.is_dir():
                skill_name = src.name
            elif src.is_file():
                if src.name != "SKILL.md":
                    print("Source file must be named SKILL.md (or pass a skill directory containing SKILL.md)", file=sys.stderr)
                    return 1
                meta, _ = harness.head(src.read_text(encoding="utf-8", errors="replace"))
                skill_name = str(meta.get("name") or "").strip() or src.parent.name
        if problem := _validate_skill_name(skill_name or ""):
            print(problem, file=sys.stderr)
            return 1
        dest = target_root / skill_name
        if not dest.resolve().is_relative_to(target_root.resolve()):
            print("Invalid skill path", file=sys.stderr)
            return 1
        if dest.exists() or dest.is_symlink():
            print(f"Skill '{skill_name}' already exists at {dest}", file=sys.stderr)
            return 1
        try:
            _copy_skill_source(src, dest)
        except (ValueError, OSError) as problem:
            shutil.rmtree(dest, ignore_errors=True)
            print(str(problem), file=sys.stderr)
            return 1
        print(f"Added skill '{skill_name}' at {dest}")
        return 0

    if args.action == "remove":
        if problem := _validate_skill_name(args.name):
            print(problem, file=sys.stderr)
            return 1
        roots = [target_root]
        if not args.project and command:
            roots.append(Path.home() / ".config" / command / "skills")
        for root in roots:
            dest = root / args.name
            try:
                dest_ok = dest.resolve().is_relative_to(root.resolve())
            except (OSError, RuntimeError):
                dest_ok = False
            if dest.is_symlink():
                dest.unlink()
                print(f"Removed skill '{args.name}'")
                return 0
            if dest.is_dir():
                if not dest_ok:
                    print("Invalid skill path", file=sys.stderr)
                    return 1
                shutil.rmtree(dest)
                print(f"Removed skill '{args.name}'")
                return 0
        if (Path(agent_dir) / "skills" / args.name / "SKILL.md").is_file():
            print(f"Cannot remove bundled skill '{args.name}'. Only user or project skills can be removed.", file=sys.stderr)
            return 1
        print(f"Skill '{args.name}' not found in {target_root}", file=sys.stderr)
        return 1

    return 1


def main(package: Path) -> None:
    about = json.loads((package / "about.json").read_text(encoding="utf-8"))
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    if sys.argv[1:2] == ["skills"]:
        from dock.config import Settings

        folder, home = Path.cwd().resolve(), home_of(about["command"])
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        settle(package / "files", about, home)
        os.environ["DOCK_AGENTS_DIR"], os.environ["DOCK_STATE_DIR"] = str(home / "agents"), str(home / "state")
        os.environ["DOCK_COMMAND"] = about["command"]
        os.environ["DOCK_OWN_PYTHON"] = "1"
        settings = Settings.from_env()
        settings.prepare_state()
        raise SystemExit(skills_cli(sys.argv[2:], about, home / "agents" / about["id"], settings.state_dir, folder))
    parser = argparse.ArgumentParser(prog=about["command"], description=about["name"])
    parser.add_argument("message", nargs="?", default="", help="the first message. Or update, for the newest version. Or uninstall. Or skills. Or acp: an editor or another host starts it and talks to it")
    parser.add_argument("-p", "--print", action="store_true", help="answer the message and leave, for scripts. What asks first is refused when nobody is there")
    parser.add_argument("-c", "--continue", dest="goes_on", action="store_true", help="go on with the last chat of this folder")
    parser.add_argument("--model")
    parser.add_argument("--trust", action="store_true", help="trust the files in this folder, without asking")
    parser.add_argument("--version", action="version", version=f"{about['name']} {about['version']}")
    options = parser.parse_args()

    from dock.config import Settings
    from dock.terminal import Trusted, hindrance as unfit

    folder, home = Path.cwd().resolve(), home_of(about["command"])
    if options.message == "update" and not options.print:
        update(about, home)
    if options.message == "uninstall" and not options.print:
        uninstall(about, home)
    if options.message != "acp" and (why := unfit(folder)):  # a host names the folder of each session
        raise SystemExit(why)
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    settle(package / "files", about, home)
    os.environ["DOCK_AGENTS_DIR"], os.environ["DOCK_STATE_DIR"] = str(home / "agents"), str(home / "state")
    os.environ["DOCK_COMMAND"] = about["command"]
    os.environ["DOCK_OWN_PYTHON"] = "1"
    settings = Settings.from_env()
    settings.prepare_state()
    unlock(home)
    limits.book.open(settings.state_dir)
    prices.open(settings.state_dir)
    prices.given = {**{name: read_price(price) for name, price in about["prices"].items()}, **prices.given}  # DOCK_PRICES and /price count first
    trusted = Trusted(settings.state_dir / "trusted.json")
    if options.message == "acp":
        import logging

        from dock.speaks import serve

        logging.basicConfig(filename=home / "log.txt", level=logging.WARNING)
        return asyncio.run(serve(about, settings.agents_dir, settings.state_dir))
    if options.trust:
        trusted.add(folder)
    if options.print:
        if not options.message:
            parser.error("--print needs a message")
        if folder not in trusted:
            raise SystemExit(f"{folder} is not trusted yet. Start {about['command']} there once, or use --trust")
        raise SystemExit(asyncio.run(once(about, settings, folder, options.message, options.model)))
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error("Without a terminal, use --print")
    import logging

    logging.basicConfig(filename=home / "log.txt", level=logging.WARNING)
    from dock.screen import Program
    from dock.terminal import start_update_check

    start_update_check(about, settings.state_dir)
    Program(about["name"], settings.agents_dir, about["id"], folder, settings.state_dir, options.message, options.model, options.goes_on, look=about.get("look"), runs=about.get("runs")).run()
