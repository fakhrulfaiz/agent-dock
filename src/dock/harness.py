"""The parts of a harness: what is in its folder, what each adds to every message, and changing them. harness.py in the agent's folder uses them."""

from __future__ import annotations

import ast
import json
import os
import re
import tomllib
from pathlib import Path

import yaml

from dock import files, starters
from dock.files import FileProblem

FILE = "harness.yaml"
LEVELS = ("allow", "ask", "off")
USUAL = {"read": "allow", "change": "ask", "commands": "off"}
NAMES = {"read": "Read files", "change": "Change files", "commands": "Run commands"}
FIRST = """# allow, ask or "off"
may:
  read: allow
  change: ask
  commands: "off"
"""
MEMORY = "# What to remember\n"
GENERAL = "subagents/general-purpose"  # the one that Deep Agents brings
# What Deep Agents 0.7.58 itself sends with every message, measured in characters. Four are about one token.
BUILT_IN = {"read": 6330, "change": 2450, "commands": 1020, "skills": 1850, "memory": 5030, "subagents": 1560, GENERAL: 370}
HOOK_EVENTS = ("after_edit", "after_turn", "before_tool")
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
NEW = {
    "skills": ("skills/{name}/SKILL.md", "---\nname: {name}\ndescription: {about}\n---\n\n# {title}\n"),
    "subagents": ("subagents/{name}.md", "---\ndescription: {about}\n---\n\nYou help with one task. Answer with the result only.\n"),
}


def tokens(characters: int) -> int:
    return round(characters / 4)


