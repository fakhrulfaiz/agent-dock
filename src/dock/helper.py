"""Asking a coding agent to change an agent: it works on a copy, and a person saves what it did. See docs/design/helping.md."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import tomllib
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlsplit

from dock import files, keys, kinds, knowledge, linked, makers, overview, system, waiting
from dock.agents import Agent, TESTS, TEST_FILES, leaves_its_place, list_agents, load_agent
from dock.config import Settings
from dock.files import FileProblem
from dock.makers import MAKERS
from dock.process import INSTALL_TIMEOUT, Pool, environment_of, forget_packages, inspect, offered
from dock.servers import Servers

MARK = "best.json"  # the texts of the copy, to go back to
COPY = "work"  # the folder of the copy; where a coding agent works unless told otherwise
OFFERS = ".offers.json"  # what each coding agent has to choose from
LOCK = "uv.lock"  # copied, so the copy has the same packages, but never part of a change
RULES = """You are changing an agent that runs in agent-dock. Its files are in the current folder. It is a copy: the person looks at your changes and
saves them, or not. Change files in this folder only, and as little as the request needs, in the style of the code.

Finish the job yourself: find the cause, repair it, check that it works. Decide what you can decide and say what you decided. Ask one short
question only when the answer changes what you build, and only about what you cannot find out. Repaired means that the agent
can answer its next message: it loads, and no variable is left that you could have filled in or done without.

Which AI the agent asks is the person's choice. Never change its provider or its model on your own, also not when that key has no value or the model looks old:
leave the key in `env`, and say at the end which key is missing and which keys that are there could do the same, so that the person can choose. Change it only
when the request says so. Then change all of it: the model, its client, the package, `env`, `values`, and check in the code that the new model can do what the
agent uses, such as tools or a fixed form of answer.

{commands}
Never call a paid model, and never use or ask for a real key or password: give a made-up value when code wants one to load. Do not send, publish,
push or deploy anything. You need not ask before you change files here. What you have to know about agent-dock is below, so do not look for it
elsewhere on this computer.

Do not guess. Before you use a name, an import, an entry point or a version, find it in the code here, in uv.lock or in the installed packages. When
the first line of agent.yaml names the Git address the code came from, you may read that repository. How a project starts is in its README, AGENTS.md,
Dockerfile and scripts: read those before you try something.

Code from a repository: with several agents in it, the real one is the one that has work when a person starts the project, whatever that is, not the one that is easiest to load. The agent is its graph, crew or function, taken out of the program around it, and agent-dock gives it its ways in (chat page,
JSON, AG-UI, A2A). So it must load and answer with no web server running, and importing it must need no database, server or network: make a connection
when it is first used. List every variable the code reads in `env` of agent.yaml, and fill in what you can: plain values such as a provider, a model or a
region under `values`, and names it works without under `optional`. Asked to fill in the variables, do this for all of them. Only when the code lets a
setting choose the provider and has no usual one, take one whose key is there.
Only keys and passwords are for the person, never for you. If it has a web app or an API of its own, describe it under `serve` in agent.yaml. A database
or another service it needs goes under `needs`: never start one yourself, with Docker or without.

The person may have tests. They are not in this folder, so that a change is not made only to fit them: repair the cause, for every message of
that kind. End with a short list: what you changed, what you checked and confirmed, and what the person still has to fill in.

{rules}

