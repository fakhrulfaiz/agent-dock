"""An agent from a folder on this computer: its files, and an agent.yaml with what its code seems to be."""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

import yaml

from dock import files, kinds, linked, notebooks, parts, starters, swaps
from dock.config import Settings, allowed_variable
from dock.edit import Project
from dock.edit.source import called, option, text_in
from dock.files import FileProblem
from dock.folders import holds_ours
from dock.helper import LOCK, copy_file
from dock.kinds import program

SECRET = re.compile(r"_(KEY|TOKEN|SECRET)$")
EXAMPLES = (".env.example", ".env.sample", ".env.template", "env.example", ".env.dist")  # where projects name their keys, without the real ones
NAMED_BY = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "google-gla": "GEMINI_API_KEY", "groq": "GROQ_API_KEY", "deepseek": "DEEPSEEK_API_KEY", "mistral": "MISTRAL_API_KEY"}
NAMED_MODEL = re.compile(rf"({'|'.join(NAMED_BY)}):[a-z][\w./-]*\d[\w./-]*")  # openai:gpt-5.6, as Pydantic AI and LangChain take it
PLACEHOLDER = re.compile(r"\{([A-Za-z_][\w-]*)\}")  # as CrewAI reads them
ON_A_DISK = re.compile(r"\s*@\s*file://.*")  # where conda had it when it made the list
CHAINED = re.compile(r"compile|with_config|(add|set)_\w+")  # StateGraph(…).add_node(…).compile() is still the graph

MOST_PARTS = 40
TEAM = "dock_team"  # the file for a team that plain Python leads
TEAM_CODE = '''"""The whole team answers a message, and not one of its agents. Made by agent-dock."""

from {module} import {name}


{run} run(message, context):
    return str({wait}{name}(message))
'''


def found_folder(path: str, settings: Settings) -> Path:
    place = Path(path).expanduser()
    if not place.is_absolute() or not place.is_dir():
        raise FileProblem("Write the full path of a folder on the computer that agent-dock runs on")
    place = place.resolve()
    if holds_ours(place, settings):
        raise FileProblem("This folder holds the agents or the saved conversations of agent-dock. Choose another one")
    return place


CANDIDATE_MARKERS = ("agent.yaml", "langgraph.json", "pyproject.toml", "requirements.txt", "go.mod", "Cargo.toml", "package.json")
SKIP_DIRS = {"__pycache__", "node_modules", "dist", "build", "target", "venv"}


def candidate_folders(root: Path, limit: int = 20) -> list[dict]:
    """Subfolders of `root` that look like an agent of their own, skipping symlinks and build dirs."""
    if not root.is_dir() or limit <= 0:
        return []
    found: list[dict] = []
    for here, dirs, names in os.walk(root):
        relative = Path(here).relative_to(root)
        dirs[:] = sorted(
            d for d in dirs
            if not d.startswith(".")
            and d not in SKIP_DIRS
            and files.allowed(d)
            and len(relative.parts) < 5
            and not os.path.islink(os.path.join(here, d))
            and not files.leads_out(os.path.join(here, d))
            and not files.made_by_tool(os.path.join(here, d))
        )
        if not relative.parts:
            continue
        regular = {n for n in names if not os.path.islink(os.path.join(here, n)) and not files.leads_out(os.path.join(here, n))}
        hint = next((m for m in CANDIDATE_MARKERS if m in regular), None)
        if hint is None:
            hint = next((n for n in sorted(regular) if n.lower().endswith(".ipynb") and files.allowed(n)), None)
        if hint is not None:
            found.append({"path": relative.as_posix(), "hint": hint})
    return sorted(found, key=lambda item: item["path"])[:limit]


