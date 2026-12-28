"""Which requests of a coding agent agent-dock answers with yes by itself, in Ask with "Decides itself". See docs/design/helping.md.

Only what is plainly harmless: reading, searching, web pages, and simple commands that stay in the copy and the scratch folder. Whatever is
not clearly that goes to the person. A script or a test run is never clearly that, as it can do anything.
Only the standard library.
"""

from __future__ import annotations

import ipaddress
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

# Names that hold keys or sign-ins.
SECRET_FOLDERS = {".ssh", ".aws", ".azure", ".gnupg", ".config", ".docker", ".kube", ".claude", ".codex", ".gemini", ".pi"}
SECRET_NAMES = re.compile(r"(\.env(\..*)?|.*\.env|.*\.(pem|key|p12|pfx)|id_(rsa|dsa|ecdsa|ed25519).*|\.?credentials.*|\.netrc|\.npmrc|\.pypirc|\.git-credentials|auth\.json|\.keys.*)", re.IGNORECASE)
EXAMPLES = (".example", ".sample", ".template", ".dist")
LIBRARIES = ("/usr", "/opt")

# Commands that only read what their arguments name.
READING = {"cat", "ls", "head", "tail", "grep", "egrep", "fgrep", "rg", "wc", "stat", "file", "diff", "cmp", "pwd", "du", "tree", "basename", "dirname",
           "realpath", "readlink", "nl", "uniq", "sort", "cut", "find", "md5sum", "sha256sum"}
WORDS_ONLY = {"echo", "printf", "true", "false", "which", "date", "tr"}  # their arguments are not files
WRITING = {"mkdir", "touch", "cp", "mv", "rm", "rmdir"}  # only with every argument in the copy or the scratch folder
# Options that would make one of the above write or start something.
REFUSED = {
    "find": ("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fls"),
    "sort": ("-o", "--output", "--compress"),
    "tree": ("-o",),
    "rg": ("--pre", "--hostname"),
    "file": ("-C", "--compile"),
    "date": ("-s", "--set"),
}
OPERATORS = "|&;<>"


def secret(path: Path, places: list[Path]) -> bool:
    for place in places:
        if path.is_relative_to(place):
            path = path.relative_to(place)
            break
    name = path.name
    return bool(SECRET_FOLDERS.intersection(path.parts)) or bool(SECRET_NAMES.fullmatch(name) and not name.lower().endswith(EXAMPLES))


def resolved(text: str, cwd: Path) -> Path | None:
    try:
        return (cwd / text).resolve()
    except (OSError, ValueError, RuntimeError):
        return None


def writable(text: str, cwd: Path, places: list[Path]) -> bool:
    path = resolved(text, cwd)
    return path is not None and any(path.is_relative_to(place) for place in places) and not secret(path, places)


def readable(text: str, cwd: Path, places: list[Path]) -> bool:
    """In the copy or the scratch folder, or the code of a library."""
    path = resolved(text, cwd)
    if path is None or secret(path, places):
        return False
    library = any(path.is_relative_to(one) for one in LIBRARIES) or bool({"site-packages", "node_modules"}.intersection(path.parts))
    return library or str(path) == os.devnull or any(path.is_relative_to(place) for place in places)


def web_page(address: str) -> bool:
    """A public page. A long address can carry data out, so it is asked about."""
    try:
        about = urlsplit(address)
        host = (about.hostname or "").rstrip(".")
        if about.scheme not in ("http", "https") or about.username or len(address) > 400 or len(about.query) > 100:
            return False
    except ValueError:
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith((".local", ".localhost", ".internal", ".lan", ".home.arpa")) and not host.replace(".", "").isdigit()


