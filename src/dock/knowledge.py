"""How agents are made, for whoever writes them: our own skills, and the official documentation of the frameworks."""

from __future__ import annotations

import os
import re
import shutil
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import httpx

from dock.files import FileProblem
from dock.kinds import KINDS

SKILLS = Path(__file__).parent / "skills"
MAX_PAGE = 4 * 1024 * 1024
PART = 20_000  # characters of a page at once
KEEP = 3600  # seconds a list of pages stays known
LINK = re.compile(r"^\s*[-*]\s*\[([^\]]+)\]\((https://[^)\s]+)\)(?::\s*(.*))?", re.MULTILINE)
CONTEXT7 = "https://context7.com/api/v3/search"
known: dict[str, tuple[float, list[dict]]] = {}


def guide(framework: str | None = None) -> str:
    """The skills as one text: the general one, then that of the framework, else of all."""
    if framework is not None and not (SKILLS / f"agent-dock-{framework}").is_dir():
        raise FileProblem(f"There is no guide for '{framework}'. Choose one of {', '.join(frameworks())}")
    parts = ["agent-dock", *(f"agent-dock-{one}" for one in ([framework] if framework else frameworks()))]
    return "\n\n".join((SKILLS / part / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)[2].strip() for part in parts)


def frameworks() -> list[str]:
    return [key for key in KINDS if (SKILLS / f"agent-dock-{key}").is_dir()]


def install(folder: Path) -> list[Path]:
    """Copies the skills to where a coding agent looks for them. Only ours are replaced."""
    placed = []
    for skill in sorted(SKILLS.iterdir()):
        (folder / skill.name).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(skill / "SKILL.md", folder / skill.name / "SKILL.md")
        placed.append(folder / skill.name)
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