def bring(source: Path, target: Path, agent_id: str, name: str, notebook: str | None = None) -> None:
    """`notebook`: the one of the folder that becomes the agent, also when there is other code."""
    listed = files.listing(source)
    if len(listed) >= files.MAX_FILES:
        raise FileProblem(
            f"The folder has {files.MAX_FILES} files or more. Choose the folder with only the agent",
            folders=candidate_folders(source),
        )
    for one in listed:
        copy_file(source, target, one["path"])
    if (source / LOCK).is_file() and not (source / LOCK).is_symlink():
        shutil.copyfile(source / LOCK, target / LOCK)
    project = Project(target)
    if notebook is None and (about := project.read("agent.yaml")) is not None:
        changed = starters.with_setting(about, "name", name)
    else:
        python = notebook is None and any(f["path"].endswith(".py") for f in listed)
        seen = recognise(project) if python else None
        made, problem = None, None
        if not (seen and seen[3]):
            made, problem = from_notebook(source, target, notebook)
        if notebook is not None and made is None:
            raise FileProblem(problem or f"There is no notebook '{notebook[:200]}' here")
        if made is None and (not seen or (not seen[3] and program.recognise(project.read))):
            found = program.recognise(project.read)
            if found is None:
                raise FileProblem(problem or "There is no Python file, go.mod, package.json or Cargo.toml in this folder. For another language, add an agent.yaml with framework: program")
            changed = starters.settings(name=name, framework="program", **found[0])
            project.new.update(found[1])
        else:
            kind, entry, env, _ = made[2] if made else seen
            said, wanted = "", []
            if made:
                path, converted, _ = made
                env = [*converted.variables, *(v for v in env if v not in converted.plain)]
                env, wanted = list(dict.fromkeys(env))[:20], converted.packages
                said = f"# The code was made from {path}\n" if path.isprintable() else ""
                if converted.held_key:
                    said += "# A key is written in the notebook. It was not copied into the code; the notebook in this folder still has it\n"
            changed = starters.settings(name=name, framework=kind, entry=entry, env=env, takes=fields_of(project, entry) if kind == "crewai" else None)
            if more := may_need(source, env):
                changed = f"# Its example of a .env file also names: {', '.join(more)}\n{changed}"
            changed = said + changed
            packages(project, agent_id, kinds.KINDS[kind].packages, wanted, kinds.KINDS[kind].least, entry.partition(":")[0])
            if newer := at_least(project, kinds.KINDS[kind].least):
                changed = f"# The code asks for {', '.join(newer)}, which is too old for agent-dock. A newer one is installed\n{changed}"
    if own := named_itself(project, source.name):
        project.new[f"{own}/__init__.py"] = OWN_NAME
    (target / "agent.yaml").write_bytes(files.encode(changed))
    for path, text in project.new.items():
        (target / path).parent.mkdir(parents=True, exist_ok=True)
        (target / path).write_bytes(files.encode(text))


OWN_NAME = """# The code imports the folder it was in by its name, which is another one here.
from pathlib import Path

__path__ = [str(Path(__file__).parent.parent)]
"""


def named_itself(project: Project, folder: str) -> str | None:
    """The name of its folder, when its code imports from that and has nothing else of this name."""
    trees = trees_of(project)
    if not folder.isidentifier() or any(module.split(".")[0] == folder for module in trees) or (project.root / folder).exists():
        return None
    found = (n for tree in trees.values() for n in ast.walk(tree) if isinstance(n, ast.ImportFrom | ast.Import))
    names = {name for n in found for name in ([n.module or ""] if isinstance(n, ast.ImportFrom) and not n.level else [a.name for a in n.names] if isinstance(n, ast.Import) else [])}
    return folder if any(name.split(".")[0] == folder for name in names) else None