def settings(root: Path) -> dict:
    """harness.yaml, checked. Raises ValueError with one sentence."""
    try:
        found = yaml.safe_load((root / FILE).read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        raise ValueError(f"{FILE} is not there") from None
    except (yaml.YAMLError, UnicodeDecodeError) as problem:
        raise ValueError(f"{FILE} cannot be read: {str(problem).splitlines()[0]}") from None
    if not isinstance(found, dict):
        raise ValueError(f"{FILE} must be a list of settings")
    levels = {}
    for kind in ("may", "tools"):
        given = found.get(kind) or {}
        if not isinstance(given, dict):
            raise ValueError(f"{kind} in {FILE} must have a line for each")
        levels[kind] = {str(name): "off" if level is False else level for name, level in given.items()}
        if wrong := next((name for name, level in levels[kind].items() if level not in LEVELS), None):
            raise ValueError(f"{wrong} in {FILE} must be allow, ask or off")
    without = found.get("without") or []
    if not isinstance(without, list) or not all(isinstance(one, str) for one in without):
        raise ValueError(f"without in {FILE} must be a list of parts, such as skills/invoice")
    raw_cmds = found.get("commands") or {}
    if not isinstance(raw_cmds, dict):
        raise ValueError(f"commands in {FILE} must map command names to shell commands")
    commands: dict[str, dict[str, str]] = {}
    for cname, spec in raw_cmds.items():
        key = str(cname).strip()
        if not NAME.fullmatch(key) or len(key) > 40:
            raise ValueError(f"command '{key}' in {FILE} must be small letters, digits and hyphens")
        if isinstance(spec, str) and spec.strip():
            commands[key] = {"run": spec.strip(), "about": spec.strip()[:70]}
        elif isinstance(spec, dict) and isinstance(spec.get("run"), str) and spec["run"].strip():
            commands[key] = {"run": spec["run"].strip(), "about": str(spec.get("about") or spec["run"]).strip()[:70]}
        else:
            raise ValueError(f"command '{key}' in {FILE} needs a shell command string or {{run: ..., about: ...}}")
    raw_hooks = found.get("hooks") or {}
    if not isinstance(raw_hooks, dict):
        raise ValueError(f"hooks in {FILE} must map event names to commands")
    hooks: dict[str, list[str]] = {}
    for event, spec in raw_hooks.items():
        if event not in HOOK_EVENTS:
            raise ValueError(f"hook '{event}' in {FILE} must be one of {', '.join(HOOK_EVENTS)}")
        items = [spec] if isinstance(spec, str) else spec
        if not isinstance(items, list) or not all(isinstance(one, str) and one.strip() for one in items):
            raise ValueError(f"hook '{event}' in {FILE} must be a command or list of commands")
        hooks[event] = [one.strip() for one in items]
    return {"may": USUAL | levels["may"], "tools": levels["tools"], "without": without, "commands": commands, "hooks": hooks}


def head(text: str) -> tuple[dict, str]:
    """What stands between the lines of --- at the top of a file, and the rest."""
    parts = text.split("---", 2)
    if text.startswith("---") and len(parts) == 3:
        try:
            if isinstance(found := yaml.safe_load(parts[1]), dict):
                return found, parts[2]
        except yaml.YAMLError:
            pass
    return {}, text


def own_tools(text: str) -> list[dict]:
    """The tools in tools.py, read and not run."""
    try:
        nodes = ast.parse(text).body
    except SyntaxError:
        return []
    marked = lambda one: "tool" in (getattr(one, "id", None), getattr(getattr(one, "func", None), "id", None))
    found = [node for node in nodes if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(map(marked, node.decorator_list))]
    return [{"name": node.name, "about": ast.get_docstring(node) or "", "line": node.lineno, "size": 120 + len(ast.get_docstring(node) or "") + len(ast.unparse(node.args))} for node in found]


def parts(agent, mcp_tools: dict | None = None) -> dict:
    """For the page. A problem with the settings is told, and the parts are there all the same."""
    root = agent.directory
    there = [one["path"] for one in files.listing(root) if one["path"].split("/")[0] in ("skills", "subagents", "memory") or "/" not in one["path"]]
    texts = lambda path: files.read(root, path)["text"] if path in there else ""
    problem = None
    try:
        now = settings(agent.code)
    except ValueError as wrong:
        now, problem = {"may": USUAL, "tools": {}, "without": [], "commands": {}}, str(wrong)
    boxed, off, found = bool(agent.runs_in), set(now["without"]), []

    def add(key: str, group: str, name: str, about: str, path: str | None, size: int, level: str | None = None, **more) -> None:
        on = level != "off" if level else key not in off
        found.append({"key": key, "group": group, "name": name, "about": about, "path": path, "tokens": tokens(size), "on": on, "level": level, **more})

    add("instructions", "instructions", "Instructions", "", "instructions.md", len(texts("instructions.md")))
    add("memory", "memory", "Memory", "", "memory/MEMORY.md", BUILT_IN["memory"] + len(texts("memory/MEMORY.md")))
    for key, name in NAMES.items():
        level = now["may"][key]
        add(key, "may", name, "", None, BUILT_IN[key], "ask" if key == "commands" and level == "allow" and not boxed else level)
    for path in there:
        folder, *rest = path.split("/")
        if folder == "skills" and len(rest) == 2 and rest[1] == "SKILL.md":
            about = str(head(texts(path))[0].get("description") or "")
            scripts = sorted(one for one in there if one.startswith(f"skills/{rest[0]}/scripts/"))
            add(
                f"skills/{rest[0]}",
                "skills",
                rest[0],
                about,
                path,
                len(rest[0]) + len(about) + 60,
                files=sum(one.startswith(f"skills/{rest[0]}/") for one in there),
                **({"scripts": scripts} if scripts else {}),
            )
        elif folder == "subagents" and len(rest) == 1 and rest[0].endswith(".md"):
            about = str(head(texts(path))[0].get("description") or "")
            add(f"subagents/{rest[0][:-3]}", "subagents", rest[0][:-3], about, path, len(rest[0]) + len(about))
    add(GENERAL, "subagents", "general-purpose", "A copy of the agent itself, for a side task", None, BUILT_IN[GENERAL])
    for one in own_tools(texts("tools.py")):
        add(f"tools/{one['name']}", "tools", one["name"], one["about"].split("\n\n")[0], "tools.py", one["size"], now["tools"].get(one["name"], "allow"), line=one["line"])
    for name, tool in (mcp_tools or {}).items():
        about = str(getattr(tool, "description", "") or "").split("\n\n")[0]
        schema = json.dumps(getattr(tool, "schema", None) or {}, ensure_ascii=False)
        server = getattr(getattr(tool, "server", None), "name", None) or "mcp"
        add(f"mcp/{name}", "tools", name, about, None, len(name) + len(about) + len(schema) + 80, None, server=server)
    on = [one for one in found if one["on"]]
    # What comes with the first of a group.
    shared = sum(BUILT_IN[group] for group in ("skills", "subagents") if any(one["group"] == group for one in on))
    ready = [{"id": key, "name": name} for key, name in starters.TOOL_NAMES.items() if f"tools/{key}" not in {one["key"] for one in found}]
    return {
        "parts": found,
        "tokens": sum(one["tokens"] for one in on) + tokens(shared),
        "shared": {group: tokens(BUILT_IN[group]) for group in ("skills", "subagents")},
        "boxed": boxed,
        "folder": agent.folder or "work",
        "ready": ready,
        "cli": {
            "has": (root / "cli" / "main.py").is_file(),
            "has_commands": (root / "cli" / "commands.py").is_file(),
            "commands": now.get("commands", {}),
        },
        "problem": problem,
    }


def changed(agent, changes) -> tuple[str, str]:
    """The text of harness.yaml with some parts switched or on another level, and the version it was made from. All of them or none."""
    if not isinstance(changes, list) or not changes or not all(isinstance(one, dict) for one in changes):
        raise FileProblem("Send changes, a list with part and on or level")
    there = {one["key"]: one for one in parts(agent)["parts"]}
    try:
        now, file = settings(agent.code), files.read(agent.directory, FILE)
    except ValueError as problem:
        raise FileProblem(str(problem)) from None
    text = file["text"]
    for change in changes:
        key, level = change.get("part"), change.get("level")
        one = there.get(key) if isinstance(key, str) else None
        if one is None or key == "instructions":
            raise FileProblem("There is no such part", 404)
        if one["level"] is None:
            if not isinstance(change.get("on"), bool):
                raise FileProblem("Send on, true or false")
            now["without"] = [*(k for k in now["without"] if k != key), *([] if change["on"] else [key])]
            text = starters.with_setting(text, "without", now["without"])
            continue
        if level not in LEVELS:
            raise FileProblem("Send level: allow, ask or off")
        if key == "commands" and level == "allow" and not agent.runs_in:
            raise FileProblem("Commands can reach all that you can. Give the agent a fence or a sandbox first, under Settings")
        kind, name = ("tools", one["name"]) if one["group"] == "tools" else ("may", key)
        now[kind] = now[kind] | {name: level}
        text = starters.with_setting(text, kind, now[kind])
    return text, file["version"]


def new(agent, group: str, name, about) -> tuple[str, str]:
    """The path and the text of a new skill or subagent."""
    if group not in NEW:
        raise FileProblem("There is no such part", 404)
    if not isinstance(name, str) or not NAME.fullmatch(name) or len(name) > 64:
        raise FileProblem("The name takes small letters, digits and hyphens")
    if any(one["key"] == f"{group}/{name}" for one in parts(agent)["parts"]):
        raise FileProblem(f"There is already a {group[:-1]} {name}", 409)
    about = starters.text_field({"about": about}, "about", "When to use it", one_line=True)
    path, text = NEW[group]
    return path.format(name=name), text.format(name=name, title=name.replace("-", " ").capitalize(), about=starters.setting("d", about)[3:].strip())


WORK_SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", "dist", "build", ".next"}
WORK_SECRET = re.compile(r"\.env(?!\.(example|sample|template)$)(\..+)?$|.*\.(pem|key|p12|pfx|jks|keystore|kdbx)$|id_(rsa|dsa|ecdsa|ed25519)$|credentials(\..*)?$", re.IGNORECASE)
WORK_PREVIEW_MAX = 200_000


def work_dir(agent) -> Path:
    return Path(agent.folder).expanduser().resolve() if agent.folder else (agent.code / "work").resolve()


def _is_secret_work_path(rel: Path) -> bool:
    return any(WORK_SECRET.match(part) for part in rel.parts)


def work_files(agent, limit: int = 200) -> list[dict]:
    """Files inside the harness's work folder, skipping build/vcs folders and secrets."""
    root = work_dir(agent)
    if not root.is_dir():
        return []
    found: list[dict] = []
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in WORK_SKIP and not d.startswith("."))
        rel_dir = Path(base).relative_to(root)
        for name in sorted(names):
            rel = rel_dir / name if rel_dir != Path(".") else Path(name)
            if _is_secret_work_path(rel):
                continue
            path = Path(base) / name
            if path.is_symlink() or not path.is_file():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            found.append({"path": rel.as_posix(), "size": stat.st_size, "at": stat.st_mtime})
            if len(found) >= limit:
                return found
    return found


