"""What a project is, in a few lines for the coding agent that repairs it: which agents it has, what starts it, and which data its code names that is not there.

Only read from its files, for any framework. It is where to look first, not the truth.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from dock.edit import Project
from dock.files import SKIPPED

STARTS = re.compile(r"^\s*(?:CMD|ENTRYPOINT)\b.*$|^\s*command:\s*\S.*$|^(?:web|worker|api):\s*\S.*$", re.MULTILINE)
STARTERS = ("Dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yaml", "compose.yml", "Procfile", "langgraph.json")
READ = ("README.md", "README.rst", "README", "AGENTS.md", "CLAUDE.md", ".env.example", "Makefile")
DATA = re.compile(r"""["'/]([\w.-]+\.(?:db|sqlite3?|duckdb|parquet|pkl|pickle|joblib|faiss|onnx|gguf|safetensors))["']""")
MOST = 8
MOST_FILES = 40


def of(root: Path, entry: str, chosen: bool) -> str:
    """`chosen`: a person picked the entry, so it is not a guess."""
    from dock.bring import choices, trees_of  # which know all frameworks
    from dock.parts import Uses

    lines = []
    found, trees = [], {}
    try:
        found, trees = choices(Project(root), entry)["agents"], trees_of(Project(root))
    except Exception:  # code that cannot be read is what has to be repaired
        pass
    mains = [one for one in found if one["uses"] or one["runs_in"]]
    for one in mains[:MOST]:
        about = [f"has {len(one['uses'])} others work for it"] if one["uses"] else []
        if one["runs_in"]:
            about.append(f"{'the web app' if one['web'] else 'brought in by'} {', '.join(one['runs_in'][:3])}")
        lines.append(f"- An agent that leads: {one['entry']} ({'; '.join(about)})")
    # What belongs together, so that nobody has to search all files for it.
    real = [one["entry"] for one in mains if one["web"]][:1] if not chosen else []
    for one in dict.fromkeys((*real, entry)):
        module = one.partition(":")[0]
        if module in trees and (near := sorted(Uses(trees).behind(module) - {module})):
            files = [f"{name.replace('.', '/')}{'.py' if (root / (name.replace('.', '/') + '.py')).is_file() else '/__init__.py'}" for name in near]
            more = f" and {len(files) - MOST_FILES} more" if len(files) > MOST_FILES else ""
            lines.append(f"- Files that {one} uses, also through others: {', '.join(files[:MOST_FILES])}{more}")
    if len(found) > len(mains):
        lines.append(f"- {len(found) - len(mains)} other agents in the code")
    here = {name: root / name for name in (*STARTERS, *READ) if (root / name).is_file() and not (root / name).is_symlink()}
    for name in STARTERS:
        if name in here:
            says = [line.strip()[:200] for line in STARTS.findall(here[name].read_text(encoding="utf-8", errors="replace")[:50_000])]
            lines.append(f"- {name}{': ' + ' | '.join(says[:4]) if says else ''}")
    if papers := [name for name in READ if name in here]:
        lines.append(f"- To read: {', '.join(papers)}")
    if gone := missing_data(root):
        lines.append(f"- Data that its code names and that is not there: {', '.join(gone)}")
    said = "The person chose this entry, so keep it" if chosen else "agent-dock guessed this entry from the code"
    return "\n".join([f"The project, as far as agent-dock can read it without running it. The entry now is {entry or 'not known'}. {said}.", *lines])


def missing_data(root: Path) -> list[str]:
    named, there = {}, set()
    for here, folders, names in os.walk(root):
        folders[:] = [f for f in folders if not f.startswith(".") and f not in SKIPPED and f not in ("test", "tests", "venv")]
        there.update(names)
        for name in names:
            path = os.path.join(here, name)
            if name.endswith((".py", ".js", ".ts", ".go", ".yaml", ".toml")) and not os.path.islink(path) and os.path.getsize(path) < 500_000:
                for one in DATA.findall(Path(path).read_text(encoding="utf-8", errors="replace")):
                    named.setdefault(one)
    return [one for one in named if one not in there][:MOST]
