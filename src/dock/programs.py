"""Installs coding agents when a person asks for it on the page: from npm, into a folder of agent-dock, so nothing else on the computer changes."""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import shutil

from dock import keys, system
from dock.config import base_env
from dock.files import FileProblem
from dock.kinds.acp import PROGRAMS, Program, accounts, found, home, missing, sign_in, sign_in_as, signed_in

log = logging.getLogger("dock")

TIMEOUT = 900
working: dict[str, asyncio.Lock] = {}


def listed() -> list[dict]:
    """What is there, and how one signs in to it."""
    return [{
        "id": key, "name": p.name, "account": p.account or p.name, "missing": missing(p), "key": p.key, "key_from": keys.keys.origin(p.key) if p.key else None, "key_page": p.key_page,
        "sign_in": sign_in(key), "signed_in": signed_in(p) if p.place else None,
        "accounts": accounts(p), "sign_in_as": sign_in_as(key, "ACCOUNT") if p.place else None,
        "can_install": bool(p.packages) and shutil.which("npm") is not None,
        "install": "" if p.packages else " && ".join(dict.fromkeys(cmd for _, cmd in p.needs)),
    } for key, p in PROGRAMS.items()]


def allowed(program: Program) -> str:
    """The settings of npm for its folder. As an option of the command, npm refuses this."""
    return "".join(f"allow-scripts={name}\n" for name in program.scripts)


async def install(key: str) -> None:
    program = PROGRAMS.get(key)
    if program is None:
        raise FileProblem("There is no such program", 404)
    if not program.packages:
        raise FileProblem(f"{program.name} cannot be installed here. Install it with: {program.needs[0][1]}", 422)
    async with working.setdefault(key, asyncio.Lock()):
        if not missing(program):  # a second click waited here for the first
            return
        npm = shutil.which("npm")
        if npm is None:
            raise FileProblem("npm is not installed. Install Node.js from nodejs.org, then start agent-dock again", 422)
        place = home(key)
        place.parent.mkdir(parents=True, exist_ok=True)
        for left in place.parent.glob(f".new-{key}-*"):  # the service was stopped in the middle of one
            await asyncio.to_thread(shutil.rmtree, left, True)
        partial = place.with_name(f".new-{key}-{secrets.token_hex(6)}")
        partial.mkdir()
        (partial / ".npmrc").write_text(allowed(program), encoding="utf-8")
        log.info("Installing %s: %s", program.name, " ".join(program.packages))
        try:
            await run(program.name, npm, "install", "--prefix", str(partial), "--no-audit", "--no-fund", "--save-exact", *program.packages)
            if place.exists():  # an earlier one that lacks something
                await asyncio.to_thread(shutil.rmtree, place)
            await asyncio.to_thread(system.retry, os.rename, partial, place)
        except OSError as error:
            log.exception("Could not install %s", program.name)
            raise FileProblem(f"{program.name} could not be installed; see the service log", 500) from error
        finally:
            await asyncio.to_thread(shutil.rmtree, partial, True)
        if absent := [name for name, _ in program.needs if found(name, key) is None]:
            raise FileProblem(f"{program.name} was installed, but {absent[0]} is not in it; see the service log", 500)


async def run(name: str, *command: str) -> None:
    said: list[str] = []
    process, group = await system.start(*command, heard=said.append, env=base_env(), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL)
    try:
        async with asyncio.timeout(TIMEOUT):
            code = await process.wait()
    except TimeoutError:
        raise FileProblem(f"Installing {name} took longer than {TIMEOUT // 60} minutes", 504) from None
    finally:
        group.kill()
        await group.gone()
    if code != 0:
        why = next((line.removeprefix("npm error").strip() for line in "\n".join(said).splitlines() if line.startswith("npm error") and " code " not in line and len(line) > 12), "")
        raise FileProblem(f"{name} could not be installed" + (f": {why[:300]}" if why else "; see the service log"), 502)