def read_work_file(agent, rel_path: str) -> dict:
    """Read-only preview of a file inside the harness's work folder."""
    root = work_dir(agent)
    if not rel_path or rel_path.startswith("/") or "\\" in rel_path:
        raise FileProblem("Invalid work file path", 400)
    target = (root / rel_path).resolve()
    if not target.is_relative_to(root) or not target.is_file() or target.is_symlink():
        raise FileProblem("File not found", 404)
    rel = target.relative_to(root)
    if _is_secret_work_path(rel):
        raise FileProblem("Cannot read secret file", 403)
    size = target.stat().st_size
    raw = target.read_bytes()[: WORK_PREVIEW_MAX + 1]
    truncated = len(raw) > WORK_PREVIEW_MAX
    if truncated:
        raw = raw[:WORK_PREVIEW_MAX]
    if b"\x00" in raw:
        return {"path": rel.as_posix(), "text": None, "binary": True, "size": size, "truncated": truncated}
    return {"path": rel.as_posix(), "text": raw.decode("utf-8", "replace"), "binary": False, "size": size, "truncated": truncated}


def without(agent, key: str) -> list[dict]:
    """The changes that take a skill or a subagent away, for `files.apply`."""
    one = next((one for one in parts(agent)["parts"] if one["key"] == key and one["path"] and one["group"] in NEW), None)
    if one is None:
        raise FileProblem("There is no such part", 404)
    gone = [f["path"] for f in files.listing(agent.directory) if f["path"].startswith(f"{key}/")] if one["group"] == "skills" else [one["path"]]
    changes = [{"path": path, "after": None, "version": files.read(agent.directory, path)["version"]} for path in gone]
    try:
        off = settings(agent.code)["without"]
    except ValueError:
        return changes
    if key in off:
        now = files.read(agent.directory, FILE)
        changes.append({"path": FILE, "after": starters.with_setting(now["text"], "without", [k for k in off if k != key]), "version": now["version"]})
    return changes


