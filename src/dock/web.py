"""What `serve` in agent.yaml says about the web server of an agent, and a command to suggest where the code makes it plain."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from dock import frontend
from dock.config import allowed_variable, words
from dock.files import leads_out, made_by_tool

MADE = re.compile(r"^(\w+)\s*=\s*(FastAPI|Flask)\(", re.MULTILINE)
STREAMLIT = re.compile(r"^(?:import streamlit\b|from streamlit\b)", re.MULTILINE)
MAIN = ("streamlit_app.py", "app.py", "main.py")  # its first page, when several files use it


@dataclass(frozen=True)
class Serve:
    command: tuple[str, ...] = ()  # `{port}` in a word becomes the port
    port_variable: str = "PORT"  # which gets the port too
    folder: str | None = None  # instead of a command: pages that are only files
    pages: frontend.Pages | None = None  # a second program beside it, which has the pages

    def written(self) -> str:
        if self.folder:
            return f"{self.folder}/"
        return " ".join(f'"{word}"' if " " in word else word for word in self.command)


def read(value) -> Serve | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"command", "port_variable", "folder", "pages"}:
        raise ValueError("serve in agent.yaml takes command, port_variable and pages, or folder")
    if "folder" in value:
        folder = value["folder"]
        if len(value) > 1 or not isinstance(folder, str) or not re.fullmatch(r"[\w-][\w.-]*(/[\w-][\w.-]*)*", folder):
            raise ValueError("folder of serve in agent.yaml is a folder of the agent with an index.html, such as: ui")
        return Serve(folder=folder)
    command, variable = value.get("command"), value.get("port_variable", "PORT")
    if isinstance(command, str):
        command = words(command)
    if not isinstance(command, list) or not command or not all(isinstance(word, str) and word and "\0" not in word for word in command):
        raise ValueError("serve needs a command in agent.yaml, such as: python manage.py runserver 127.0.0.1:{port}")
    if not isinstance(variable, str) or not allowed_variable(variable):
        raise ValueError("port_variable of serve in agent.yaml must be the name of a variable")
    return Serve(tuple(command), variable, pages=frontend.read(value.get("pages")))


def suggest(directory: Path) -> str | None:
    """Django, FastAPI, Flask, Streamlit or a start script of Node, when the files say so."""
    if (directory / "manage.py").is_file():
        return "python manage.py runserver 127.0.0.1:{port} --noreload"
    seen, pages = 0, []
    for root, folders, names in os.walk(directory):
        deep = len(Path(root).relative_to(directory).parts)
        folders[:] = sorted(f for f in folders if deep < 2 and f[0] != "." and f not in ("node_modules", "tests", "venv") and not made_by_tool(os.path.join(root, f))
                            and not leads_out(os.path.join(root, f)))
        for name in sorted(names):
            path = os.path.join(root, name)
            if not name.endswith(".py") or leads_out(path) or (seen := seen + 1) > 300:
                continue
            try:
                with open(path, encoding="utf-8", errors="replace") as opened:
                    text = opened.read(200_000)
            except OSError:
                continue
            found = MADE.search(text)
            if STREAMLIT.search(text):
                pages.append(Path(path).relative_to(directory).as_posix())
            if found:
                module = ".".join(Path(path).relative_to(directory).with_suffix("").parts)
                if found[2] == "Flask":
                    return f"flask --app {module}:{found[1]} run --host 127.0.0.1 --port {{port}}"
                return f"uvicorn {module}:{found[1]} --host 127.0.0.1 --port {{port}}"
    if first := next((page for name in MAIN for page in pages if page.rsplit("/", 1)[-1] == name), pages[0] if len(pages) == 1 else None):
        page = f'"{first}"' if " " in first else first
        return f"streamlit run {page} --server.port {{port}} --server.address 127.0.0.1 --server.headless true --browser.gatherUsageStats false"
    try:
        if "start" in json.loads((directory / "package.json").read_text(encoding="utf-8")).get("scripts", {}):
            return "npm start"
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    # With a package.json it still has to be built.
    return "ui/" if (directory / "ui/index.html").is_file() and not (directory / "ui/package.json").exists() else None
