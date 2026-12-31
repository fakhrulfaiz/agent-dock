"""Repairs that need no coding agent: what is wrong is said by the error, and there is one plain thing to do about it. See docs/admin-page.md.

Each is a change to the files of the copy, as a coding agent would make it, so a person sees it before it is saved. Code from elsewhere says what is missing, so
what it says is not trusted: only packages that many use are added, and never a variable that has a value already.
"""

from __future__ import annotations

import ast
import json
import re
import sys
import tomllib
from collections.abc import Callable
from functools import cache
from pathlib import Path

import yaml

from dock import files, starters
from dock.config import allowed_variable
from dock.edit import Project
from dock.files import FileProblem

HERE = Path(__file__).parent
MODULE = re.compile(r"No module named '([\w.]+)'")
ASKED = re.compile(r"(?:pip install|uv add|poetry add)\s+[\"'`]*([A-Za-z0-9][\w.-]*(?:\[[\w,\s-]+\])?)")
NAME = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
WANTS = re.compile(r"\b(needs?|must|required?|missing|not set|not found|ensure|set|provide|configured|environment)\b", re.IGNORECASE)
FAMILY = ("langchain", "langgraph", "langsmith")
# Of a file that the project has, or that is missing in it. A package of that name is somebody else's.
USUAL = frozenset("agent agents api app apps backend client common config configs constants core data database db helper helpers lib libs main memory model models my_agent"
                  " prompt prompts schema schemas server service services settings shared src state test tests tool tools types util utils workflow workflows".split())
CLASHES = "No solution found when resolving dependencies"