def split(command: str) -> list[list[str]] | None:
    """The simple commands of a line, each as its words. None when the line has anything that needs a shell to be understood."""
    commands: list[list[str]] = [[]]
    word, started, at = "", False, 0
    redirect = False  # the next word is where output goes

    def end() -> bool:
        nonlocal word, started, redirect
        if started:
            if redirect:
                if word not in ("/dev/null", "&1", "&2"):
                    return False
                redirect = False
            else:
                commands[-1].append(word)
        word, started = "", False
        return True

    while at < len(command):
        char = command[at]
        if char in "\\$`(){}\r\n" or (char in "#~" and not started):
            return None
        if char in " \t":
            if not end():
                return None
        elif char in "'\"":
            close = command.find(char, at + 1)
            inside = command[at + 1:close]
            if close < 0 or (char == '"' and any(c in inside for c in "$`\\")):
                return None
            word, started, at = word + inside, True, close
        elif char in OPERATORS:
            # `2>&1` and `>/dev/null`; a number right before `>` belongs to it.
            if char == ">" and word in ("1", "2"):
                word, started = "", False
            if not end() or redirect:
                return None
            if char == ">":
                target = re.match(r">{1,2}[ \t]*(&[12]|/dev/null)(?=$|[ \t;|&])", command[at:])
                if not target:
                    return None
                at += target.end()
                continue
            run = re.match(r"\|\||&&|;|\|", command[at:])
            if not run or not commands[-1]:
                return None
            commands.append([])
            at += run.end()
            continue
        else:
            if char in "*?[" and (word.rsplit("/", 1)[-1].startswith(".")):
                return None  # `.*` also matches `..`
            word, started = word + char, True
        at += 1
    if not end():
        return None
    return [one for one in commands if one]


def harmless_command(command, cwd: str | None, places: list[Path]) -> bool:
    if isinstance(command, list):  # a shell with the line as its last argument
        command = command[2] if len(command) == 3 and command[1] in ("-lc", "-c") else None
    if not isinstance(command, str) or len(command) > 2000:
        return False
    here = places[0]
    if cwd is not None:
        if not isinstance(cwd, str) or not readable(cwd, here, places):
            return False
        here = resolved(cwd, here)
    commands = split(command)
    if not commands:
        return False
    for name, *args in commands:
        options = [a for a in args if a.startswith("-")]
        others = [a for a in args if not a.startswith("-")]
        if any(("/" in a or "~" in a) for a in options):  # a path inside an option is not looked at
            return False
        if any(a.startswith(bad) for a in options for bad in REFUSED.get(name, ())):
            return False
        if name == "cd":
            if len(args) != 1 or options or not readable(args[0], here, places) or not resolved(args[0], here).is_dir():
                return False
            here = resolved(args[0], here)
        elif name in WORDS_ONLY:
            continue
        elif name in READING:
            if name == "uniq" and len(others) > 1:  # the second is written
                return False
            if not all(readable(a, here, places) for a in others):
                return False
        elif name in WRITING:
            if not others or not all(writable(a, here, places) for a in others):
                return False
        elif name == "sed":
            if len(args) < 3 or args[0] != "-n" or not re.fullmatch(r"[0-9]+(,[0-9]+)?p", args[1]) or not all(not a.startswith("-") and readable(a, here, places) for a in args[2:]):
                return False
        elif name in ("python", "python3"):
            if args in (["--version"], ["-V"]):
                continue
            if args[:2] == ["-m", "py_compile"] and args[2:] and all(writable(a, here, places) for a in args[2:]):
                continue
            if args[:2] == ["-m", "json.tool"] and len(args) == 3 and readable(args[2], here, places):
                continue
            return False
        elif name in ("pip", "uv"):
            if not (args == ["--version"] or (name == "pip" and args[:1] in (["list"], ["show"]) and not options)):
                return False
        else:
            return False
    return True


def harmless(tool: dict, places: list[str]) -> bool:
    """Whether what a program asks about may be done without asking the person."""
    roots = [Path(one).resolve() for one in places]
    cwd = roots[0]
    kind, given = tool.get("kind"), tool.get("rawInput")
    given = given if isinstance(given, dict) else {}
    paths = [c.get("path") for c in tool.get("diffs") or []]
    paths += [place.get("path") for place in tool.get("locations") or [] if isinstance(place, dict)]
    paths += [given.get(name) for name in ("file_path", "filePath", "path", "notebook_path")]
    paths = [p for p in paths if isinstance(p, str) and p]
    if kind == "execute":
        return harmless_command(given.get("command"), given.get("cwd") or given.get("workdir"), roots)
    if kind in ("read", "search"):
        pattern = given.get("pattern")
        if isinstance(pattern, str) and (pattern.startswith(("/", "~")) or ".." in pattern):
            return False
        return all(readable(p, cwd, roots) for p in paths) if paths else kind == "search" and isinstance(pattern, str)
    if kind in ("edit", "delete", "move"):
        return bool(paths) and all(writable(p, cwd, roots) for p in paths)
    if kind == "fetch":
        if isinstance(address := given.get("url"), str):
            return web_page(address)
        return isinstance(query := given.get("query"), str) and len(query) <= 400
    return kind == "think"