def bring_linked(source: Path, target: Path, agent_id: str, name: str) -> None:
    """The same, but the code stays in its folder: only agent.yaml and the tests are ours. See docs/design/linked.md."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        made = Path(scratch) / "made"
        made.mkdir()
        bring(source, made, agent_id, name)
        new = [one["path"] for one in files.listing(made) if one["path"] not in (*files.OURS, linked.PROJECT) and not there(source, one["path"])]
        if new:
            raise FileProblem(f"agent-dock has to write {new[0]} beside this code, so its files have to be copied")
        for one in files.OURS:
            if (made / one).is_dir():
                shutil.copytree(made / one, target / one)
            elif (made / one).is_file():
                shutil.copyfile(made / one, target / one)
    linked.link(target, source)


def bring_notebook(name, text, target: Path, agent_id: str, called: str) -> None:
    """An agent from a notebook that somebody sent from their own device."""
    if not isinstance(name, str) or not isinstance(text, str) or not name.lower().endswith(".ipynb"):
        raise FileProblem("Choose a Jupyter notebook, a file that ends with .ipynb")
    name = re.sub(r"[^\w .()-]+", "_", re.split(r"[/\\]", name)[-1]).strip(". ")[-120:]
    if not files.allowed(name):
        name = "notebook.ipynb"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        (Path(scratch) / name).write_bytes(text.encode("utf-8", "replace"))
        bring(Path(scratch), target, agent_id, called, name)


def from_notebook(source: Path, target: Path, only: str | None = None) -> tuple[tuple[str, notebooks.Converted, tuple] | None, str | None]:
    """Writes the code of the first notebook that has an agent: (its path, what it became, what `recognise` says), or why none did."""
    paths = [f["path"] for f in files.listing(source, largest=sys.maxsize) if f["path"].lower().endswith(".ipynb") and only in (None, f["path"])]
    problem = None
    for path in sorted(paths, key=lambda p: (p.count("/"), len(p), p)):
        written = []
        try:
            if (source / path).stat().st_size > notebooks.LARGEST:
                raise FileProblem(f"{path} is larger than {notebooks.LARGEST // 1024 // 1024} MB, too large to make an agent from")
            converted = notebooks.convert(files.data(source, path, notebooks.LARGEST), path)
            # Only what is not there yet: nothing of the project is written over.
            new = {one: text for one, text in converted.files.items() if not there(source, one) and not there(target, one)}
            stems = ("agent", "notebook_agent", *(f"notebook_agent_{n}" for n in range(2, 100)))
            main = next(f"{s}.py" for s in stems if not there(source, f"{s}.py") and not there(source, s) and f"{s}.py" not in new and not any(one.startswith(f"{s}/") for one in new))
            for one, text in [*new.items(), (main, converted.code)]:
                try:
                    files.write(target, one, text, None)
                except FileProblem:
                    if one == main:
                        raise
                    continue  # a name below a file, for example; loading says what is missing
                written.append(one)
            project = Project(target)
            seen = recognise(project)
            if seen[3]:
                for one, text in project.new.items():  # what leads a team
                    files.write(target, one, text, None)
                if not there(target, path):  # too large to be among the files, but it stays with the agent
                    (target / path).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source / path, target / path, follow_symlinks=False)
                return (path, converted, seen), None
            problem = problem or f"There is no agent that agent-dock knows in {path}"
        except FileProblem as found:
            problem = problem or str(found)
        for one in written:
            (target / one).unlink()
    return None, problem


def there(root: Path, path: str) -> bool:
    return (root / path).exists() or (root / path).is_symlink()


def may_need(source: Path, known: list[str]) -> list[str]:
    """Keys that the project's own example names. Often only some of them are needed, so nobody has to set them."""
    found = {}
    for name in EXAMPLES:
        if (source / name).is_file() and not (source / name).is_symlink():
            for line in (source / name).read_text(encoding="utf-8", errors="replace")[:20_000].splitlines():
                if (said := re.match(r"[#\s]*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=", line)) and SECRET.search(said[1]) and allowed_variable(said[1]):
                    found[said[1]] = True
    return [name for name in found if name not in known][:20]


def of_poetry(text: str) -> list[str] | None:
    """The packages of a project that lists them the way of Poetry, which uv does not read."""
    try:
        about = tomllib.loads(text)
        listed = None if "project" in about else about["tool"]["poetry"]["dependencies"]
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(listed, dict):
        return None
    found = []
    for name, wanted in listed.items():
        wanted = {"version": wanted} if isinstance(wanted, str) else wanted
        if name.lower() == "python" or not isinstance(wanted, dict) or not isinstance(wanted.get("version"), str):
            continue  # one from a folder, or of another kind; loading says what is missing
        extras = f"[{','.join(map(str, wanted['extras']))}]" if isinstance(wanted.get("extras"), list) and wanted["extras"] else ""
        found.append(f"{name}{extras}{','.join(filter(None, map(version_of, wanted['version'].split(','))))}")
    return found


def python_of_poetry(text: str) -> str:
    said = tomllib.loads(text)["tool"]["poetry"].get("dependencies", {}).get("python")
    return version_of(said) if isinstance(said, str) and said.strip()[:1] in tuple("^~<>") else ""


