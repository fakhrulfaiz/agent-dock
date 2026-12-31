"""The code of an agent from a Git address: fetched to look at, and only put among the agents when a person says so.

Nothing of it is run or installed here. Git gets the code of one commit, without its hooks, links and other repositories.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import secrets
import shutil
import stat
import tempfile
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

import yaml

from dock import files, frontend, keys, newer, routes, starters, system, web
from dock.variables import EXAMPLES
from dock.agents import Agent, load_agent
from dock.bring import bring, may_need, recognise
from dock.config import base_env
from dock.edit import Project
from dock.files import FileProblem

log = logging.getLogger("dock")

TIMEOUT = 180  # seconds to fetch it
LARGEST = 300 * 1024 * 1024
KEPT = 6  # repositories that somebody looks at
MOST = 200  # folders that are offered
SIGNS = {"agent.yaml", "pyproject.toml", "requirements.txt", "langgraph.json", "go.mod", "package.json", "Cargo.toml"}
MOST_LOOKED_INTO = 30
HERE = {"127.0.0.1", "localhost", "::1"}
TRY = "agent"  # the id it has while a person looks at it


@dataclass(frozen=True)
class Address:
    url: str
    ref: str = ""  # a branch, tag or commit; the usual branch when nothing is said
    folder: str = ""


@dataclass
class Looked:
    address: Address
    place: Path  # `code` is the repository, `seen/agent` what would become the agent
    commit: str
    folder: str = ""

    @property
    def origin(self) -> newer.Origin:
        return newer.Origin(self.address.url, self.commit, self.folder, self.address.ref)


def read(text) -> Address:
    """An address as a person copies it from the browser, also of a folder in it. `#name` after it is a branch, tag or commit."""
    wrong = FileProblem("Write the https address of a Git repository, such as https://github.com/someone/agents")
    if not isinstance(text, str) or not text.strip() or len(text) > 1000 or not text.isprintable():
        raise wrong
    text = text.strip()
    if re.match(r"[\w-]+(\.[\w-]+)+/", text):
        text = f"https://{text}"
    try:
        parts = urlsplit(text)
        host, _ = parts.hostname, parts.port
    except ValueError:
        raise wrong from None
    if parts.username is not None or parts.password is not None:
        raise FileProblem("Leave the name and password out of the address. Git uses the sign-in it already has on this computer")
    if not host or parts.query or not (parts.scheme == "https" or parts.scheme == "http" and host in HERE):
        raise wrong
    path, ref, folder = parts.path.rstrip("/"), unquote(parts.fragment), ""
    if found := re.fullmatch(r"(/.+?)(?:/-)?/(?:tree|src|blob)/([^/]+)(?:/(.+))?", path):  # GitHub, GitLab, Bitbucket and others
        path, ref, folder = found[1], ref or unquote(found[2]), unquote(found[3] or "")
    if path.strip("/") == "" or (ref and not re.fullmatch(r"[\w.][\w./+-]*", ref)):
        raise wrong
    return Address(f"{parts.scheme}://{parts.netloc}{path}", ref, folder)


class Repositories:
    def __init__(self, place: Path) -> None:
        self.place = place  # only for this
        self.looked: dict[str, Looked] = {}
        clear(self.place)  # nobody knows any more what was looked at

    async def look(self, address, known, folder) -> dict:
        """What would become an agent. Gets the repository, unless it is `known`."""
        if known:
            token, one = known, self.of(known)
        else:
            token, one = await self._get(read(address))
        if folder is not None and not isinstance(folder, str):
            raise FileProblem("The folder must be text")
        return {"looked": token, "address": one.address.url, "commit": one.commit, **await asyncio.to_thread(self._see, one, folder)}

    def of(self, token) -> Looked:
        if not isinstance(token, str) or token not in self.looked:
            raise FileProblem("Look at the repository again, as this one is no longer kept", 404)
        return self.looked[token]

    def file(self, token: str, path: str) -> dict:
        return files.read(self.of(token).place / "seen" / TRY, path)

    def make(self, token, folder: Path, agent_id: str, name: str, pages: str | None = None) -> None:
        """Fills the folder of the new agent. `pages`: the folder with those of its web app, which come along."""
        one = self.of(token)
        if not (one.place / "seen" / TRY).is_dir():
            raise FileProblem("Choose the folder with the agent first")
        source, notebook = source_of(one.place / "code", one.folder)
        bring(source, folder, agent_id, name, notebook)
        about = folder / "agent.yaml"
        about.write_bytes(one.origin.line.encode() + about.read_bytes())
        if pages:
            self.add_pages(one, folder, pages)

    def add_pages(self, one: Looked, agent: Path, folder: str) -> None:
        """Copies the pages beside the agent's code, and says in agent.yaml how both are started."""
        code = one.place / "code"
        source = inside(code, folder)
        if folder not in pages_beside(code, one.folder, folders_in(code)):
            raise FileProblem(f"There are no pages that go with this agent in '{folder[:200]}'")
        about = files.read(agent, "agent.yaml")["text"]
        serve = (yaml.safe_load(about) or {}).get("serve")
        serve = serve if isinstance(serve, dict) and "command" in serve else {"command": web.suggest(agent)}
        if not serve["command"] or str(serve["command"]).endswith("/"):
            raise FileProblem("agent-dock does not know how to start the server that these pages ask. Give its command under Web app first")
        name = source.name if not (agent / source.name).exists() and frontend.FOLDER.fullmatch(source.name) else "web-pages"
        said = frontend.describe(source, name, [each["path"] for each in routes.of(agent)["api"]], [source / ".env.example", *(code / example for example in EXAMPLES)])
        text = starters.with_setting(about, "serve", serve | {"pages": said})
        frontend.copy(source, agent / name)
        try:
            (agent / "agent.yaml").write_bytes(files.encode(text))
        except BaseException:
            shutil.rmtree(agent / name, ignore_errors=True)
            raise

    async def pages_for(self, agent: Agent) -> tuple[Looked, list[str]]:
        """The pages in the repository that an agent came from, at the same commit."""
        origin = newer.origin_of(agent)
        if origin is None or not origin.folder:
            return None, []
        one = next((each for each in self.looked.values() if each.commit == origin.commit and each.address.url == origin.address), None)
        if one is None:
            one = (await self._get(Address(origin.address, origin.commit)))[1]
        one = replace(one, folder=origin.folder)
        code = one.place / "code"
        return one, await asyncio.to_thread(lambda: pages_beside(code, origin.folder, folders_in(code)))

    async def newer(self, agent: Agent) -> tuple[newer.Origin, dict]:
        """What the branch it came from has now, and what changed since the commit it came from."""
        origin = newer.origin_of(agent)
        if origin is None:
            raise FileProblem("This agent did not come from a Git address, or its agent.yaml does not say from which commit")
        _, now = await self._get(read(f"{origin.address}#{origin.ref}" if origin.ref else origin.address))
        found = replace(origin, commit=now.commit)
        if now.commit == origin.commit:
            return found, {"commit": now.commit, "newer": False, "changes": [], "others": []}
        try:
            _, then = await self._get(Address(origin.address, origin.commit))
        except FileProblem as problem:
            raise FileProblem(f"There is a newer commit, {now.commit[:12]}, but the one this agent came from cannot be fetched any more, so nothing can be compared. Bring it in again as another agent") from problem

        def compared() -> dict:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
                for one, name in ((then, "then"), (now, "now")):
                    (Path(scratch) / name).mkdir()
                    source, notebook = source_of(one.place / "code", origin.folder)
                    bring(source, Path(scratch) / name, agent.id, agent.name, notebook)
                return newer.compare(agent, Path(scratch) / "then", Path(scratch) / "now", found)

        return found, {"commit": now.commit, "newer": True, **await asyncio.to_thread(compared)}

    async def _get(self, address: Address) -> tuple[str, Looked]:
        git = shutil.which("git")
        if git is None:
            raise FileProblem("Git is not installed on the computer that agent-dock runs on", 422)
        token = secrets.token_urlsafe(16)
        place = self.place / token
        code = place / "code"
        code.mkdir(parents=True)
        try:
            # The settings of the person hold, so that their sign-in works. What could run something from the repository is off.
            command = [git, "-c", f"core.hooksPath={place / 'none'}", "-c", "core.symlinks=false", "-c", "core.askPass=", "-c", "credential.interactive=false",
                       "-c", "protocol.allow=never", "-c", f"protocol.{urlsplit(address.url).scheme}.allow=always"]
            await self._run(command + ["init", "-q"], code, address)
            await self._run(command + ["fetch", "-q", "--depth", "1", "--no-tags", "--no-recurse-submodules", "--", address.url, address.ref or "HEAD"], code, address)
            commit = (await self._run(command + ["rev-parse", "FETCH_HEAD"], code, address)).strip()
            await self._run(command + ["checkout", "-q", "--detach", "FETCH_HEAD"], code, address)
            await asyncio.to_thread(clear, code / ".git")
        except BaseException:
            await asyncio.to_thread(clear, place)
            raise
        self.looked[token] = one = Looked(address, place, commit)
        while len(self.looked) > KEPT:
            oldest = self.looked.pop(next(iter(self.looked)))
            await asyncio.to_thread(clear, oldest.place)
        return token, one

    async def _run(self, command: list[str], folder: Path, address: Address) -> str:
        heard: list[str] = []
        env = base_env() | {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_LFS_SKIP_SMUDGE": "1", "LC_ALL": "C"}
        process, group = await system.start(*command, heard=heard.append, cwd=folder, env=env, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE)
        reading = asyncio.create_task(process.stdout.read())
        try:
            async with asyncio.timeout(TIMEOUT):
                while not reading.done():
                    await asyncio.wait([reading], timeout=0.5)
                    if await asyncio.to_thread(size_of, folder) > LARGEST:
                        raise FileProblem(f"This repository is larger than {LARGEST // 1024 // 1024} MB")
                code = await process.wait()
        except TimeoutError:
            raise FileProblem(f"Getting the repository took longer than {TIMEOUT // 60} minutes", 504) from None
        finally:
            group.kill()
            await group.gone()
            reading.cancel()
        if code:
            said = "\n".join(heard)
            if address.ref and re.search(r"couldn't find remote ref|not our ref|no such remote ref", said):
                raise FileProblem(f"There is no branch, tag or commit '{address.ref}' at this address")
            raise FileProblem("This repository could not be opened. Check the address. For a private one, Git needs to be signed in on the computer that agent-dock runs on")
        return reading.result().decode()

    def _see(self, one: Looked, folder: str | None) -> dict:
        """Without a folder it is the only one that looks like an agent, or the person chooses."""
        code, seen = one.place / "code", one.place / "seen"
        folders, whole = folders_in(code), any((code / name).is_file() for name in SIGNS)
        loose = any(name.lower().endswith(".ipynb") and files.allowed(name) for name in os.listdir(code))  # a notebook beside the folders
        chosen = folder is not None or bool(one.address.folder)
        if folder is None:
            # A folder that only holds a notebook is offered, and taken by itself only when there is no other.
            usual = [f for f in folders if any((code / f / name).is_file() for name in SIGNS)] or folders
            if not whole and len(usual) > 1 and len(sure := with_agent(code, usual)) == 1:
                usual = sure  # such as `backend`, beside a `frontend`
            folder = one.address.folder or ("" if whole or len(usual) != 1 else usual[0])
        source, notebook = source_of(code, folder)
        folders += [folder] * (notebook is not None)
        shutil.rmtree(seen, ignore_errors=True)
        found = {"folder": folder, "folders": [*([""] if whole or loose or not folders else []), *folders], "files": [], "agent": None, "problem": None, "pages": pages_beside(code, folder, folders)}
        if not folder and folders and not whole and not (loose and chosen):
            return found | {"problem": "Choose the folder with the agent"}
        (seen / TRY).mkdir(parents=True)
        try:
            bring(source, seen / TRY, TRY, TRY, notebook)
        except FileProblem as problem:
            shutil.rmtree(seen, ignore_errors=True)
            if problem.more.get("folders"):
                prefix = f"{folder}/" if folder else ""
                candidates = [{"path": f"{prefix}{c['path']}", "hint": c["hint"]} for c in problem.more["folders"]]
                return found | {"folders": candidates, "problem": str(problem)}
            return found | {"problem": str(problem)}
        one.folder = folder
        agent = load_agent(seen, TRY)
        return found | {"files": files.listing(seen / TRY), "agent": about(agent) | {"may_need": may_need(source, agent.variables)}, "problem": agent.problem}


def about(agent: Agent) -> dict:
    """What a person wants to know before it is installed or run."""
    try:
        packages = tomllib.loads((agent.directory / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    except (OSError, ValueError, KeyError, TypeError):
        packages = []
    servers = [" ".join(server.command) for server in agent.mcp if server.command]
    return {
        "framework": agent.framework, "icon": agent.icon, "entry": agent.entry, "packages": [str(p) for p in packages] if isinstance(packages, list) else [],
        "env": [{"name": name, "set": bool(keys.value(agent.key_for(name)))} for name in agent.variables],
        "runs": [*filter(None, (agent.build, agent.command)), *servers],
    }


def source_of(root: Path, folder: str) -> tuple[Path, str | None]:
    """The folder of the agent, and the notebook when the address is of one."""
    if folder.lower().endswith(".ipynb") and not root.joinpath(*PurePosixPath(folder).parts).is_dir():
        above, _, name = folder.rpartition("/")
        source = inside(root, above)
        if name not in os.listdir(source):
            raise FileProblem(f"There is no notebook '{folder[:200]}' in this repository")
        return source, name
    return inside(root, folder), None


def inside(root: Path, folder: str) -> Path:
    parts = PurePosixPath(folder).parts
    place = root.joinpath(*parts)
    if ".." in parts or "\\" in folder or not folder.isprintable() or PurePosixPath(folder).is_absolute() or not place.is_dir() or not place.resolve().is_relative_to(root.resolve()):
        raise FileProblem(f"There is no folder '{folder[:200]}' in this repository")
    return place


def folders_in(root: Path) -> list[str]:
    """Those that look like an agent of their own."""
    found = []
    for here, inner, names in os.walk(root):
        relative = Path(here).relative_to(root)
        inner[:] = sorted(f for f in inner if files.allowed(f) and len(relative.parts) < 5)
        if relative.parts and (SIGNS & set(names) or any(n.lower().endswith(".ipynb") and files.allowed(n) for n in names)):
            found.append(relative.as_posix())
    return sorted(found)[:MOST]


def pages_beside(root: Path, folder: str, folders: list[str]) -> list[str]:
    """Folders with the pages of a web app that do not come along with `folder`."""
    others = [one for one in folders if one != folder and not one.startswith(f"{folder}/") and not folder.startswith(f"{one}/")] if folder else []
    return [one for one in others if frontend.tool_of(root / one)][:5]


def with_agent(root: Path, folders: list[str]) -> list[str]:
    """Those whose code has an agent in it."""
    found = []
    for one in folders[:MOST_LOOKED_INTO]:
        if (root / one / "agent.yaml").is_file():
            found.append(one)
        elif any((root / one).glob("*.py")) or any((root / one).glob("*/*.py")):
            with contextlib.suppress(Exception):  # code that cannot be read
                if recognise(Project(root / one))[3]:
                    found.append(one)
    return found


def clear(folder: Path) -> None:
    """Git writes files that nobody may change, and Windows does not delete such files."""
    def again(work, path, _error) -> None:
        try:
            os.chmod(path, stat.S_IRWXU)
            work(path)
        except OSError:
            pass  # it goes at the next start

    shutil.rmtree(folder, onexc=again)


def size_of(folder: Path) -> int:
    total = 0
    for here, _, names in os.walk(folder):
        for name in names:
            try:
                total += os.lstat(os.path.join(here, name)).st_size
            except OSError:  # git moves its files while it works
                pass
    return total
