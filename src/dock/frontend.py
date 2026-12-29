"""The pages of a web app whose agent is in another folder of the same repository, such as `frontend` beside `backend`.

They are copied into the folder of the agent, built by their own tools, and run as a second program. `front.py` shows both as one site.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from dock import files
from dock.config import allowed_variable
from dock.files import FileProblem, leads_out

API = "/-api"  # what is asked for here goes to the server of the agent, whatever the pages are called
STAMP = ".dock-built"
LARGEST, MOST_FILES = 100 * 1024 * 1024, 3000
# What builds it, and what shows it then.
TOOLS = {
    "next": ("npm run build", "npx --no-install next start -H 127.0.0.1 -p {port}"),
    "vite": ("npm run build", "npx --no-install vite preview --host 127.0.0.1 --port {port} --strictPort"),
    "react-scripts": ("", "npm start"),
}
# As its own people start it while they work on it: slower, but it does not stop at what a build refuses, such as a wrong type.
WORKING = {
    "next": "npx --no-install next dev -H 127.0.0.1 -p {port}",
    "vite": "npx --no-install vite --host 127.0.0.1 --port {port} --strictPort",
}
STARTS_SO = re.compile(r"^\s*(?:CMD|ENTRYPOINT)\b.*\bdev\b", re.MULTILINE)
READS = re.compile(r"""\b(?:process\.env|import\.meta\.env)\.([A-Z][A-Z0-9_]{1,80})(?:\s*(\|\||\?\?)\s*(?:['"`]([^'"`]*)['"`])?)?""")
LISTED = re.compile(r"^\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=\s*['\"]?([^'\"\s#]*)", re.MULTILINE)
KNOWN = {"NODE_ENV", "PORT", "CI", "MODE", "DEV", "PROD", "SSR", "BASE_URL", "NEXT_RUNTIME", "VERCEL", "VERCEL_URL", "ANALYZE"}
CODE = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte", ".astro")
FOLDER = re.compile(r"[\w-][\w.-]*(/[\w-][\w.-]*)*")


@dataclass(frozen=True)
class Pages:
    folder: str
    command: tuple[str, ...]
    build: tuple[str, ...] = ()
    api: tuple[str, ...] = ()  # addresses that belong to the server of the agent, beside those under API
    env: tuple[str, ...] = ()  # variables that they need
    values: tuple[tuple[str, str], ...] = ()  # addresses on the site itself

    def for_api(self, path: str) -> str | None:
        """The address at the server of the agent, when this one belongs to it."""
        if path == API or path.startswith(f"{API}/"):
            return path[len(API):] or "/"
        return path if any(path == one or path.startswith(f"{one}/") for one in self.api) else None


def read(value) -> Pages | None:
    """`pages` under `serve` in agent.yaml."""
    from dock.config import words

    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"folder", "command", "build", "api", "env", "values"}:
        raise ValueError("pages under serve in agent.yaml takes folder, command, build, api, env and values")
    folder, command = value.get("folder"), value.get("command")
    if not isinstance(folder, str) or not FOLDER.fullmatch(folder):
        raise ValueError("folder of pages in agent.yaml is a folder of the agent, such as: frontend")
    if not isinstance(command, str) or not words(command):
        raise ValueError("pages in agent.yaml need a command, such as: npx next start -p {port}")
    lists = {key: value.get(key) or [] for key in ("build", "api", "env")}
    if not all(isinstance(one, list) and all(isinstance(x, str) and x.strip() for x in one) for one in lists.values()):
        raise ValueError("build, api and env of pages in agent.yaml are lists of text")
    if not all(re.fullmatch(r"(/[\w.~-]+)+", one) for one in lists["api"]):
        raise ValueError("api of pages in agent.yaml lists addresses such as: /api")
    given = value.get("values") or {}
    if not isinstance(given, dict) or not all(isinstance(v, str) and re.fullmatch(r"/(?!/)[\w./~-]*", v) for v in given.values()):
        raise ValueError(f"values of pages in agent.yaml are addresses on the same site, such as: {API}")
    for name in (*lists["env"], *given):
        if not isinstance(name, str) or not allowed_variable(name):
            raise ValueError(f"'{name}' cannot be a variable of pages")
    return Pages(folder, tuple(words(command)), tuple(lists["build"]), tuple(lists["api"]), tuple(lists["env"]), tuple(given.items()))


def tool_of(folder: Path) -> str | None:
    """What makes pages out of this folder."""
    try:
        about = json.loads((folder / "package.json").read_text(encoding="utf-8")[:400_000])
        uses = {*(about.get("dependencies") or {}), *(about.get("devDependencies") or {})}
    except (OSError, ValueError, AttributeError, TypeError):
        return None
    return next((one for one in TOOLS if one in uses), None)


def describe(source: Path, name: str, api: list[str], examples: list[Path] = ()) -> dict:
    """How to build and start the pages of `source`, for agent.yaml. `api`: the addresses of the agent's server."""
    tool = tool_of(source)
    if tool is None:
        raise FileProblem("agent-dock knows how to start pages made with Next.js, Vite and Create React App only. A coding agent can add others: ask it")
    build, command = TOOLS[tool]
    docker = source / "Dockerfile"
    if tool in WORKING and docker.is_file() and not docker.is_symlink() and STARTS_SO.search(docker.read_text(encoding="utf-8", errors="replace")[:50_000]):
        build, command = "", WORKING[tool]
    needed, instead = {}, {}
    for path in _walk(source):
        if path.suffix in CODE and path.stat().st_size < 400_000:
            for variable, other, default in READS.findall(path.read_text(encoding="utf-8", errors="replace")):
                if variable not in KNOWN and allowed_variable(variable):
                    needed[variable] = needed.get(variable, False) or not other
                    if default:
                        instead.setdefault(variable, default)
    for example in examples:
        if example.is_file() and not example.is_symlink():
            for variable, given in LISTED.findall(example.read_text(encoding="utf-8", errors="replace")[:100_000]):
                if given and variable in needed:
                    instead[variable] = given
    values = {variable: here for variable in needed if (here := on_this_site(instead.get(variable, "")))}
    theirs = own_addresses(source)
    first = dict.fromkeys(f"/{parts[0]}" for one in api if (parts := [part for part in one.split("/") if part]) and re.fullmatch(r"[\w.~-]+", parts[0]))
    said = {"folder": name, "build": ["npm ci" if (source / "package-lock.json").is_file() else "npm install", *([build] if build else [])], "command": command,
            "api": [one for one in first if one[1:] not in theirs], "env": [one for one, must in needed.items() if must and one not in values], "values": values}
    return {key: value for key, value in said.items() if value}


def on_this_site(address: str) -> str | None:
    """Where an address of the developer's own computer is here."""
    try:
        parts = urlsplit(address)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or parts.hostname not in ("localhost", "127.0.0.1", "0.0.0.0") or not re.fullmatch(r"[\w./~-]*", parts.path):
        return None
    return API + parts.path.rstrip("/")


def own_addresses(source: Path) -> set[str]:
    """The first part of the addresses of the pages themselves, for Next.js: those must not go to the other server."""
    found = set()
    for top in ("app", "src/app", "pages", "src/pages"):
        for path in _walk(source / top):
            parts = [part for part in path.relative_to(source / top).parts if not part.startswith(("(", "@"))]
            if parts and (len(parts) > 1 or not top.endswith("app")):
                found.add(parts[0].rpartition(".")[0] or parts[0])
    return found


def _walk(root: Path):
    for here, folders, names in os.walk(root):
        folders[:] = sorted(f for f in folders if files.allowed(f) and not leads_out(os.path.join(here, f)))
        for name in sorted(names):
            path = Path(here) / name
            if files.allowed(name) and not path.is_symlink() and path.is_file():
                yield path


def copy(source: Path, target: Path) -> None:
    """The pages into the folder of the agent, without what their tools make."""
    if target.exists():
        raise FileProblem(f"The agent has a folder {target.name} already", 409)
    size, found = 0, []
    for path in _walk(source):
        size += path.stat().st_size
        found.append(path)
        if size > LARGEST or len(found) > MOST_FILES:
            raise FileProblem(f"The pages in {source.name} are more than {MOST_FILES} files or {LARGEST // 1024 // 1024} MB")
    partial = target.with_name(f".{target.name}.new")
    shutil.rmtree(partial, ignore_errors=True)
    try:
        for path in found:
            place = partial / path.relative_to(source)
            place.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, place)
        partial.replace(target)
    finally:
        shutil.rmtree(partial, ignore_errors=True)


def stamp_of(folder: Path, pages: Pages, given: dict[str, str]) -> str:
    """Changes when they have to be built again: the values become part of what is built."""
    seen = hashlib.sha256(repr((pages.build, sorted(given.items()))).encode())
    for path in _walk(folder):
        about = path.stat()
        seen.update(f"{path.relative_to(folder)} {about.st_size} {about.st_mtime_ns}\n".encode())
    return seen.hexdigest()
