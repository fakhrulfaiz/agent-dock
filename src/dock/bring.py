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

from dock import files, kinds, linked, notebooks, parts, starters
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
        made = starters.project(agent_id, [line.replace('"', "'") for line in listed], python_of(project, python_of_poetry(text) if poetry is not None else ""))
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


def python_of(project: Project, wanted: str = "") -> str:
    """The `requires-python` of a project from elsewhere: the one Python that it names, otherwise 3.12, for which older packages are made too.
    uv looks for packages for every Python that a project lets in, and may take the newest. `wanted`: what it says itself, which stays when it rules out 3.12."""
    if not all(map(with_ours, filter(None, wanted.split(",")))):
        return wanted
    named = project.read(files.NAMED_PYTHON)
    said = re.match(r"\s*(?:cpython@?)?3\.(\d+)", named or "")
    minor = int(said[1]) if said else 0
    if named is not None and minor < 12:
        project.write(files.NAMED_PYTHON, "3.12\n")
    minor = max(minor, 12)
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


def with_ours(clause: str) -> bool:
    """Whether one part of `requires-python` lets Python 3.12 in, and may be replaced."""
    said = re.fullmatch(r"\s*(>=|>|<|<=|~=)\s*(\d+)(?:\.(\d+))?[\d.]*\s*", clause)
    if said is None:
        return False
    version = (int(said[2]), int(said[3] or 0))
    return version > (3, 12) if said[1][0] == "<" else version <= (3, 12) if said[1] == ">=" else version < (3, 12)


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

    def candidates(module: str, tree: ast.Module):
        imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        for key, kind in kinds.KINDS.items():
            made = tuple(
                name for package, names in kind.made_by.items()
                if package.split(".")[0] not in own and any(i == package or i.startswith(f"{package}.") for i in imported) for name in names
            )
            for sure, name in entries_in(tree, made) if made else ():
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
        if (both := parts.together(found, uses, trees)) and both.takes and len(both.uses) > len(best.uses) + 1 and project.read(f"{TEAM}.py") is None:
            module, name = both.place
            project.new[f"{TEAM}.py"] = TEAM_CODE.format(module=module, name=name, run="async def" if both.waits else "def", wait="await " if both.waits else "")
            return "python", f"{TEAM}:run", env, True
        return best.kind, compiled(trees, best), env, True
    run = next((m for m, t in trees.items() for n in t.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "run"), None)
    return "python", f"{run}:run" if run else "agent:run", env, run is not None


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
