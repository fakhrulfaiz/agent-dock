"""An agent from a folder on this computer: its files, and an agent.yaml with what its code seems to be."""

from __future__ import annotations

import ast
import json
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

from dock import files, kinds, notebooks, starters
from dock.config import Settings, allowed_variable
from dock.edit import Project
from dock.edit.source import called, option, text_in
from dock.files import FileProblem
from dock.folders import holds_ours
from dock.helper import LOCK, copy_file
from dock.kinds import program

SECRET = re.compile(r"_(KEY|TOKEN|SECRET)$")
EXAMPLES = (".env.example", ".env.sample", ".env.template", "env.example", ".env.dist")  # where projects name their keys, without the real ones
CHAINED = re.compile(r"compile|with_config|(add|set)_\w+")  # StateGraph(…).add_node(…).compile() is still the graph


def found_folder(path: str, settings: Settings) -> Path:
    place = Path(path).expanduser()
    if not place.is_absolute() or not place.is_dir():
        raise FileProblem("Write the full path of a folder on the computer that agent-dock runs on")
    place = place.resolve()
    if holds_ours(place, settings):
        raise FileProblem("This folder holds the agents or the saved conversations of agent-dock. Choose another one")
    return place


def bring(source: Path, target: Path, agent_id: str, name: str, notebook: str | None = None) -> None:
    """`notebook`: the one of the folder that becomes the agent, also when there is other code."""
    listed = files.listing(source)
    if len(listed) >= files.MAX_FILES:
        raise FileProblem(f"The folder has {files.MAX_FILES} files or more. Choose the folder with only the agent")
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
            changed = starters.settings(name=name, framework=kind, entry=entry, env=env)
            if more := may_need(source, env):
                changed = f"# Its example of a .env file also names: {', '.join(more)}\n{changed}"
            changed = said + changed
            packages(project, agent_id, kinds.KINDS[kind].packages, wanted)
            at_least(project, kinds.KINDS[kind].least)
    (target / "agent.yaml").write_bytes(files.encode(changed))
    for path, text in project.new.items():
        (target / path).write_bytes(files.encode(text))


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
            seen = recognise(Project(target))
            if seen[3]:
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


def packages(project: Project, agent_id: str, needed: tuple[str, ...], wanted: list[str] = ()) -> None:
    """`wanted`: what a notebook installs; like the lines of requirements.txt."""
    text = project.read("pyproject.toml")
    poetry = of_poetry(text) if text is not None else None
    tools = only_tools(text) if text is not None and poetry is None else False
    if text is None or poetry is not None or tools:
        listed = [line.split(" #")[0].strip() for line in (project.read("requirements.txt") or "").splitlines()]
        listed = poetry or [line for line in listed if re.match(r"[A-Za-z0-9]", line)]
        for more in (wanted, needed):
            have = {package_name(line) for line in listed}
            listed += [p for p in more if package_name(p) not in have]
        project.known.setdefault("pyproject.toml", None)
        made = starters.project(agent_id, [line.replace('"', "'") for line in listed])
        project.new["pyproject.toml"] = f"{made}\n{text}" if tools else made
        return
    if needed or wanted:
        of_python(project)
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


def at_least(project: Project, least: tuple[str, ...]) -> None:
    """Rules out versions that are too old for our adapter, which its uv.lock may name. uv then makes that file new."""
    text = project.read("pyproject.toml")
    try:
        if not least or "constraint-dependencies" in tomllib.loads(text).get("tool", {}).get("uv", {}):
            return
        line = f"constraint-dependencies = {json.dumps(list(least))}\n"
        header = re.search(r"^\[tool\.uv\][^\n]*\n", text, re.MULTILINE)
        changed = f"{text[:header.end()]}{line}{text[header.end():]}" if header else f"{text.rstrip()}\n\n[tool.uv]\n{line}"
        if tomllib.loads(changed)["tool"]["uv"]["constraint-dependencies"] != list(least):
            return
    except (tomllib.TOMLDecodeError, KeyError, TypeError, AttributeError):  # written in another way; loading says what is missing
        return
    project.write("pyproject.toml", changed)


def of_python(project: Project) -> None:
    """Lets the project have only the Python that our packages work with. uv looks for packages for every Python that a project
    names, also for those it never runs with, and finds none for the older ones. One that rules out ours stays as it is."""
    text = project.read("pyproject.toml")
    try:
        about = tomllib.loads(text)["project"]
        wanted = about.get("requires-python", "")
        if "requires-python" in about.get("dynamic", []) or not all(map(with_ours, filter(None, wanted.split(",")))):
            return
        at = re.search(r"^\[project\][^\n]*\n", text, re.MULTILINE).end()
        line = f'requires-python = "{starters.PYTHON}"'
        changed = text[:at] + (re.sub(r"^requires-python\s*=\s*([\"'])[^\"'\n]*\1", line, text[at:], count=1, flags=re.MULTILINE) if wanted else f"{line}\n{text[at:]}")
        if tomllib.loads(changed)["project"] != about | {"requires-python": starters.PYTHON}:
            return
    except (tomllib.TOMLDecodeError, KeyError, TypeError, AttributeError):  # written in another way; loading says what is missing
        return
    project.write("pyproject.toml", changed)


