"""How agents are made, for whoever writes them: our own skills, and the official documentation of the frameworks."""

from __future__ import annotations

import ast
import os
import re
import shutil
import time
import tomllib
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import httpx
import yaml

from dock import files
from dock.files import FileProblem
from dock.kinds import KINDS

SKILLS = Path(__file__).parent / "skills"
MAX_PAGE = 4 * 1024 * 1024
PART = 20_000  # characters of a page at once
KEEP = 3600  # seconds a list of pages stays known
LINK = re.compile(r"^\s*[-*]\s*\[([^\]]+)\]\((https://[^)\s]+)\)(?::\s*(.*))?", re.MULTILINE)
CONTEXT7 = "https://context7.com/api/v3/search"
known: dict[str, tuple[float, list[dict]]] = {}


REFERENCES = SKILLS / "agent-dock" / "references"
BUILT_IN = [
    "Chat page, JSON (/invoke), AG-UI, A2A",
    "Harness CLI (Get as CLI): @file & pictures, /undo, /limit, /price, /parts, /allow, /jobs, /runs, custom look, ACP",
    "Custom CLI /<name> commands via skills/<name>/SKILL.md (prompt) or harness.yaml commands: / commands.py / cli/commands.py (shell/Python, 0 LLM tokens)",
    "Model & embeddings swap (including hardcoded provider URLs and custom OpenAI-compatible providers)",
    "LangGraph persistent SQLite runtime.store + Data -> Memory",
    "Built-in model prices",
]


def topics() -> dict[str, str]:
    """On-demand topic guides under skills/agent-dock/references/, with their first heading."""
    if not REFERENCES.is_dir():
        return {}
    found = {}
    for file in sorted(REFERENCES.glob("*.md")):
        first = next((line.lstrip("# ").strip() for line in file.read_text(encoding="utf-8").splitlines() if line.strip()), file.stem)
        found[file.stem] = first
    return found


def reference(topic: str) -> str:
    file = REFERENCES / f"{topic}.md"
    if not re.fullmatch(r"[a-z0-9-]+", topic) or not file.is_file():
        raise FileProblem(f"There is no topic guide '{topic}'. Choose one of {', '.join(topics())}")
    return file.read_text(encoding="utf-8").strip()


def guide(framework: str | None = None, topic: str | None = None) -> str:
    """The skills as one text: a single topic reference, or the general skill plus the framework (or all)."""
    if topic:
        return reference(topic)
    if framework is not None and not (SKILLS / f"agent-dock-{framework}").is_dir():
        raise FileProblem(f"There is no guide for '{framework}'. Choose one of {', '.join(frameworks())}")
    return "\n\n".join(map(skill, ["", *([framework] if framework else frameworks())]))


def skill(framework: str) -> str:
    """The text of one skill, without its header. `""`: the general one."""
    folder = f"agent-dock-{framework}" if framework else "agent-dock"
    return (SKILLS / folder / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)[2].strip()


def every(used: list[str] | None = None) -> list[dict]:
    """All skills for the page. `used`: the frameworks of an agent, whose skills a coding agent gets for it, with the general one."""
    found = []
    for key in ("", *frameworks()):
        head = (SKILLS / (f"agent-dock-{key}" if key else "agent-dock") / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)[1]
        found.append({"id": key, "title": KINDS[key].name if key else "Agents for Agent dock", "about": yaml.safe_load(head)["description"], "text": skill(key),
                      "used": used is not None and (not key or key in used)})
    return sorted(found, key=lambda one: not one["used"])


def used_by(directory: Path, declared: str) -> list[str]:
    """The frameworks an agent really uses, as its imports show, else its packages. agent.yaml may say another, and a wrapper uses two."""
    paths = [one["path"] for one in files.listing(directory)]
    own = {path.split("/")[0].removesuffix(".py") for path in paths}  # a folder `agents` of the agent is not the package of that name
    imported: set[str] = set()
    for path in paths:
        if not path.endswith(".py") or re.search(r"(^|/)(tests?/|test_|conftest\.py)", path):
            continue
        try:
            tree = ast.parse(files.read(directory, path)["text"])
        except (SyntaxError, ValueError, RecursionError, FileProblem):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and not node.level:
                imported.add(node.module or "")
            elif isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
    found = [key for key in frameworks() if any(
        package.split(".")[0] not in own and any(name == package or name.startswith(f"{package}.") for name in imported) for package in KINDS[key].made_by)]
    if not found:
        try:
            listed = tomllib.loads(files.read(directory, "pyproject.toml")["text"])["project"]["dependencies"]
            names = {re.split(r"[^A-Za-z0-9_.-]", one.strip(), maxsplit=1)[0].lower().replace("_", "-") for one in listed}
        except (FileProblem, tomllib.TOMLDecodeError, KeyError, TypeError, AttributeError):
            names = set()
        found = [key for key in frameworks() if ("google-adk" if key == "adk" else key) in names]
    if declared in frameworks() and (not found or declared in ("python", "program")):
        found = [declared, *(one for one in found if one != declared)]
    return found


