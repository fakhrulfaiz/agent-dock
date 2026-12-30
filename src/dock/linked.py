"""An agent whose code stays in a folder of the person. See docs/design/linked.md.

Its own folder, among the agents, has what is ours: agent.yaml, the tests, and what its packages are installed from. `dock.files` finds each file where it is.
"""

from __future__ import annotations

import json
import re
import shutil
import tomllib
from pathlib import Path

from dock import files, starters, system
from dock.files import FileProblem
from dock.kinds import Kind

PROJECT = "pyproject.toml"


def link(home: Path, code: Path) -> None:
    (home / files.LINK).write_text(str(code), encoding="utf-8")


def derive(home: Path, kind: Kind) -> None:
    """Writes what the packages are installed from, when the folder has other ones than before. Nothing is written into the folder itself."""
    from dock import bring
    from dock.edit import Project

    project = Project(files.code_of(home))
    text = project.read(PROJECT)
    if text is None or bring.of_poetry(text) is not None or bring.only_tools(text):
        bring.packages(project, "agent", kind.packages, least=kind.least)
        made = project.new[PROJECT]
    else:
        try:
            about = tomllib.loads(text)["project"]
            name, wanted, have = about["name"], about.get("requires-python", ""), {bring.package_name(one) for one in about.get("dependencies", [])}
        except (tomllib.TOMLDecodeError, KeyError, TypeError, AttributeError):
            raise FileProblem(f"{PROJECT} in {project.root} has no [project] with a name", 422) from None
        # uv reads their list itself, and puts neither a lock file nor an installed copy into their folder.
        made = starters.project("dock-packages", [name, *(bring.ranged(one, kind.least) for one in kind.packages if bring.package_name(one) not in have)], bring.python_of(project, wanted))
        made += f"\n[tool.uv.sources]\n{json.dumps(name)} = {{ path = {json.dumps(str(project.root))}, package = false }}\n"
    if kind.least:
        made = re.sub(r"^\[tool\.uv\]\n", lambda found: f"{found[0]}constraint-dependencies = {json.dumps(list(kind.least))}\n", made, count=1, flags=re.MULTILINE)
    file = home / PROJECT
    if not file.is_file() or file.read_text(encoding="utf-8") != made:
        file.write_bytes(files.encode(made))


def gather(home: Path, target: Path, ignore) -> None:
    """All of its files in one folder: those of the person, and ours over them."""
    code = files.code_of(home)
    shutil.copytree(code, target, symlinks=True, ignore=ignore, dirs_exist_ok=True)
    if code != home:
        for name in files.OURS:
            if (target / name).is_dir():
                shutil.rmtree(target / name)
            else:
                (target / name).unlink(missing_ok=True)
            if (home / name).is_dir():
                shutil.copytree(home / name, target / name, symlinks=True, ignore=ignore)
            elif (home / name).is_file():
                shutil.copyfile(home / name, target / name, follow_symlinks=False)


def whole(home: Path, target: Path, ignore) -> None:
    """The same as an agent with files of its own: its project names the packages that its kind needs too."""
    from dock import bring
    from dock.agents import load_agent
    from dock.edit import Project

    if not files.code_of(home).is_dir():
        raise FileProblem(files.GONE.format(files.code_of(home)), 404)
    gather(home, target, ignore)
    if files.code_of(home) == home:
        return
    project, agent = Project(target), load_agent(home.parent, home.name)
    if agent and not agent.problem and agent.kind.packages:
        bring.packages(project, home.name, agent.kind.packages)
        bring.at_least(project, agent.kind.least)
    for path, text in project.new.items():
        (target / path).write_bytes(files.encode(text))


def copy_in(home: Path, ignore, state_dir: Path) -> None:
    """Makes the agent one with files of its own. The folder of the person stays as it is, and is not used any more."""
    partial = state_dir / f"{home.name}.copying"
    system.retry(shutil.rmtree, partial, True)
    try:
        whole(home, partial, ignore)
        for name in (PROJECT, "uv.lock"):  # made for the link
            (home / name).unlink(missing_ok=True)
        for one in partial.iterdir():
            if one.name not in files.OURS:
                shutil.move(one, home / one.name)
        (home / files.LINK).unlink()  # last: until here it is the linked one
    finally:
        shutil.rmtree(partial, ignore_errors=True)