def plain(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def package_of(line: str) -> str:
    return plain(re.split(r"[^\w.-]", line.strip(), maxsplit=1)[0])


@cache
def known() -> frozenset[str]:
    return frozenset(line for line in (HERE / "known_packages.txt").read_text(encoding="utf-8").splitlines() if line[:1] != "#")


@cache
def modules() -> dict[str, str]:
    return dict(line.split(":") for line in (HERE / "known_modules.txt").read_text(encoding="utf-8").splitlines() if line[:1] != "#")


def fix(project: Project, problem: str, has_value: Callable[[str], bool]) -> str | None:
    """Changes the files for this problem. Gives what was done, in a few words, or None when it knows nothing to do."""
    for one in (_module, _asked, _built, _clash, _wrap_entry):
        if done := one(project, problem):
            return done
    return _variables(project, problem, has_value)


def choice(problem: str) -> dict | None:
    """What a person has to say: `setting` is input, the field the message goes in, or output, the one that is the reply. `fields` are those there are."""
    said = re.search(r"(?:, but it has|several placeholders:) ([\w, -]+?)\. Set (input|output) in agent\.yaml", problem)
    return {"setting": said[2], "fields": said[1].split(", ")} if said and said[1] != "no fields" else None


# ---------- packages ----------

def listed(project: Project) -> list[str] | None:
    """The packages of the project. None when it has none of its own, or they are written in a way that is not read here."""
    text = project.read("pyproject.toml")
    try:
        found = tomllib.loads(text)["project"].get("dependencies", []) if text is not None else (project.read("requirements.txt") or "").splitlines() or None
    except (tomllib.TOMLDecodeError, KeyError, AttributeError):
        return None
    return [one for one in found if isinstance(one, str)] if isinstance(found, list) else None


def _gcp_package(module: str) -> str | None:
    if not module.startswith("google.cloud."):
        return None
    sub = module.split(".")[2]
    base = re.sub(r"_v[0-9]\w*$", "", sub)
    for name in (f"google.cloud.{sub}", f"google.cloud.{base}"):
        if (mapped := modules().get(name)) and mapped in known():
            return mapped
    candidate = f"google-cloud-{plain(base)}"
    return candidate if candidate in known() else None


def _module(project: Project, problem: str) -> str | None:
    if not (said := MODULE.search(problem)) or said[1].split(".")[0] in USUAL or own(project, said[1]):
        return None
    if said[1] == "google.cloud":  # each part of it is a package, such as google-cloud-storage
        text = "\n".join(project.read(one["path"]) or "" for one in files.listing(project.root) if one["path"].endswith(".py"))
        found = [pkg for a, b in re.findall(r"^\s*(?:from google\.cloud import (\w+)|(?:from|import) google\.cloud\.(\w+))", text, re.MULTILINE) if (pkg := _gcp_package(f"google.cloud.{a or b}"))]
        package = next(iter(dict.fromkeys(found)), None)
        return add(project, elsewhere(project, package) or package) if package else None
    if said[1].startswith("google.cloud.") and (package := _gcp_package(said[1])):
        return add(project, elsewhere(project, package) or package)
    parts = said[1].split(".")
    for many in range(len(parts), 0, -1):  # google.genai is google-genai
        name = ".".join(parts[:many])
        package = modules().get(name) or plain(name)
        if package in known():
            return add(project, elsewhere(project, package) or package)
    return None


def own(project: Project, module: str) -> bool:
    """The project has a file or a folder of that name, so no package is missing."""
    top = module.split(".")[0]
    return any(top in (parts := one["path"].removesuffix(".py").split("/")) and parts[-1] != "" and one["path"].endswith(".py") for one in files.listing(project.root))


def elsewhere(project: Project, package: str) -> str | None:
    """How another list of the project asks for it, such as one of its extras."""
    lines = []
    for one in files.listing(project.root):
        name = one["path"].rpartition("/")[2]
        try:
            if name == "pyproject.toml":
                about = tomllib.loads(project.read(one["path"]) or "")
                groups = [about.get("project", {}).get("dependencies"), *about.get("project", {}).get("optional-dependencies", {}).values(), *about.get("dependency-groups", {}).values()]
                lines += [line for group in groups if isinstance(group, list) for line in group if isinstance(line, str)]
            elif re.fullmatch(r"requirements[\w-]*\.txt", name):
                lines += [line.split(" #")[0].strip() for line in (project.read(one["path"]) or "").splitlines()]
        except (FileProblem, tomllib.TOMLDecodeError, AttributeError):
            continue
    return next((line.replace('"', "'") for line in lines if package_of(line) == package and "@" not in line and not line.startswith("-")), None)


def _asked(project: Project, problem: str) -> str | None:
    """The framework itself says what to install, such as `pip install "pydantic-ai-slim[google]"`."""
    said = ASKED.search(problem)
    return add(project, re.sub(r"\s", "", said[1])) if said and package_of(said[1]) in known() else None


def add(project: Project, package: str) -> str | None:
    have, extras = listed(project), extras_of(package)
    if have is None or any(package_of(one) == package_of(package) and extras <= extras_of(one) for one in have):
        return None
    if project.read("pyproject.toml") is None:
        project.write("requirements.txt", f"{(project.read('requirements.txt') or '').rstrip()}\n{package}\n")
    elif not (_override(project, package, extras) if extras else False) and not _set(project, [package, *have]):
        return None
    return f"Added the package {package}"


def extras_of(line: str) -> set[str]:
    said = re.match(r"\s*[\w.-]+\s*\[([^\]]*)\]", line)
    return {plain(one.strip()) for one in said[1].split(",")} if said else set()


def _override(project: Project, package: str, extras: set[str]) -> bool:
    """A version that was lifted counts instead of every other line, so its extras go there."""
    text = project.read("pyproject.toml")
    lines = tomllib.loads(text).get("tool", {}).get("uv", {}).get("override-dependencies", [])
    if not (old := next((one for one in lines if isinstance(one, str) and package_of(one) == package_of(package)), None)) or extras <= extras_of(old):
        return False
    rest = re.sub(r"^\s*[\w.-]+\s*(\[[^\]]*\])?", "", old)
    new = f"{package_of(old)}[{','.join(sorted(extras | extras_of(old)))}]{rest}"
    if json.dumps(old) not in text:
        return False
    project.write("pyproject.toml", text.replace(json.dumps(old), json.dumps(new)))
    return True


def _set(project: Project, lines: list[str]) -> bool:
    """Writes the list of packages anew, when that changes nothing else."""
    text = project.read("pyproject.toml")
    before = tomllib.loads(text)
    at = re.search(r"^dependencies\s*=\s*\[", text, re.MULTILINE)
    for end in (m.end() for m in re.finditer(r"\]", text[at.end():])) if at else ():  # the first one can belong to an extra
        changed = f"{text[:at.start()]}dependencies = [\n{''.join(f'  {json.dumps(one, ensure_ascii=False)},\n' for one in lines)}]{text[at.end() + end:]}"
        try:
            after = tomllib.loads(changed)
        except tomllib.TOMLDecodeError:
            continue
        if after == before | {"project": before["project"] | {"dependencies": lines}}:
            project.write("pyproject.toml", changed)
            return True
    return False


def _built(project: Project, problem: str) -> str | None:
    """psycopg2 has to be built with the files of PostgreSQL. The same code is also there ready made."""
    have = listed(project)
    if not have or not re.search(r"Failed to build `?psycopg2\b(?!-)", problem) or project.read("pyproject.toml") is None:
        return None
    lines = [re.sub(r"^\s*psycopg2(?![\w-])", "psycopg2-binary", one) for one in have]
    return "Took psycopg2-binary in place of psycopg2" if lines != have and _set(project, lines) else None


def _clash(project: Project, problem: str) -> str | None:
    """Versions that do not go together: those the message names may be newer than the project says."""
    if CLASHES not in problem:
        return None
    if done := _relax_freeze(project, problem):
        return done
    if project.read("pyproject.toml") is None:
        return None
    have = listed(project)
    if not have:
        return None
    named = {plain(one) for one in re.findall(r"([A-Za-z0-9][\w.-]*?)(?:\[[^\]]*\])?(?:[=<>~!]=|[<>])", problem)}
    if any(one.startswith(FAMILY) for one in named):  # each release of one asks for a near one of the others
        named |= {name for one in have if (name := package_of(one)).startswith(FAMILY)}
    lines = [loosened(one) if package_of(one) in named else one for one in have]
    if lines == have and len(named) > 0:  # the message was cut short, or it is one that these bring along
        lines = [loosened(one) for one in have]
    freed = [package_of(new) for old, new in zip(have, lines, strict=True) if old != new]
    return f"Lets {', '.join(freed[:6])}{f' and {len(freed) - 6} more' if len(freed) > 6 else ''} be newer" if freed and _set(project, lines) else None


def _resolve_import(name: str, mod_map: dict[str, str], pkg_set: frozenset[str], existing: set[str]) -> str | None:
    if pkg := _gcp_package(name):
        return pkg
    parts = name.split(".")
    for many in range(len(parts), 0, -1):
        sub = ".".join(parts[:many])
        pkg = mod_map.get(sub) or plain(sub)
        if pkg in pkg_set or pkg in existing:
            return pkg
    return None


def _imported_packages(project: Project, existing: set[str]) -> list[str]:
    mod_map, pkg_set = modules(), known()
    found: list[str] = []
    for one in files.listing(project.root):
        if not one["path"].endswith(".py"):
            continue
        try:
            tree = ast.parse(project.read(one["path"]) or "")
        except (FileProblem, SyntaxError):
            continue
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [f"{node.module}.{alias.name}" if node.module == "google.cloud" else node.module for alias in node.names]
            for name in names:
                top = name.split(".")[0]
                if top in sys.stdlib_module_names or own(project, top):
                    continue
                if pkg := _resolve_import(name, mod_map, pkg_set, existing):
                    found.append(pkg)
    return list(dict.fromkeys(found))


def _relax_freeze(project: Project, problem: str) -> str | None:
    """An old pip-freeze (>60% == pins) is replaced by unpinned top-level imports."""
    if CLASHES not in problem:
        return None
    if project.read("pyproject.toml") is not None:
        have = listed(project)
        if not have:
            return None
        pinned = sum(1 for line in have if "==" in line.split(";", 1)[0])
        if pinned / len(have) <= 0.6:
            return None
        packages = _imported_packages(project, {package_of(line) for line in have})
        if not packages or packages == have:
            return None
        return f"Unpinned {', '.join(packages[:6])}{f' and {len(packages) - 6} more' if len(packages) > 6 else ''} in pyproject.toml" if _set(project, packages) else None
    if (req := project.read("requirements.txt")) is None:
        return None
    req_lines = [s for line in req.splitlines() if (s := line.split("#", 1)[0].strip()) and not s.startswith("-")]
    if not req_lines:
        return None
    pinned = sum(1 for line in req_lines if "==" in line.split(";", 1)[0])
    if pinned / len(req_lines) <= 0.6:
        return None
    packages = _imported_packages(project, {package_of(line) for line in req_lines})
    if not packages:
        return None
    changed = "\n".join(packages) + "\n"
    if changed == req:
        return None
    project.write("requirements.txt", changed)
    return f"Unpinned {', '.join(packages[:6])}{f' and {len(packages) - 6} more' if len(packages) > 6 else ''} in requirements.txt"


def loosened(line: str) -> str:
    """`gradio==5.4.0` as `gradio>=5.4.0`, without what is ruled out above it."""
    line = re.sub(r"\s*\(([^)]*)\)", r"\1", line)
    said = re.fullmatch(r"(\s*[\w.-]+\s*(?:\[[^\]]*\])?)\s*((?:[=<>~!]=?=?\s*[\w.*+-]+\s*,?\s*)+)(;.*)?", line)
    if not said:
        return line
    oldest = [re.sub(r"\.\*$", "", version) for sign, version in re.findall(r"(===?|~=|>=|>)\s*([\w.*+-]+)", said[2])]
    return f"{said[1].strip()}{f'>={oldest[0]}' if oldest else ''}{said[3] or ''}" if re.search(r"==|~=|<", said[2]) else line


# ---------- entry ----------

_ENTRY_PROBLEM = re.compile(
    r"\b(not a runnable|not runnable|is a class|is a function|is a factory|not callable|cannot be run)\b"
    r"|\bentry\b.*\bmust be (?:a|an) (?:StateGraph|Crew|Pydantic AI Agent|Agent\b|function)\b",
    re.IGNORECASE,
)


def _takes_zero_args(args: ast.arguments, *, is_method: bool = False) -> bool:
    positional = len(args.posonlyargs) + len(args.args)
    required_pos = positional - len(args.defaults)
    if is_method:
        if positional == 0:
            return False
        required_pos = max(0, required_pos - 1)
    return required_pos == 0 and not any(d is None for d in args.kw_defaults)


def _is_dataclass(dec: ast.expr) -> bool:
    target = dec.func if isinstance(dec, ast.Call) else dec
    return (isinstance(target, ast.Name) and target.id == "dataclass") or (isinstance(target, ast.Attribute) and target.attr == "dataclass")


def _can_instantiate(node: ast.stmt) -> bool:
    if isinstance(node, ast.FunctionDef):
        return _takes_zero_args(node.args)
    if isinstance(node, ast.ClassDef):
        init = next((s for s in node.body if isinstance(s, ast.FunctionDef) and s.name == "__init__"), None)
        if init is not None:
            return _takes_zero_args(init.args, is_method=True)
        if any(_is_dataclass(d) for d in node.decorator_list):
            return all(s.value is not None for s in node.body if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name))
        return True
    return False