def version_of(one: str) -> str:
    """`^1.2` and `~1.2` of Poetry as the versions that every tool knows."""
    one = one.strip()
    if (said := re.fullmatch(r"([~^])\s*(\d+(?:\.\d+)*)(\S*)", one)) is None:
        return "" if one in ("", "*") else f"=={one}" if one[0].isdigit() else one.replace(" ", "")
    parts = [int(n) for n in said[2].split(".")]
    if said[1] == "~":
        at = min(1, len(parts) - 1)
    else:  # up to the next change of the first number that is not 0
        at = next((i for i, n in enumerate(parts) if n), len(parts) - 1)
    below = [*parts[:at], parts[at] + 1, *[0] * (len(parts) - at - 1)]
    return f">={said[2]}{said[3]},<{'.'.join(map(str, below))}"


def package_name(line: str) -> str:
    return re.split(r"[^\w.-]", line, maxsplit=1)[0].lower().replace("_", "-")


def packages_beside(project: Project, module: str) -> str:
    """The folder, with a slash, nearest above the agent that lists packages."""
    parts = module.split(".")[:-1]
    for many in range(len(parts), 0, -1):
        folder = "/".join(parts[:many]) + "/"
        if any(project.read(folder + name) is not None for name in ("pyproject.toml", "requirements.txt")):
            return folder
    return ""


def said_by(text: str) -> tuple[list[str], str]:
    """The packages and the Python of a pyproject.toml."""
    try:
        about = tomllib.loads(text).get("project", {})
    except tomllib.TOMLDecodeError:
        return [], ""
    listed, python = about.get("dependencies", []), about.get("requires-python", "")
    return [one for one in listed if isinstance(one, str)] if isinstance(listed, list) else [], python if isinstance(python, str) else ""


def ranged(package: str, least: tuple[str, ...]) -> str:
    """Ours up to the version we write for new agents, so that uv can take an older one that the other packages of the project need."""
    name, _, version = package.partition("==")
    oldest = next((one.partition(">=")[2] for one in least if package_name(one) == package_name(name)), None)
    return f"{name}>={oldest},<={version}" if oldest else package


def packages(project: Project, agent_id: str, needed: tuple[str, ...], wanted: list[str] = (), least: tuple[str, ...] = (), module: str = "") -> None:
    """`wanted`: what a notebook installs; like the lines of requirements.txt. `least`: the oldest ones that work, for a project with packages of its own.
    `module`: where the agent is, as a project of several parts has the packages beside each of them."""
    text, beside = project.read("pyproject.toml"), ""
    if (text is None or only_tools(text)) and project.read("requirements.txt") is None:
        beside = packages_beside(project, module)
        text = project.read(f"{beside}pyproject.toml") if beside else text
    if beside and text is not None and of_poetry(text) is None and not only_tools(text):
        listed, python = said_by(text)
        listed += [one for one in (ranged(one, least) for one in needed) if package_name(one) not in map(package_name, listed)]
        project.known.setdefault("pyproject.toml", None)
        project.new["pyproject.toml"] = starters.project(agent_id, [line.replace('"', "'") for line in listed], python_of(project, python))
        return
    poetry = of_poetry(text) if text is not None else None
    tools = only_tools(text) if text is not None and poetry is None else False
    if text is None or poetry is not None or tools:
        listed = [ON_A_DISK.sub("", line.split(" #")[0]).strip() for line in (project.read(f"{beside}requirements.txt") or "").splitlines()]
        listed = poetry or [line for line in listed if re.match(r"[A-Za-z0-9]", line)]
        if listed:
            needed = tuple(ranged(one, least) for one in needed)
        for more in (wanted, needed):
            have = {package_name(line) for line in listed}
            listed += [p for p in more if package_name(p) not in have]
        project.known.setdefault("pyproject.toml", None)
        made = starters.project(agent_id, [line.replace('"', "'") for line in listed], python_of(project, python_of_poetry(text) if poetry is not None else ""))
        project.new["pyproject.toml"] = f"{made}\n{text}" if tools else made
        return
    if needed or wanted:
        of_python(project)
    needed = tuple(ranged(one, least) for one in needed)
    for one in (*wanted, *needed):
        try:
            project.package(one)
        except FileProblem:  # written in another way; loading says what is missing
            return