def frameworks() -> list[str]:
    return [key for key in KINDS if (SKILLS / f"agent-dock-{key}").is_dir()]


def install(folder: Path) -> list[Path]:
    """Copies the skills (and their references/) to where a coding agent looks for them. Only ours are replaced."""
    placed = []
    for entry in sorted(SKILLS.iterdir()):
        if not entry.is_dir():
            continue
        dest = folder / entry.name
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(entry / "SKILL.md", dest / "SKILL.md")
        refs = entry / "references"
        if refs.is_dir():
            (dest / "references").mkdir(exist_ok=True)
            for ref in sorted(refs.glob("*.md")):
                shutil.copyfile(ref, dest / "references" / ref.name)
        placed.append(dest)
    return placed


def sources() -> dict[str, str]:
    """The lists of pages that can be searched, by name: those of the frameworks, and those of the person in DOCK_DOCS."""
    found = {key: kind.docs for key, kind in KINDS.items() if kind.docs}
    for one in filter(None, map(str.strip, os.environ.get("DOCK_DOCS", "").split(","))):
        name, _, address = one.partition("=")
        if not re.fullmatch(r"[\w.-]+", name.strip()) or urlsplit(address.strip()).scheme != "https" or not urlsplit(address.strip()).netloc:
            raise FileProblem("DOCK_DOCS must look like name=https://example.com/llms.txt, with a comma between several")
        found[name.strip()] = address.strip()
    return found


def index_of(source: str) -> str:
    found = sources()
    if source not in found:
        raise FileProblem(f"There is no documentation to read for '{source}'. Choose one of {', '.join(found)}")
    return found[source]


def context7_on() -> bool:
    return os.environ.get("DOCK_CONTEXT7") == "1"


async def context7(library: str, question: str) -> str:
    """Asks Context7, which gets the question itself. Only when the person turned it on."""
    if not context7_on():
        raise FileProblem("Context7 is off, as it gets what you ask. Start agent-dock with DOCK_CONTEXT7=1 to use it", 403)
    key = os.environ.get("CONTEXT7_API_KEY")
    wanted = urlencode({"library": library, "query": question, "type": "txt"})
    return await fetch(f"{CONTEXT7}?{wanted}", {"Authorization": f"Bearer {key}"} if key else {}, "Context7")


async def fetch(address: str, headers: dict | None = None, name: str = "The documentation") -> str:
    """One page. Only its address leaves this computer."""
    try:
        async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "agent-dock", **(headers or {})}) as http, http.stream("GET", address) as response:
            if response.status_code != 200:
                raise FileProblem(f"{name} answered {response.status_code}" + (f" for {address}" if headers is None else ""), 502)
            data = b""
            async for part in response.aiter_bytes():
                data += part
                if len(data) > MAX_PAGE:
                    raise FileProblem("This page is too large", 502)
    except httpx.HTTPError as error:
        raise FileProblem(f"{name} could not be reached", 502) from error
    return data.decode("utf-8", "replace")


async def pages(framework: str) -> list[dict]:
    address = index_of(framework)
    if address in known and time.monotonic() - known[address][0] < KEEP:
        return known[address][1]
    found, deeper = {}, [address]
    while deeper and len(found) < 5000:
        for title, link, about in LINK.findall(await fetch(deeper.pop())):
            if link.startswith(address.removesuffix(".txt") + "/") and link.endswith(".txt"):
                deeper.append(link)  # a long list is split into several
            elif urlsplit(link).netloc == urlsplit(address).netloc and link.endswith((".md", ".txt")):
                found.setdefault(link, {"title": title, "page": link, "about": about[:200]})
    known[address] = (time.monotonic(), list(found.values()))
    return known[address][1]


async def search(framework: str, words: str) -> list[dict]:
    """The pages that fit best. The words are compared here, and not sent anywhere."""
    wanted = [w for w in re.findall(r"\w+", words.lower()) if len(w) > 1]

    def fits(page: dict) -> int:
        return sum(4 * (w in page["title"].lower()) + 2 * (w in page["page"].lower()) + (w in page["about"].lower()) for w in wanted) * 2 + (f"/{framework}/" in page["page"])

    ranked = sorted(((fits(page), page) for page in await pages(framework)), key=lambda one: -one[0])
    return [page for score, page in ranked[:10] if score > 1]


async def read(framework: str, page: str, start: int = 0) -> dict:
    address, asked = urlsplit(index_of(framework)), urlsplit(page)
    if (asked.scheme, asked.netloc) != ("https", address.netloc):
        raise FileProblem(f"Only pages of {address.netloc} can be read. Search for one first")
    text = await fetch(page)
    start = max(0, start)
    more = {"next": start + PART} if start + PART < len(text) else {}
    return {"text": text[start:start + PART], **more}