def _wrap_entry(project: Project, problem: str) -> str | None:
    """Wraps a zero-arg class or factory entry in dock_entry.py without an LLM."""
    if not _ENTRY_PROBLEM.search(problem) or (yaml_text := project.read("agent.yaml")) is None:
        return None
    try:
        cfg = yaml.safe_load(yaml_text)
    except (yaml.YAMLError, AttributeError):
        return None
    if not isinstance(cfg, dict) or cfg.get("framework") == "python":
        return None
    entry = cfg.get("entry")
    if not isinstance(entry, str) or ":" not in entry or entry == "dock_entry:agent":
        return None
    module_name, _, target_name = entry.partition(":")
    if not module_name or not all(part.isidentifier() for part in module_name.split(".")) or not target_name.isidentifier():
        return None
    if not (module_file := project.module(module_name)) or (src := project.read(module_file)) is None:
        return None
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    node = next((s for s in tree.body if isinstance(s, (ast.ClassDef, ast.FunctionDef)) and s.name == target_name), None)
    if node is None or not _can_instantiate(node):
        return None
    wrapper = "dock_entry"
    n = 1
    while project.read(f"{wrapper}.py") is not None:
        wrapper = f"dock_entry_{n}"
        n += 1
    if entry == f"{wrapper}:agent":
        return None
    project.write(f"{wrapper}.py", f"from {module_name} import {target_name}\n\nagent = {target_name}()\n")
    project.write("agent.yaml", starters.with_setting(yaml_text, "entry", f"{wrapper}:agent"))
    return f"Wrapped {entry} in {wrapper}.py"


# ---------- variables ----------

def _variables(project: Project, problem: str, has_value: Callable[[str], bool]) -> str | None:
    """Values that the code says it needs, and that agent.yaml does not list. Then a person is asked for them."""
    if "No module named" in problem or not WANTS.search(problem):
        return None
    text = project.read("agent.yaml") or ""
    try:
        have = (yaml.safe_load(text) or {}).get("env") or []
    except (yaml.YAMLError, AttributeError):
        return None
    names = [one for one in dict.fromkeys(NAME.findall(problem)) if allowed_variable(one) and isinstance(have, list) and one not in have]
    if not names or any(map(has_value, names)):  # code that names a key would get it, so a person adds that one
        return None
    project.write("agent.yaml", starters.with_setting(text, "env", [*have, *names]))
    return f"Asks for {', '.join(names)}"