def only_tools(text: str) -> bool:
    """A pyproject.toml with settings of tools only, such as a formatter. The packages are in requirements.txt then."""
    try:
        about = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return False
    return not {"project", "dependency-groups", "build-system"} & set(about) and "uv" not in about.get("tool", {})


def at_least(project: Project, least: tuple[str, ...]) -> list[str]:
    """Rules out versions that are too old for our adapter, which its uv.lock may name. uv then makes that file new.
    Gives what the project itself asks for and does not get, as only older ones would fit."""
    text = project.read("pyproject.toml")
    try:
        about = tomllib.loads(text)
        uv = about.get("tool", {}).get("uv", {})
        old = {package_name(one): one for one in about.get("project", {}).get("dependencies", []) if too_old(one, least)}
        lines = {}
        if old and "override-dependencies" not in uv:
            lines["override-dependencies"] = [with_extras(one, old[package_name(one)]) for one in least if package_name(one) in old]
        else:
            old = {}
        if (rest := [one for one in least if package_name(one) not in old]) and "constraint-dependencies" not in uv:
            lines["constraint-dependencies"] = rest
        if not lines:
            return []
        added = "".join(f"{name} = {json.dumps(value)}\n" for name, value in lines.items())
        header = re.search(r"^\[tool\.uv\][^\n]*\n", text, re.MULTILINE)
        changed = f"{text[:header.end()]}{added}{text[header.end():]}" if header else f"{text.rstrip()}\n\n[tool.uv]\n{added}"
        if any(tomllib.loads(changed)["tool"]["uv"][name] != value for name, value in lines.items()):
            return []
    except (tomllib.TOMLDecodeError, KeyError, TypeError, AttributeError):  # written in another way; loading says what is missing
        return []
    project.write("pyproject.toml", changed)
    return [one.split(";")[0].strip() for one in old.values()]


def too_old(line: str, least: tuple[str, ...]) -> bool:
    """Whether a package of the project can only be one that is older than `least`."""
    from packaging.requirements import InvalidRequirement, Requirement

    oldest = next((one.partition(">=")[2] for one in least if package_name(one) == package_name(line)), None)
    if oldest is None:
        return False
    try:
        asked = Requirement(line)
    except InvalidRequirement:
        return False
    # A newer one fits when the oldest does, or one that it names itself, or any after those.
    named = [oldest, *(v for one in asked.specifier if (v := one.version.removesuffix(".*")) and newer_than(v, oldest)), "9999"]
    return asked.url is None and not any(asked.specifier.contains(v, prereleases=True) for v in named)


def newer_than(version: str, other: str) -> bool:
    from packaging.version import InvalidVersion, Version

    try:
        return Version(version) > Version(other)
    except InvalidVersion:
        return False


def with_extras(package: str, asked: str) -> str:
    """`crewai>=1.14` with the `[tools]` that the project asks for."""
    extras = re.match(r"\s*[\w.-]+\s*(\[[^\]]*\])", asked)
    return re.sub(r"^[\w.-]+", lambda name: name[0] + extras[1], package) if extras else package


def python_of(project: Project, wanted: str = "") -> str:
    """The `requires-python` of a project from elsewhere, always for one Python: the one that it names, otherwise the oldest from 3.12 that it lets in, for which
    older packages are made too. uv looks for packages for every Python that a project lets in, and takes the newest. `wanted`: what it says itself."""
    clauses = [one for one in wanted.split(",") if one.strip()]
    if not all(map(read_clause, clauses)):  # such as ==3.12.*
        return wanted
    fits = [minor for minor in range(12, 30) if all(lets_in(one, minor) for one in clauses)]
    if not fits:
        fits = [minor for minor in range(11, 8, -1) if all(lets_in(one, minor) for one in clauses)]
    if not fits:
        return wanted
    named = project.read(files.NAMED_PYTHON)
    said = re.match(r"\s*(?:cpython@?)?3\.(\d+)", named or "")
    minor = int(said[1]) if said and int(said[1]) in fits else fits[0]
    if named is not None and not (said and int(said[1]) == minor):
        project.write(files.NAMED_PYTHON, f"3.{minor}\n")
    return f">=3.{minor},<3.{minor + 1}"