The request:"""

DECIDES = """Check your work: when no packages are installed yet, install them into your scratch folder (the variable DOCK_SCRATCH; uv is set to use it). Import the graph,
run a small script. Reading, searching and simple commands go by themselves; anything else may need a yes of the person, so do not try what you
know will be refused."""

BOXED = """Check your work: when no packages are installed yet, install them into your scratch folder (the variable DOCK_SCRATCH; uv is set to use it). Import the graph,
run a small script. Every command runs without a question, as you are in a box: you can write only this folder, the scratch folder and /tmp, and reach
only the sites of packages, of documentation and GitHub. What the box refuses stays refused, so do not look for a way around it."""

ASKS = """Every command has to be allowed by the person, so run one only when the request cannot be done without it. The person has a button that
loads the agent, and a chat to try it."""


def copy_file(source: Path, target: Path, path: str) -> str | None:
    """Copies one file of an agent, and returns the version of its text. None for what is not text."""
    try:
        found = files.read(source, path)
    except FileProblem as problem:
        if problem.status != 415:
            raise
        (target / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / path, target / path, follow_symlinks=False)
        return None
    (target / path).parent.mkdir(parents=True, exist_ok=True)
    (target / path).write_bytes(files.encode(found["text"]))
    return found["version"]


def of_tests(path: str) -> bool:
    """The tests of the person. A coding agent that knew them could write code that fits only their words."""
    return path == TESTS or path.startswith(f"{TEST_FILES}/")


def texts(root: Path) -> dict[str, dict]:
    """The text files that may be shown, by path."""
    found = {}
    for one in files.listing(root):
        try:
            found[one["path"]] = files.read(root, one["path"])
        except FileProblem:
            continue
    return found


def take_versions(made: Path, own: Path) -> None:
    """After pyproject.toml was changed: the versions that the copy was tried with, instead of the old ones. Nobody sees that file, so it counts only
    when each package in it comes from PyPI, under its own name, or from a place the agent had already. Else uv finds versions anew."""
    def places(path: Path) -> set[str]:
        found = set()
        for one in tomllib.loads(path.read_text(encoding="utf-8")).get("package", []):
            source, plain = one["source"], re.sub(r"[-_.]+", "-", one["name"]).lower()
            if source != {"registry": "https://pypi.org/simple"} and "virtual" not in source:
                found.add(json.dumps(source, sort_keys=True))
            for file in [*one.get("wheels", []), *([one["sdist"]] if "sdist" in one else [])]:
                at = urlsplit(file.get("url", ""))
                named = re.sub(r"[-_.]+", "-", at.path.rpartition("/")[2]).lower().startswith(f"{plain}-")
                if at.scheme != "https" or at.hostname != "files.pythonhosted.org" or not named:
                    found.add(json.dumps(file, sort_keys=True))
        return found

    try:
        if made.is_file() and not made.is_symlink() and places(made) <= (places(own) if own.is_file() else set()):
            own.write_bytes(made.read_bytes())
            return
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    own.unlink(missing_ok=True)


class Helper:
    def __init__(self, settings: Settings, hosted: Callable, on_error: Callable, servers: Servers) -> None:
        self.servers = servers
        self.agents_dir, self.state_dir = settings.agents_dir, settings.state_dir
        # Beside the agents' own conversations, so an agent and its helper are never mixed up.
        self.settings = replace(settings, agents_dir=settings.state_dir / "ask", state_dir=settings.state_dir / "ask-state")
        self.pool = Pool(self.settings.state_dir, settings.idle_seconds, 1)
        self.make, self.on_error = hosted, on_error
        self.hosted: dict = {}
        self.creating, self.asking = asyncio.Lock(), asyncio.Lock()

    def place(self, agent: Agent) -> Path:
        return self.settings.agents_dir / agent.id

    def copy_of(self, agent: Agent) -> Path:
        return self.place(agent) / COPY

    def packages_of(self, agent: Agent) -> Path:
        """Where the packages of the copy are installed from: of a linked agent not the copy itself, see dock.linked."""
        return self.place(agent) / "packages" if agent.linked else self.copy_of(agent)

    def loaded(self, agent: Agent) -> Agent | None:
        copy = load_agent(self.place(agent), COPY)
        return replace(copy, packages=self.packages_of(agent)) if copy and agent.linked else copy

    def note(self, agent: Agent) -> dict:
        """The chosen coding agent, and the versions the copy was made from."""
        try:
            return json.loads((self.place(agent) / "about.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def keep(self, agent: Agent, **more) -> None:
        self.place(agent).mkdir(parents=True, exist_ok=True, mode=0o700)
        (self.place(agent) / "about.json").write_text(json.dumps(self.note(agent) | more), encoding="utf-8")

    def busy(self, agent: Agent) -> bool:
        entry = self.hosted.get(agent.id)
        return entry is not None and bool(entry.executor.runs or entry.executor.questions)

    def working(self) -> list[dict]:
        return [{"agent": f"{agent_id}/ask", "task": run.task_id, "context": run.context_id, "state": run.state, "step": run.step, "started": run.started,
                 "message": run.message[:200], "steps": [{k: v for k, v in step.items() if k != "work"} for step in run.steps.values()]}
                for agent_id, entry in self.hosted.items() for run in entry.executor.runs.values()]

    # ---------- the coding agent ----------

    def state(self, agent: Agent) -> dict:
        self.must_have_code(agent)
        agents = list_agents(self.agents_dir)
        choices = kinds.helpers(agents)
        chosen = self.note(agent).get("choice")
        choice = chosen if chosen in [c["id"] for c in choices] else choices[0]["id"] if choices else None
        own = next((a for a in agents if f"agent:{a.id}" == choice), None)
        note = self.note(agent)
        offer = self.offers().get(self.offer_of(choice, note)) or {}
        models = (offered(self.state_dir, own) if own else []) or offer.get("models") or []
        wanted = self.note(agent).get("model")
        return {"choices": choices, "choice": choice, "models": models, "usual": own.model if own and own.model else offer.get("model"),
                **{name: offer.get(name) or [] for name in ("commands", "efforts")}, "effort": offer.get("effort"), "plans": offer.get("plans") is True, "offered": bool(offer),
                "model": wanted if wanted in [m["id"] for m in models] else None,
                "own_setup": self.note(agent).get("own_setup") is True, "asks_me": self.note(agent).get("asks_me") is True, "run": self.note(agent).get("run")}

    # What a program offers is only known by starting it. It is remembered, so that it is there at once the next time.

    def offers(self) -> dict:
        try:
            return json.loads((self.settings.state_dir / OFFERS).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    @staticmethod
    def offer_of(choice: str | None, note: dict) -> str:
        """Its own skills are only among the commands when it starts with what the person added."""
        return f"{choice} {'own' if note.get('own_setup') is True else 'lean'}"

    async def look(self, agent: Agent) -> dict:
        """Starts the chosen coding agent, which the first message would do, and asks what it offers: models, efforts, commands. No model is called."""
        await self.host(agent)
        async with self.asking:
            if self.busy(agent):  # it takes one thing at a time
                return self.state(agent)
            coding = await asyncio.to_thread(self.load, self.agents_dir, agent.id)
            name = self.offer_of(self.state(agent)["choice"], self.note(agent))
            worker = await self.pool.acquire(coding)
            try:
                found = await worker.describe()
            finally:
                self.pool.release(worker)
            self.settings.state_dir.mkdir(parents=True, exist_ok=True)
            (self.settings.state_dir / OFFERS).write_text(json.dumps(self.offers() | {name: found}), encoding="utf-8")
        return self.state(agent)

    async def conversations(self, agent: Agent) -> list[dict]:
        """What was said about this agent, the latest first."""
        return (await self.host(agent)).ledger.conversations()

    @staticmethod
    def must_have_code(agent: Agent) -> None:
        if agent.framework in kinds.KINDS and not agent.kind.code:
            raise FileProblem("This agent has no code of its own to change", 422)

    async def choose(self, agent: Agent, choice: str | None, own_setup: bool | None, asks_me: bool | None = None, model: str | None = None) -> None:
        """Which coding agent and `model` of it ("" is its usual one), whether it starts with the skills, plugins and tools that the person added to it, and whether it asks
        before each command (`asks_me`) or decides itself."""
        self.must_have_code(agent)
        if choice is not None and choice not in [c["id"] for c in kinds.helpers(list_agents(self.agents_dir))]:
            raise FileProblem("Choose a coding agent")
        if self.busy(agent):
            raise FileProblem("The coding agent is working. Stop it first", 409)
        if model and model not in [m["id"] for m in self.state(agent)["models"]]:
            raise FileProblem("Choose a model that the coding agent has")
        if choice is not None and choice != self.state(agent)["choice"]:
            model = model or ""  # another program has other models
        given = {"choice": choice, "own_setup": own_setup, "asks_me": asks_me, "model": model}
        self.keep(agent, **{name: value for name, value in given.items() if value is not None})
        self.pool.retire(agent.id)

    def load(self, _: Path, agent_id: str) -> Agent | None:
        """The coding agent for one agent, as its executor asks for it with each message."""
        agent = load_agent(self.agents_dir, agent_id)
        if agent is None:
            return None
        chosen = self.state(agent)
        choice = chosen["choice"]
        if choice is None:
            raise FileProblem("There is no coding agent on this computer. Add one under New agent first")
        self.renew(agent)
        decides = not chosen["asks_me"]
        agents = list_agents(self.agents_dir)
        box = kinds.boxes(choice, agents, not chosen["own_setup"], decides)
        rules = RULES.format(commands=BOXED if box else DECIDES if decides else ASKS, rules=self.guide(agent, self.place(agent) / "scratch" / "guides"))
        coding = kinds.helper(choice, agents, agent.id, self.place(agent), rules, not chosen["own_setup"], decides, self.agents_dir.resolve(),
                              packages if (packages := environment_of(agent)).is_dir() else None)
        return replace(coding, model=chosen["model"]) if chosen["model"] else coding

    @staticmethod
    def guide(agent: Agent, folder: Path) -> str:
        """What it has to know: in full the general skill and those of the frameworks its code uses. The others it can read in `folder`."""
        used = knowledge.used_by(agent.directory, agent.framework)
        folder.mkdir(parents=True, exist_ok=True)
        others = [one for one in knowledge.frameworks() if one not in used]
        for one in others:
            (folder / f"{one}.md").write_text(knowledge.skill(one), encoding="utf-8")
        topic_map = knowledge.topics()
        for name in topic_map:
            (folder / f"{name}.md").write_text(knowledge.reference(name), encoding="utf-8")
        parts = [*map(knowledge.skill, ["", *used])]
        if topic_map:
            parts.append(f"Topic guides in {folder} (read only when needed): " + ", ".join(f"{name}.md" for name in topic_map) + ".")
        if others:
            parts.append(f"Guides of the other frameworks, to read when you need one, are in {folder}: {', '.join(f'{one}.md' for one in others)}.")
        if (packages := environment_of(agent)).is_dir():
            python = packages / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            parts.append(f"The installed packages of the agent are in {packages}. Read and search them to see how a library really works, and check your work with them: "
                         f"run {python} in the folder of the copy. Install packages yourself only when you change which ones it needs, and then only try the new ones. They are large.")
        has = [name for name in dict.fromkeys((*agent.env, *(one.variable for one in MAKERS.values()), *sorted(name for name in keys.keys.saved if "/" not in name))) if agent.value_of(agent.key_for(name))]
        parts.append(f"Variables that have a value already: {', '.join(has) or 'none'}. You see only their names.")
        parts.append("Lists of the official pages, if you can read the web:\n" + "\n".join(f"- {name}: {address}" for name, address in knowledge.sources().items()))
        return "\n\n".join(parts)

    def repair(self, agent: Agent, run_id: str) -> None:
        """Remembers which run the request is about, to try its message again after the change."""
        self.must_have_code(agent)
        self.keep(agent, run=run_id)

    async def host(self, agent: Agent):
        self.must_have_code(agent)
        async with self.creating:
            if agent.id not in self.hosted:
                self.settings.prepare_state()
                maker = kinds.helper_kind(agent.id, self.place(agent))
                entry = self.make(self.settings, self.pool, maker, self.on_error, self.load)
                entry.executor.path = f"{agent.id}/ask"
                await entry.prepare()
                self.hosted[agent.id] = entry
            return self.hosted[agent.id]

    # ---------- the copy ----------

    def renew(self, agent: Agent) -> None:
        """Brings the copy up to date, except for files that differ from what they were made from."""
        copy, base = self.place(agent) / COPY, self.note(agent).get("base", {})
        copy.mkdir(parents=True, exist_ok=True)
        mine, theirs = {f["path"] for f in files.listing(copy)}, [f["path"] for f in files.listing(agent.directory) if not of_tests(f["path"])]
        if len(theirs) >= files.MAX_FILES:
            raise FileProblem(f"The agent has more than {files.MAX_FILES} files")
        for path in theirs:
            changed = path in mine and path in base and base[path] is not None and self.version(copy, path) != base[path]
            removed = path in base and path not in mine
            if not changed and not removed and not (path in mine and path not in base):
                base[path] = copy_file(agent.directory, copy, path)
        for path in [p for p in base if p not in theirs and p in mine and self.version(copy, p) == base[p]]:
            (copy / path).unlink()  # it was removed from the agent
            del base[path]
        packages = self.packages_of(agent)
        if agent.linked and not packages.is_dir():
            packages.mkdir()
            linked.link(packages, copy)
        if (agent.directory / LOCK).is_file():
            shutil.copyfile(agent.directory / LOCK, packages / LOCK)
        self.keep(agent, base=base)

    @staticmethod
    def version(root: Path, path: str) -> str | None:
        try:
            return files.read(root, path)["version"]
        except FileProblem:
            return None

    def changes(self, agent: Agent) -> dict:
        """What the coding agent changed, against the agent as it is now."""
        copy, base = self.place(agent) / COPY, self.note(agent).get("base", {})
        if not copy.is_dir():
            return {"changes": [], "clash": None}
        new, now, found = texts(copy), texts(agent.directory), []
        for path in sorted({*new, *(p for p, v in base.items() if v is not None)}):
            after = new.get(path)
            if of_tests(path) and path in now:  # it does not see them, so it cannot change them either
                continue
            if (after["version"] if after else None) == base.get(path) or (after is None and path not in now):
                continue
            before = now.get(path)
            if after and before and after["version"] == before["version"]:
                continue
            found.append({"path": path, "version": before["version"] if before else None, "before": before["text"] if before else "",
                          "after": after["text"] if after else None, "becomes": after["version"] if after else None})
        clash = next((c["path"] for c in found if c["version"] != base.get(c["path"])), None)
        check = self.check_changed(agent) if any(one["path"] == "agent.yaml" for one in found) else None
        return {"changes": found, "clash": clash, **({"check": check} if check else {})}

    def check_changed(self, agent: Agent) -> dict | None:
        """What the coding agent did to the check of each answer. A person has to see that, as an agent that cannot pass its check can also be helped by a weaker one."""
        copy = self.loaded(agent)
        before, after = (one.check.written() if one and one.check else None for one in (agent, copy))
        return None if copy is None or copy.problem or before == after else {"before": before, "after": after}

    def mark(self, agent: Agent) -> None:
        """Remembers the copy as it is now, for `back`."""
        if self.busy(agent):
            raise FileProblem("The coding agent is still working", 409)
        self.renew(agent)
        found = {path: one["text"] for path, one in texts(self.copy_of(agent)).items()}
        (self.place(agent) / MARK).write_text(json.dumps({"base": self.note(agent).get("base", {}), "texts": found}), encoding="utf-8")

    def back(self, agent: Agent) -> None:
        """Takes back what the coding agent did after `mark`."""
        if self.busy(agent):
            raise FileProblem("The coding agent is still working", 409)
        try:
            kept = json.loads((self.place(agent) / MARK).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise FileProblem("Nothing was remembered to go back to") from None
        if kept["base"] != self.note(agent).get("base", {}):  # going back would also undo what a person did there
            raise FileProblem("The agent was changed meanwhile. Look at the changes, or start over", 409)
        self.restore(agent, kept["texts"])

    def restore(self, agent: Agent, kept: dict[str, str]) -> None:
        """Gives the copy these texts again, by path."""
        copy, now = self.copy_of(agent), texts(self.copy_of(agent))
        for path in now.keys() - kept.keys():
            (copy / path).unlink()
        for path, text in kept.items():
            if path not in now or now[path]["text"] != text:
                (copy / path).parent.mkdir(parents=True, exist_ok=True)
                (copy / path).write_bytes(files.encode(text))

    async def check(self, agent: Agent, whole: bool = False) -> dict:
        """Loads the copy, which runs its code. Returns what is in it, or what is wrong. For an agent that is not set up, big downloads are left out unless `whole`."""
        copy = self.loaded(agent)
        if copy is None:
            return {"ok": False, "problem": "There is no agent.yaml", "where": None}
        if copy.problem:
            return {"ok": False, "problem": copy.problem, "where": {"file": "agent.yaml", "line": 1}}
        if out := leaves_its_place(agent, copy):
            return {"ok": False, "problem": out, "where": {"file": "agent.yaml", "line": 1}}
        self.settings.prepare_state()  # which only a coding agent has made so far
        # It loads with the sites the person allowed, whatever the copy asks for.
        return await inspect(replace(copy, name=agent.name, limits=agent.limits, counted_as=agent.id, network=agent.network), self.settings.state_dir, self.servers,
                             light=not whole and waiting.held(self.settings.state_dir, agent.id) is not None, **({"seconds": INSTALL_TIMEOUT} if whole else {}))

    def lacks(self, agent: Agent) -> list[str]:
        """The names without a value that the copy still asks for."""
        copy = self.loaded(agent)
        return [name for name in replace(copy, counted_as=agent.id).missing() if not agent.value_of(name)] if copy and not copy.problem else []

    def project(self, agent: Agent) -> str:
        """The copy in a few lines, for its repair."""
        return overview.of(self.copy_of(agent), agent.entry, chosen=self.note(agent).get("entry") == agent.entry)

    def other_ai(self, agent: Agent) -> dict | None:
        """The makers of the models whose keys it asks for, before and after, when the copy asks for another one."""
        copy = self.loaded(agent)
        if copy is None or copy.problem:
            return None
        before, after = ([m for m in makers.MAKERS if m in makers.MODELS and m in map(makers.maker_of, one.variables)] for one in (agent, copy))
        name = lambda found: [makers.MAKERS[m].name for m in found]  # noqa: E731
        return {"from": name([m for m in before if m not in after]), "to": new} if (new := name([m for m in after if m not in before])) else None

    def save(self, agent: Agent, shown, trash: Path) -> dict:
        """Puts the changes into the agent, if they are still exactly those that were shown."""
        if self.busy(agent):
            raise FileProblem("The coding agent is still working", 409)
        found = self.changes(agent)
        if found["clash"]:
            raise FileProblem(f"{found['clash']} was changed in the agent meanwhile. Start over, so the coding agent sees it", 409)
        changes = found["changes"]
        if any(c["path"] == "agent.yaml" and c["after"] is None for c in changes):
            raise FileProblem("An agent needs its agent.yaml, and the coding agent removed it")
        if not changes:
            raise FileProblem("Nothing is different")
        copy = self.loaded(agent)
        if copy and copy.problem and copy.problem != agent.problem:  # nobody could say what it would become, not even whether it keeps its fence
            raise FileProblem(f"The agent would not load with this change: {copy.problem}", 422)
        if copy and (out := leaves_its_place(agent, copy)):
            raise FileProblem(out, 422)
        if shown != {c["path"]: [c["version"], c["becomes"]] for c in changes}:
            raise FileProblem("The files were changed after you looked at them. Look at the changes again, then save", 409)
        files.apply(agent.directory, changes, trash)
        if any(c["path"] == "pyproject.toml" for c in changes) and not agent.linked:
            take_versions(self.copy_of(agent) / LOCK, agent.directory / LOCK)
        base = self.note(agent).get("base", {})
        for change in changes:
            base[change["path"]] = change["saved"]
            if change["saved"] is None:
                del base[change["path"]]
        self.keep(agent, base=base)
        return {"note": "", "changes": changes}

    async def discard(self, agent: Agent) -> None:
        """Forgets the copy and what was said about it."""
        entry = self.hosted.get(agent.id)
        if entry is not None:
            if entry.executor.runs:
                raise FileProblem("The coding agent is working. Stop it first", 409)
            await entry.executor.close_questions("The changes were dropped")
            self.hosted.pop(agent.id, None)
            await self.pool.settled(agent.id)
            await entry.close()
        await asyncio.to_thread(self.remove, agent)

    def remove(self, agent: Agent) -> None:
        kept = {key: value for key, value in self.note(agent).items() if key in ("choice", "own_setup", "asks_me", "model")}
        forget_packages(replace(agent, directory=self.packages_of(agent)))
        if self.place(agent).is_dir():
            system.retry(shutil.rmtree, self.place(agent))
        if self.settings.state_dir.is_dir():
            for path in self.settings.state_dir.iterdir():
                if path.name.startswith(f"{agent.id}."):
                    path.unlink(missing_ok=True) if path.is_file() else shutil.rmtree(path, ignore_errors=True)
        if kept and agent.directory.is_dir():
            self.keep(agent, **kept)

    async def close(self) -> None:
        for entry in self.hosted.values():
            await entry.close()
        await self.pool.close()