def with_ours(clause: str) -> bool:
    """Whether one part of `requires-python` lets Python 3.12 in, and may be replaced."""
    said = re.fullmatch(r"\s*(>=|>|<|<=|~=)\s*(\d+)(?:\.(\d+))?[\d.]*\s*", clause)
    if said is None:
        return False
    version = (int(said[2]), int(said[3] or 0))
    return version > (3, 12) if said[1][0] == "<" else version <= (3, 12) if said[1] == ">=" else version < (3, 12)


def recognise(project: Project) -> tuple[str, str, list[str], bool]:
    """(framework, entry, environment variables, whether it found them) as far as the code shows them. A guess, which loading then proves or not."""
    trees = {}
    for one in files.listing(project.root):
        path = one["path"]
        module = path.removesuffix(".py").replace("/", ".")
        if path.endswith(".py") and re.fullmatch(r"\w+(\.\w+)*", module) and not re.search(r"(^|\.)(tests?|test_\w+|conftest|setup)(\.|$)", module):
            try:
                trees[module.removesuffix(".__init__")] = ast.parse(project.read(path))
            except (SyntaxError, ValueError, FileProblem):
                continue
    best = (0, "python", "agent:run")
    if served := of_server(project, trees):
        return "langgraph", served, variables(trees.values()), True
    own = {module.split(".")[0] for module in trees}  # a folder `agents` of the project is not the package of that name
    for module, tree in trees.items():
        imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        for key, kind in kinds.KINDS.items():
            made = tuple(
                name for package, names in kind.made_by.items()
                if package.split(".")[0] not in own and any(i == package or i.startswith(f"{package}.") for i in imported) for name in names
            )
            if not made:
                continue
            sure, name = entry_in(tree, made)
            sure = sure * 10 - module.count(".")
            if name and sure > best[0]:
                best = (sure, key, f"{module}:{name}")
    if best[1] == "python":
        found = next((m for m, t in trees.items() for n in t.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "run"), None)
        best = (0, "python", f"{found}:run" if found else best[2])
        return *best[1:], variables(trees.values()), found is not None
    return *best[1:], variables(trees.values()), True


def of_server(project: Project, trees: dict[str, ast.Module]) -> str | None:
    """The first graph that `langgraph.json` names, for LangGraph's own server."""
    try:
        graphs = json.loads(project.read("langgraph.json") or "{}").get("graphs")
        first = next(iter(graphs.values()))
        path, _, name = (first["path"] if isinstance(first, dict) else first).rpartition(":")
    except (ValueError, AttributeError, KeyError, TypeError, StopIteration, FileProblem):
        return None
    module = path.removeprefix("./").removesuffix(".py").replace("/", ".").removesuffix(".__init__")
    if module not in trees or not name.isidentifier():
        return None
    for node in trees[module].body:  # the graph before it is compiled can also be changed on the picture
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == name and called(node.value) == "compile" and not stops(node.value):
            before = getattr(node.value.func.value, "id", "") if isinstance(node.value.func, ast.Attribute) else ""
            if any(isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == before and called(n.value) == "StateGraph" for n in trees[module].body):
                return f"{module}:{before}"
    return f"{module}:{name}"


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


def entry_in(tree: ast.Module, made: tuple[str, ...]) -> tuple[int, str]:
    """How sure it is, and the name: a variable of the file, a function that makes it, or anything that does."""
    variables_ = [n.targets[0].id for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and makes(n.value, made)]
    if variables_:
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and called(node.value) == "compile" and stops(node.value):
                return 3, node.targets[0].id
        return 4 if "root_agent" in variables_ else 3, "root_agent" if "root_agent" in variables_ else variables_[-1]
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and any(called(n) in made for n in ast.walk(node)):
            return 2 if len(node.args.args) == len(node.args.defaults) else 1, node.name
    for node in tree.body:  # a class with a method that makes it, such as the projects of CrewAI
        if isinstance(node, ast.ClassDef) and any(called(n) in made for n in ast.walk(node)) and not only_a_base(node):
            return 1, node.name
    rest = [n for n in tree.body if not (isinstance(n, ast.ClassDef) and only_a_base(n))]
    return (1, "build") if any(called(n) in made for one in rest for n in ast.walk(one)) else (0, "")


def variables(trees) -> list[str]:
    """The keys the code cannot do without."""
    found = {}
    usual = {about["class"]: starters.FIRST_MODELS[name][1] for name, about in starters.PROVIDERS.items() if about and starters.FIRST_MODELS[name][1]}
    for node in (n for tree in trees for n in ast.walk(tree)):
        if isinstance(node, ast.Subscript) and ast.unparse(node.value).endswith("environ"):
            found[text_in(node.slice)] = True
        elif isinstance(node, ast.Call) and ast.unparse(node.func).endswith(("environ.get", "getenv")) and len(node.args) == 1:
            if SECRET.search(text_in(node.args[0]) or ""):
                found[text_in(node.args[0])] = True
        elif called(node) in usual and option(node, "api_key") is None and option(node, "base_url") is None:
            found[usual[called(node)]] = True
    return [name for name in found if name and allowed_variable(name)][:20]