def of_python(project: Project) -> None:
    """Puts it into the pyproject.toml that is there."""
    text = project.read("pyproject.toml")
    try:
        about = tomllib.loads(text)["project"]
        wanted = about.get("requires-python", "")
        if "requires-python" in about.get("dynamic", []) or (python := python_of(project, wanted)) == wanted:
            return
        at = re.search(r"^\[project\][^\n]*\n", text, re.MULTILINE).end()
        line = f'requires-python = "{python}"'
        changed = text[:at] + (re.sub(r"^requires-python\s*=\s*([\"'])[^\"'\n]*\1", line, text[at:], count=1, flags=re.MULTILINE) if wanted else f"{line}\n{text[at:]}")
        if tomllib.loads(changed)["project"] != about | {"requires-python": python}:
            return
    except (tomllib.TOMLDecodeError, KeyError, TypeError, AttributeError):  # written in another way; loading says what is missing
        return
    project.write("pyproject.toml", changed)


def read_clause(clause: str) -> re.Match | None:
    """One part of `requires-python`, when it is a plain one."""
    return re.fullmatch(r"\s*(>=|>|<|<=|~=)\s*(\d+)(?:\.(\d+))?([\d.]*)\s*", clause)


def lets_in(clause: str, minor: int) -> bool:
    """Whether it lets Python 3.`minor` in."""
    said = read_clause(clause)
    version, ours = (int(said[2]), int(said[3] or 0)), (3, minor)
    if said[1] in (">=", "~="):
        return ours >= version if said[1] == ">=" or not said[4] else ours == version
    if said[1] == ">":
        return ours > version or bool(said[4]) and ours == version
    return ours < version or said[1] == "<=" and ours == version


def trees_of(project: Project) -> dict[str, ast.Module]:
    trees = {}
    for one in files.listing(project.root):
        path = one["path"]
        module = path.removesuffix(".py").replace("/", ".")
        if path.endswith(".py") and re.fullmatch(r"\w+(\.\w+)*", module) and not re.search(r"(^|\.)(tests?|test_\w+|conftest|setup)(\.|$)", module):
            try:
                trees[module.removesuffix(".__init__")] = ast.parse(project.read(path))
            except (SyntaxError, ValueError, FileProblem):
                continue
    return trees


def agents_in(trees: dict[str, ast.Module]) -> tuple[list[parts.Part], parts.Uses]:
    own = {module.split(".")[0] for module in trees}  # a folder `agents` of the project is not the package of that name

    def made_from(names: set[str]) -> tuple[str, ...]:
        """The classes of the project that are made from these."""
        known, before = set(names), 0
        while before != len(known):
            before = len(known)
            known |= {n.name for t in trees.values() for n in t.body if isinstance(n, ast.ClassDef) and any(ast.unparse(b).split("[")[0].split(".")[-1] in known for b in n.bases)}
        return tuple(known - names)

    derived = {key: made_from({name for names in kind.made_by.values() for name in names}) for key, kind in kinds.KINDS.items()}

    def candidates(module: str, tree: ast.Module):
        imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        for key, kind in kinds.KINDS.items():
            made = tuple(
                name for package, names in kind.made_by.items()
                if package.split(".")[0] not in own and any(i == package or i.startswith(f"{package}.") for i in imported) for name in names
            )
            for sure, name in entries_in(tree, (*made, *derived[key])) if made else ():
                yield key, sure * 10 - module.count("."), name

    return parts.read(trees, candidates)


def recognise(project: Project) -> tuple[str, str, list[str], bool]:
    """(framework, entry, environment variables, whether it found them) as far as the code shows them. A guess, which loading then proves or not."""
    trees = trees_of(project)
    env = variables(trees.values())
    found, uses = agents_in(trees)
    if served := of_server(project, trees):
        named = [uses.find(tuple(one.split(":"))) for one in served]
        # The first is the one its server would show, unless another one has it work.
        over = [n for n, place in enumerate(named) if place and named[0] in uses.all(place) and place not in uses.all(named[0])] if named[0] else []
        at = max(over, key=lambda n: len(uses.all(named[n])), default=0)
        return "langgraph", served[at], env, True
    if found:
        best = parts.leader(found, uses)
        if (both := parts.together(found, uses, trees)) and both.takes and all(map(str.isidentifier, both.place[0].split("."))) and len(both.uses) > len(best.uses) + 1 and project.read(f"{TEAM}.py") is None:
            module, name = both.place
            project.new[f"{TEAM}.py"] = TEAM_CODE.format(module=module, name=name, run="async def" if both.waits else "def", wait="await " if both.waits else "")
            return "python", f"{TEAM}:run", env, True
        return best.kind, compiled(trees, best), env, True
    run = next((m for m, t in trees.items() for n in t.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "run"), None)
    return "python", f"{run}:run" if run else "agent:run", env, run is not None