def extra_skill_dirs(state_dir: Path | None, folder: Path | None = None, command: str | None = None) -> list[Path]:
    """Existing user and project skill directories in priority order (later layers override earlier ones)."""
    dirs: list[Path] = []
    cmd = command or os.environ.get("DOCK_COMMAND")
    if cmd:
        cfg_skills = Path.home() / ".config" / cmd / "skills"
        if cfg_skills.is_dir():
            dirs.append(cfg_skills)
    if state_dir is not None:
        user_skills = Path(state_dir) / "skills"
        if user_skills.is_dir():
            dirs.append(user_skills)
    if folder is not None:
        proj_skills = Path(folder) / ".agents" / "skills"
        if proj_skills.is_dir():
            dirs.append(proj_skills)
    return dirs


def skill_scripts(agent_dir: Path, extra_dirs: list[Path] | None = None) -> dict[str, list[str]]:
    """Discover runnable script files under skills/<name>/scripts/ and extra skill dirs.

    Skips `__pycache__`, hidden entries, and symlinks that resolve outside the skill directory.
    Later layers override earlier ones by skill name.
    """
    found: dict[str, list[str]] = {}
    roots = [Path(agent_dir) / "skills", *(Path(d) for d in (extra_dirs or ()))]
    for root in roots:
        if not root.is_dir():
            continue
        try:
            root_resolved = root.resolve()
        except OSError:
            continue
        for skill_dir in sorted(root.iterdir()):
            if skill_dir.name.startswith(".") or not skill_dir.is_dir():
                continue
            try:
                skill_resolved = skill_dir.resolve()
            except OSError:
                continue
            if not skill_resolved.is_relative_to(root_resolved):
                continue
            has_skill = False
            skill_md = skill_dir / "SKILL.md"
            if skill_md.is_file():
                try:
                    has_skill = skill_md.resolve().is_relative_to(skill_resolved)
                except OSError:
                    has_skill = False
            scripts_dir = skill_dir / "scripts"
            if not scripts_dir.is_dir():
                if has_skill:
                    found.pop(skill_dir.name, None)
                continue
            try:
                scripts_resolved = scripts_dir.resolve()
            except OSError:
                if has_skill:
                    found.pop(skill_dir.name, None)
                continue
            if not scripts_resolved.is_relative_to(skill_resolved):
                if has_skill:
                    found.pop(skill_dir.name, None)
                continue
            scripts: list[str] = []
            for base, dirs, names in os.walk(scripts_dir):
                dirs[:] = sorted(d for d in dirs if d != "__pycache__" and not d.startswith("."))
                for name in sorted(names):
                    if name.startswith("."):
                        continue
                    candidate = Path(base) / name
                    try:
                        resolved = candidate.resolve()
                    except OSError:
                        continue
                    if resolved.is_relative_to(skill_resolved) and resolved.is_file():
                        scripts.append(str(resolved))
            if scripts:
                found[skill_dir.name] = scripts
            elif has_skill:
                found.pop(skill_dir.name, None)
    return found


