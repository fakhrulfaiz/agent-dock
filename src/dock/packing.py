"""Puts chosen agents into a Docker image: `dock build`. See docs/docker.md."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from dock import files, needs, sandbox, system
from dock.agents import Agent, list_agents, load_agent
from dock.config import Settings, words
from dock.files import FileProblem
from dock.kinds import KINDS

ROOT = Path(__file__).resolve().parents[2]  # with our own Dockerfile, when this is not an installed package
NODE = {"node", "npm", "npx"}
LARGEST, MOST = 200 * 1024 * 1024, 5000  # an agent may bring data that is too large to open on the page
ORDINARY = {".venv", ".git", ".gitignore", ".dock-build", ".build", ".DS_Store", ".ruff_cache", ".pytest_cache", ".mypy_cache", *files.SKIPPED}
# The packages are not under /data: a volume there would hide them. What is downloaded on the way does not stay in the image.
DOCKERFILE = """FROM {base}
ENV DOCK_PACKAGES_DIR=/opt/dock/packages DOCK_PROGRAMS_DIR=/opt/dock/programs UV_PYTHON_INSTALL_DIR=/opt/dock/python
USER root
RUN mkdir -p /opt/dock && chown dock:dock /opt/dock
USER dock
COPY --chown=dock:dock agents /agents
RUN --mount=type=cache,id=agent-dock-build,target=/tmp/made,uid=1000,gid=1000 HOME=/tmp/made UV_CACHE_DIR=/tmp/made/uv DOCK_STATE_DIR=/tmp/state dock prepare {programs}
"""


@dataclass
class Packed:
    ids: list[str] = field(default_factory=list)
    base: str = "plain"  # the part of our Dockerfile they need
    programs: list[str] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)


def collect(agents_dir: Path, wanted: list[str], target: Path) -> Packed:
    """Copies the agents, and those they ask, into a folder. Never keys or packages made for this computer."""
    packed, agents = gather(agents_dir, wanted)
    for agent in agents:
        copy(agent, target / agent.id)
    return packed


def gather(agents_dir: Path, wanted: list[str]) -> tuple[Packed, list[Agent]]:
    """What would go in. Copies nothing."""
    packed, agents, todo = Packed(), [], list(dict.fromkeys(wanted))
    while todo:
        agent = load_agent(agents_dir, agent_id := todo.pop(0))
        if agent is None:
            raise FileProblem(f"There is no agent {agent_id} in {agents_dir}")
        fits(agent)
        agents.append(agent)
        packed.ids.append(agent.id)
        todo += [mate.id for mate in agent.agents if mate.id not in packed.ids and mate.id not in todo and (agents_dir / mate.id).is_dir()]
        if program := agent.kind.bundled(agent):
            packed.programs = sorted({*packed.programs, program})
        if program or needs_node(agent):
            packed.base = "node"
        packed.left_out += [f"{agent.id}/{path}" for path in left_out(agent.code)]
    return packed, agents


def fits(agent: Agent) -> None:
    if agent.fenced:
        raise FileProblem(f"{agent.name} has a fence, which cannot be made inside a container. Remove runs_in from its agent.yaml first")
    if agent.runs_in:
        raise FileProblem(f"{agent.name} runs in {sandbox.PLACES[agent.runs_in][0].lower()}, which does not work from an image. Remove runs_in from its agent.yaml first")
    if any(setting.folder and getattr(agent, setting.name) for setting in agent.kind.settings):
        raise FileProblem(f"{agent.name} works in a folder of this computer, which is not in the image. Remove folder from its agent.yaml first")
    if agent.problem:
        raise FileProblem(f"{agent.name}: {agent.problem}")


def needs_node(agent: Agent) -> bool:
    commands = [words(step)[0] for step in (*(agent.build or "").split("&&"), agent.command or "") if words(step)]
    return bool(NODE.intersection((*commands, *(server.command[0] for server in agent.mcp if server.command))))


def copy(agent: Agent, target: Path) -> None:
    found = files.listing(agent.directory, LARGEST, MOST)
    if len(found) >= MOST:
        raise FileProblem(f"{agent.name} has {MOST} files or more in its folder. Move what it does not need elsewhere")
    paths = [one["path"] for one in found]
    if agent.linked:
        raise FileProblem(f"The code of {agent.name} is in a folder of its own. Copy its files into agent-dock first, under Settings")
    if (agent.directory / "uv.lock").is_file() and not (agent.directory / "uv.lock").is_symlink():
        paths.append("uv.lock")
    for path in paths:
        (target / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(agent.directory / path, target / path, follow_symlinks=False)
        if os.stat(agent.directory / path).st_mode & stat.S_IXUSR:  # a script it starts
            (target / path).chmod(0o755)


def left_out(root: Path) -> list[str]:
    """What a person may expect in the image, but is not there."""
    copied, found = {one["path"] for one in files.listing(root, LARGEST, MOST)} | {"uv.lock"}, []
    for here, folders, names in os.walk(root):
        relative = Path(here).relative_to(root)
        for name in list(folders):
            path = os.path.join(here, name)
            if name in ORDINARY or files.made_by_tool(path):
                folders.remove(name)
            elif not files.allowed(name) or os.path.islink(path) or files.leads_out(path):
                folders.remove(name)
                found.append((relative / name).as_posix())
        found += [path for name in names if name not in ORDINARY and (path := (relative / name).as_posix()) not in copied]
    return sorted(found)


def export(agents_dir: Path, agent_id: str, target: Path) -> list[str]:
    """Writes an agent into a folder for another server, and says what will not work there."""
    agent = load_agent(agents_dir, agent_id)
    if agent is None:
        raise FileProblem(f"There is no agent {agent_id} in {agents_dir}")
    if agent.kind.elsewhere is None:
        others = " and ".join(kind.name for kind in KINDS.values() if kind.elsewhere)
        raise FileProblem(f"Only {others} agents can be written for another server")
    if agent.problem:
        raise FileProblem(f"{agent.name}: {agent.problem}")
    if target.exists() and any(target.iterdir()):
        raise FileProblem(f"The folder {target} is not empty. Choose another one")
    copy(agent, target)
    for name, text in agent.kind.elsewhere(agent).items():
        (target / name).write_text(text, encoding="utf-8")
    (target / ".env").write_text("".join(f"{name}=\n" for name in sorted([*agent.env, *(agent.swap.held if agent.swap else [])])), encoding="utf-8")
    ours = [one["path"] for one in files.listing(target) if one["path"].endswith(".py") and "dock_tools" in (target / one["path"]).read_text(encoding="utf-8", errors="replace")]
    return [
        *(f"{path} uses dock_tools, which is part of agent-dock. Take that out, or put something else in its place" for path in ours),
        *(["Its connection is not there: the other server needs the key itself, in .env"] if agent.connection else []),
        *(["Its swap is not there: the models in its code answer again, and need their keys in .env"] if agent.swap else []),
        *(["takes and returns are not checked there"] if agent.takes or agent.returns else []),
    ]


def docker(*options: str) -> None:
    try:
        done = subprocess.run(["docker", "build", *options], env=os.environ | {"DOCKER_BUILDKIT": "1"}, check=False)
    except FileNotFoundError:
        raise FileProblem("Docker is not installed. See https://docs.docker.com/engine/install/") from None
    if done.returncode:
        raise FileProblem("Docker could not make the image. What went wrong is above")


def build(settings: Settings, wanted: list[str], tag: str, base: str | None, platform: str | None) -> int:
    place = ("--platform", platform) if platform else ()
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        packed = collect(settings.agents_dir, wanted, root / "agents")
        if packed.left_out:
            print("Not in the image, as they may hold keys, are links, or are too large:", *(f"  {path}" for path in packed.left_out[:20]), sep="\n", flush=True)
            if len(packed.left_out) > 20:
                print(f"  and {len(packed.left_out) - 20} more", flush=True)
        if base is None:
            if not (ROOT / "Dockerfile").is_file():
                raise FileProblem("This agent-dock has no Dockerfile to begin with. Name an image with --base")
            base = "agent-dock" if packed.base == "plain" else f"agent-dock:{packed.base}"
            docker(*place, "--target", packed.base, "-t", base, str(ROOT))
        (root / "Dockerfile").write_text(DOCKERFILE.format(base=base, programs=" ".join(packed.programs)), encoding="utf-8")
        docker(*place, "-t", tag, str(root))
    keys = sorted({variable for agent_id in packed.ids for variable in wants(load_agent(settings.agents_dir, agent_id))})
    sets_up = any(load_agent(settings.agents_dir, agent_id).setup for agent_id in packed.ids)
    print(f"\n{tag} is ready, with {', '.join(packed.ids)}. Start it with:\n\n  {start_line(tag, keys, sets_up=sets_up)}\n\nDOCK_TOKEN{' and the keys are' if keys else ' is'} taken from your terminal. Nothing secret is in the image.")
    return 0


def start_line(tag: str, keys: list[str], port: int = 8790, sets_up: bool = False) -> str:
    return f"docker run -d -p 127.0.0.1:{port}:8790 -v {volume(tag)}:/data -e DOCK_TOKEN{' -e DOCK_SETUP=1' if sets_up else ''}{''.join(f' -e {name}' for name in keys)} {tag}"


def plan(settings: Settings, agent: Agent) -> dict:
    """How this agent gets out of here, for the page: the commands, and what goes in."""
    def line(command: str) -> str:
        if (ROOT / "Dockerfile").is_file() and settings.agents_dir != ROOT / "agents":  # in a container the path would mean nothing outside
            return system.with_folder("DOCK_AGENTS_DIR", str(settings.agents_dir), command)
        return command

    found = {"export": line(f"uv run dock export {agent.id} ~/{agent.id}") if agent.kind.elsewhere and not agent.problem else None}
    try:
        packed, agents = gather(settings.agents_dir, [agent.id])
    except FileProblem as problem:
        return {**found, "problem": str(problem)}
    keys, port = sorted({name for one in agents for name in wants(one)}), 8792 if settings.port == 8790 else 8790  # beside this one and its web apps
    if any(one.requires for one in agents):
        text, typed, made = needs.compose(agent.id, agents, keys, volume(agent.id), port)
        lines = ["DOCK_TOKEN=$(openssl rand -hex 32)", *(f"{name}=$(openssl rand -hex 24)" for name in made), *(f"{name}=" for name in typed)]
        found["together"] = {"keys": typed, "needs": sorted({one.title for each in agents for one in each.requires.values()}), "compose": text,
                             "env": "(umask 077; cat > .env <<END\n" + "\n".join(lines) + "\nEND\n)", "start": "docker compose up -d"}
    return {
        **found, "problem": None, "keys": keys, "left_out": packed.left_out[:20], "more_left_out": max(0, len(packed.left_out) - 20),
        "with": [one.name for one in agents[1:]], "own_accounts": [one.name for one in agents if one.kind.own_account(one)], "build": line(f"uv run dock build {agent.id} --tag {agent.id}"),
        "start": f"export DOCK_TOKEN=$(openssl rand -hex 32)\n{start_line(agent.id, keys, port, any(one.setup for one in agents))}", "address": f"http://127.0.0.1:{port}/agents/{agent.id}",
    }


def volume(tag: str) -> str:
    return tag.split("/")[-1].split(":")[0]


def wants(agent: Agent) -> set[str]:
    """The names of the keys it needs. What agent.yaml or the code has comes along, unless a person gave another value here."""
    without = {name for name in {*agent.values, *agent.without()} if name not in agent.env or agent.value_of(agent.key_for(name)) in (None, agent.values.get(name))}
    found = {agent.key_for(name) for name in agent.env if name not in without} | {name for server in agent.mcp for name in server.variables}
    return found | ({agent.connection.variable} if agent.connection else set(agent.swap.keys) if agent.swap else set())


async def prepare(settings: Settings, programs: list[str]) -> None:
    """Inside the image: installs everything now, so that nothing is downloaded when it runs."""
    from dock import programs as installing
    from dock.process import AgentError, build as build_agent, interpreter

    settings.prepare_state()
    for program in programs:
        await installing.install(program)
    for agent in list_agents(settings.agents_dir):
        print(f"Installing the packages of {agent.name}", flush=True)
        if agent.problem:
            raise SystemExit(f"{agent.name}: {agent.problem}")
        try:
            await (build_agent(agent) if agent.kind.build else interpreter(agent))
        except AgentError as error:
            raise SystemExit(f"{agent.name}: {error}") from None