def fields_of(project: Project, entry: str) -> dict | None:
    """The fields of a message for a crew with several placeholders, such as {company}. None when there is only one."""
    folder = entry.partition(":")[0].replace(".", "/").rpartition("/")[0]
    before = f"{folder}/" if folder else ""
    names = {}
    for one in ("agents", "tasks"):
        try:
            listed = yaml.safe_load(project.read(f"{before}config/{one}.yaml") or "")
        except (yaml.YAMLError, FileProblem):
            continue
        for about in listed.values() if isinstance(listed, dict) else ():
            for part in ("role", "goal", "backstory", "description", "expected_output", "output_file") if isinstance(about, dict) else ():
                names |= dict.fromkeys(PLACEHOLDER.findall(str(about.get(part) or "")))
    return dict.fromkeys(names, "text") if len(names) > 1 else None


def choices(project: Project, entry: str) -> dict:
    """The agents in the code, those that lead first. `now`: the entry in this list. `alone`: others work without it, so there is something to choose."""
    trees = trees_of(project)
    found, uses = agents_in(trees)
    module, _, name = entry.partition(":")
    now = uses.find((module, name))
    near = {now, *(uses.all(now) if now else ())}
    if now and not any(one.place == now for one in found):  # such as a graph that is compiled there
        now = next((one.place for one in found if one.place in uses.direct(now)), now) if f"{TEAM}:run" != entry else now
    tops = parts.leading(found)
    listed = sorted(found, key=lambda one: (one not in tops, -one.web, -len(one.uses), not one.runs_in))[:MOST_PARTS]
    return {
        "now": next((compiled(trees, one) for one in listed if one.place == now), None), "alone": bool(now) and any(one.place not in near and one.sure > 10 for one in tops),
        "agents": [{"entry": compiled(trees, one), "framework": one.kind, "uses": [":".join(place) for place in one.uses], "runs_in": one.runs_in, "web": one.web > 0} for one in listed],
    }


def compiled(trees: dict[str, ast.Module], part: parts.Part) -> str:
    """Its entry. A graph that waits for a person at a step is taken as it is compiled."""
    module, name = part.place
    for node in trees[module].body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and called(node.value) == "compile" and stops(node.value):
            if getattr(getattr(node.value.func, "value", None), "id", "") == name:
                return f"{module}:{node.targets[0].id}"
    return part.entry


def of_server(project: Project, trees: dict[str, ast.Module]) -> list[str]:
    """The graphs that `langgraph.json` names, for LangGraph's own server."""
    try:
        graphs = json.loads(project.read("langgraph.json") or "{}").get("graphs")
        named = [(one["path"] if isinstance(one, dict) else one).rpartition(":") for one in graphs.values()]
    except (ValueError, AttributeError, KeyError, TypeError, FileProblem):
        return []
    found = []
    for path, _, name in named:
        module = path.removeprefix("./").removesuffix(".py").replace("/", ".").removesuffix(".__init__")
        if module in trees and name.isidentifier():
            found.append(f"{module}:{before_compiled(trees[module], name)}")
    return found


def before_compiled(tree: ast.Module, name: str) -> str:
    """The graph before it is compiled, which can also be changed on the picture."""
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == name and called(node.value) == "compile" and not stops(node.value):
            before = getattr(node.value.func.value, "id", "") if isinstance(node.value.func, ast.Attribute) else ""
            if any(isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == before and called(n.value) == "StateGraph" for n in tree.body):
                return before
    return name