def list_runtime_skills(agent_dir: Path, state_dir: Path | None, folder: Path | None = None, command: str | None = None) -> list[dict]:
    """Active skills across bundled, user, and project layers. Later layers override earlier ones by name."""
    by_name: dict[str, dict] = {}
    try:
        without = set(settings(agent_dir).get("without", []))
    except ValueError:
        without = set()

    def scan(root: Path, source: str, respect_without: bool = False) -> None:
        if not root.is_dir():
            return
        try:
            root_resolved = root.resolve()
        except OSError:
            return
        for skill_md in sorted(root.glob("*/SKILL.md")):
            name = skill_md.parent.name
            if name.startswith("."):
                continue
            if respect_without and f"skills/{name}" in without:
                continue
            try:
                skill_resolved = skill_md.parent.resolve()
                md_resolved = skill_md.resolve()
                if not skill_resolved.is_relative_to(root_resolved) or not md_resolved.is_relative_to(skill_resolved):
                    continue
                meta, _ = head(skill_md.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            by_name[name] = {
                "name": name,
                "description": str(meta.get("description") or ""),
                "source": source,
                "path": str(skill_md.parent),
            }

    scan(Path(agent_dir) / "skills", "bundled", respect_without=True)
    cmd = command or os.environ.get("DOCK_COMMAND")
    if cmd:
        scan(Path.home() / ".config" / cmd / "skills", "user")
    if state_dir is not None:
        scan(Path(state_dir) / "skills", "user")
    if folder is not None:
        scan(Path(folder) / ".agents" / "skills", "project")
    return sorted(by_name.values(), key=lambda one: one["name"])


def _validate_command_name(name) -> str:
    cmd = name.strip() if isinstance(name, str) else ""
    if not cmd or not NAME.fullmatch(cmd) or len(cmd) > 40:
        raise FileProblem("The command name must use small letters, digits and hyphens (up to 40 characters)")
    return cmd


def _raw_commands(commands: dict[str, dict[str, str]]) -> dict[str, str | dict[str, str]]:
    out: dict[str, str | dict[str, str]] = {}
    for key, spec in commands.items():
        if spec["about"] == spec["run"][:70]:
            out[key] = spec["run"]
        else:
            out[key] = {"run": spec["run"], "about": spec["about"]}
    return out


def set_command(agent, name, run, about=None) -> tuple[str, str]:
    """Add or update a slash command in harness.yaml."""
    cmd = _validate_command_name(name)
    shell = run.strip() if isinstance(run, str) else ""
    if not shell:
        raise FileProblem("Send a shell command to run")
    try:
        now, file = settings(agent.code), files.read(agent.directory, FILE)
    except ValueError as problem:
        raise FileProblem(str(problem)) from None
    desc = " ".join(str(about or "").split())[:70]
    updated = dict(now["commands"])
    updated[cmd] = {"run": shell, "about": desc or shell[:70]}
    return starters.with_setting(file["text"], "commands", _raw_commands(updated)), file["version"]


def remove_command(agent, name) -> tuple[str, str]:
    """Remove a slash command from harness.yaml."""
    cmd = _validate_command_name(name)
    try:
        now, file = settings(agent.code), files.read(agent.directory, FILE)
    except ValueError as problem:
        raise FileProblem(str(problem)) from None
    if cmd not in now["commands"]:
        raise FileProblem(f"There is no command {cmd}", 404)
    remaining = {k: v for k, v in now["commands"].items() if k != cmd}
    return starters.with_setting(file["text"], "commands", _raw_commands(remaining)), file["version"]


def add_cli_scaffold(root: Path, command: str) -> list[str]:
    """Create a standalone multi-file cli/ package and [project.scripts] entry without overwriting user files."""
    cmd = _validate_command_name(command)
    root = Path(root)

    templates = {
        "cli/__init__.py": f'"""Standalone CLI package for {cmd}."""\n',
        "cli/main.py": f'''"""Standalone CLI entrypoint for `{cmd}`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    """Run `{cmd}` interactively, `-p` (one-shot), `acp`, or `skills`."""
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(__file__).resolve().parent.parent
    try:
        from dock import product
    except ImportError:
        parser = argparse.ArgumentParser(prog="{cmd}", description="Standalone CLI for {cmd}")
        parser.add_argument("message", nargs="?", default="", help="Prompt, or subcommand: skills | acp")
        parser.add_argument("-p", "--print", action="store_true", help="Answer one prompt and exit")
        opts, _ = parser.parse_known_args(args)
        print(
            "Install agent-dock (or build the CLI wheel from Agent dock -> Harness -> Get as CLI) "
            f"to run '{{opts.message or "{cmd}"}}' with {{root}}.",
            file=sys.stderr,
        )
        return 1
    package = Path(__file__).resolve().parent
    if (package / "about.json").is_file() and (package / "files").is_dir():
        product.main(package)
        return 0
    print(
        "agent-dock is installed, but this repo needs a packaged wheel (Get as CLI) "
        f"or `dock` to run {{root}}.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
''',
        "cli/commands.py": f'''"""Custom `/` slash commands for `{cmd}`."""

from __future__ import annotations

from pathlib import Path


def status(args: str, folder: Path) -> str:
    """Show working folder status."""
    note = f" ({{args}})" if args else ""
    return f"Working folder: {{folder}}{{note}}"
''',
        "cli/skills.py": f'''"""Runtime skill directory resolution for `{cmd}`."""

from __future__ import annotations

from pathlib import Path

COMMAND = "{cmd}"


def skill_dirs(folder: Path | None = None, command: str = COMMAND) -> list[Path]:
    """Return existing user (`~/.config/<command>/skills`) and project (`.agents/skills`) skill directories."""
    try:
        from dock import harness

        return harness.extra_skill_dirs(None, folder, command)
    except ImportError:
        dirs: list[Path] = []
        user_dir = Path.home() / ".config" / command / "skills"
        if user_dir.is_dir():
            dirs.append(user_dir)
        if folder is not None:
            proj_dir = Path(folder) / ".agents" / "skills"
            if proj_dir.is_dir():
                dirs.append(proj_dir)
        return dirs
''',
    }

    cli_dir = root / "cli"
    if cli_dir.is_symlink() or (cli_dir.exists() and not cli_dir.is_dir()):
        raise FileProblem("Refusing to write into cli: path is a symlink or non-directory")
    for rel in templates:
        target = root / rel
        if target.is_symlink():
            raise FileProblem(f"Refusing to follow symlink at {rel}")

    pyproject = root / "pyproject.toml"
    if pyproject.is_symlink():
        raise FileProblem("Refusing to follow symlink at pyproject.toml")

    script_line = f'{cmd} = "cli.main:main"\n'
    updated_toml: str | None = None
    if not pyproject.exists():
        updated_toml = (
            f'[project]\nname = "{cmd}"\nversion = "0.1.0"\nrequires-python = ">=3.12,<3.15"\ndependencies = []\n\n[project.scripts]\n{script_line}'
        )
    else:
        raw = pyproject.read_text(encoding="utf-8")
        try:
            parsed = tomllib.loads(raw)
        except tomllib.TOMLDecodeError as err:
            raise FileProblem(f"pyproject.toml cannot be read: {err}") from None
        scripts = parsed.get("project", {}).get("scripts")
        already = isinstance(scripts, dict) and cmd in scripts
        if not already:
            match = re.search(r"(?m)^\[project\.scripts\]\s*(?:#.*)?$", raw)
            if match:
                pos = match.end()
                if pos < len(raw) and raw[pos : pos + 1] == "\n":
                    pos += 1
                else:
                    script_line = "\n" + script_line
                candidate_toml = raw[:pos] + script_line + raw[pos:]
            else:
                sep = "" if not raw or raw.endswith("\n\n") else ("\n" if raw.endswith("\n") else "\n\n")
                candidate_toml = f"{raw}{sep}[project.scripts]\n{script_line}"
            try:
                tomllib.loads(candidate_toml)
            except tomllib.TOMLDecodeError as err:
                raise FileProblem(f"Could not safely update pyproject.toml: {err}") from None
            updated_toml = candidate_toml

    cli_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for rel, content in templates.items():
        target = root / rel
        if not target.exists():
            target.write_text(content, encoding="utf-8")
            written.append(rel)

    if updated_toml is not None:
        pyproject.write_text(updated_toml, encoding="utf-8")
        written.append("pyproject.toml")

    return written