def stops(call: ast.AST) -> bool:
    """It waits for a person at a step, which only the compiled graph knows."""
    return isinstance(call, ast.Call) and any(option(call, name) is not None for name in ("interrupt_before", "interrupt_after"))


def makes(node: ast.AST, made: tuple[str, ...]) -> bool:
    while called(node) not in made:
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or not CHAINED.fullmatch(node.func.attr):
            return False
        node = node.func.value
    return True


def only_a_base(node: ast.ClassDef) -> bool:
    """A class that others are made from, so nothing can be made of it by itself."""
    return any(isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and any(ast.unparse(d).endswith("abstractmethod") for d in n.decorator_list) for n in node.body)


def entries_in(tree: ast.Module, made: tuple[str, ...]) -> list[tuple[int, str]]:
    """The agents of a file, with how sure it is: variables, functions that make one, classes that do, or anything else."""
    found = {n.targets[0].id: 4 if n.targets[0].id == "root_agent" else 3 for n in tree.body
             if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and makes(n.value, made)}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(called(n) in made for n in ast.walk(node)):
            found.setdefault(node.name, 2 if isinstance(node, ast.FunctionDef) and len(node.args.args) == len(node.args.defaults) else 1)
        # a class with a method that makes it, such as the projects of CrewAI
        elif isinstance(node, ast.ClassDef) and any(called(n) in made for n in ast.walk(node)) and not only_a_base(node):
            found.setdefault(node.name, 1)
    if found:
        return [(sure, name) for name, sure in found.items()]
    rest = [n for n in tree.body if not (isinstance(n, ast.ClassDef) and only_a_base(n))]
    return [(1, "build")] if any(called(n) in made for one in rest for n in ast.walk(one)) else []


def settings_keys(tree: ast.AST) -> list[str]:
    """Uppercase secret-named attributes and Field(alias=...) strings on BaseSettings subclasses."""
    found: dict[str, bool] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        if not any(ast.unparse(b).split("[")[0].split(".")[-1] == "BaseSettings" for b in node.bases):
            continue
        for stmt in node.body:
            if not isinstance(stmt, ast.AnnAssign) or not isinstance(stmt.target, ast.Name):
                continue
            attr = stmt.target.id
            if attr.isupper() and (SECRET.search(attr) or swaps.names_model(attr)) and allowed_variable(attr):
                found[attr] = True
            if stmt.value is not None and called(stmt.value) == "Field":
                alias = text_in(option(stmt.value, "alias"))
                if alias and alias.isupper() and (SECRET.search(alias) or swaps.names_model(alias)) and allowed_variable(alias):
                    found[alias] = True
    return list(found)


def variables(trees) -> list[str]:
    """The keys the code cannot do without."""
    found, named, own = {}, {}, {}  # `own`: what the code sets itself. A key it only passes on
    usual = {about["class"]: starters.FIRST_MODELS[name][1] for name, about in starters.PROVIDERS.items() if about and starters.FIRST_MODELS[name][1]}
    trees = list(trees)
    for tree in trees:
        for name in settings_keys(tree):
            found[name] = True
    for node in (n for tree in trees for n in ast.walk(tree)):
        if isinstance(node, ast.Subscript) and ast.unparse(node.value).endswith("environ"):
            (found if isinstance(node.ctx, ast.Load) else own)[text_in(node.slice)] = True
        elif isinstance(node, ast.Call) and ast.unparse(node.func).endswith(("environ.get", "getenv")) and len(node.args) == 1:
            if SECRET.search(name := text_in(node.args[0]) or "") or swaps.names_model(name):
                found[text_in(node.args[0])] = True
        elif isinstance(node, ast.keyword) and node.arg in ("model", "model_name") and isinstance(node.value, ast.Call) and ast.unparse(node.value.func).endswith(("environ.get", "getenv")) and len(node.value.args) == 1:
            found[text_in(node.value.args[0])] = True  # a model has no name without it
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and (said := NAMED_MODEL.fullmatch(node.value)):
            named[NAMED_BY[said[1]]] = True
        elif called(node) in usual and option(node, "api_key") is None and option(node, "base_url") is None:
            found[usual[called(node)]] = True
    if len(named) == 1:  # more are a list to choose from
        found |= named
    return [name for name in found if name and allowed_variable(name) and (name not in own or SECRET.search(name))][:20]
