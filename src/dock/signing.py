"""Starts the sign-in of a coding agent when a person asks for it on the page.

It is the program's own sign-in, unchanged: the person finishes it on the page of its maker, which sends the browser back to the
program. Nothing of it passes through here but the address of that page. Whether it worked is seen from the file the program keeps.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from dock import system
from dock.config import base_env
from dock.files import FileProblem
from dock.kinds.acp import ACCOUNT, PROGRAMS, account_folder, bin_of, login_command

log = logging.getLogger("dock")

PATIENCE = 600  # for the person, in the browser
FIRST = 15  # for the program, until it opens the browser


@dataclass
class SignIn:
    account: str  # empty: the usual one
    process: asyncio.subprocess.Process
    group: system.Group
    folder: Path  # for the address, removed at the end
    watch: asyncio.Task | None = None


class SignIns:
    """At most one for each program: some always listen on the same port."""

    def __init__(self) -> None:
        self.running: dict[str, SignIn] = {}
        self.starting = asyncio.Lock()
        self.last: dict[str, bool] = {}  # by program: whether the last one was finished

    def account(self, key: str) -> str | None:
        """The account somebody signs in to now."""
        return self.running[key].account if key in self.running else None

    async def start(self, key: str, account: str) -> str | None:
        """The address to open. None: the program opened the browser itself, on this computer."""
        program = PROGRAMS.get(key)
        if program is None:
            raise FileProblem("There is no such program", 404)
        name = program.account or program.name
        if program.place is None:
            raise FileProblem(f"{name} has no sign-in that can start here", 422)
        if account and not ACCOUNT.fullmatch(account):
            raise FileProblem("The name of an account takes small letters, digits and hyphens, such as work", 422)
        command = login_command(key)
        if command is None:
            raise FileProblem(f"{name} is not installed on this computer, so nobody can sign in to it yet", 422)
        async with self.starting:
            await self.cancel(key)
            self.last.pop(key, None)
            one = await self.begin(key, account, command)
        link = one.folder / "link"
        for _ in range(FIRST * 10 if system.HANDS_OVER_LINKS else 10):
            if link.exists():
                address = link.read_text(encoding="utf-8").strip()
                if address.startswith("https://"):
                    return address
                break
            if one.watch.done():
                break
            await asyncio.sleep(0.1)
        if one.watch.done() and one.process.returncode != 0:
            raise FileProblem(f"The sign-in of {name} did not start. Try again, or use the command for a terminal", 502)
        return None

    async def begin(self, key: str, account: str, command: list[str]) -> SignIn:
        program = PROGRAMS[key]
        variable = program.place[0]
        env = base_env()
        env["PATH"] = os.pathsep.join(filter(None, (env.get("PATH"), str(bin_of(key)))))
        if account or variable in os.environ:
            where = account_folder(program, account)
            where.mkdir(mode=0o700, parents=True, exist_ok=True)
            env[variable] = str(where)
        folder = Path(tempfile.mkdtemp(prefix="dock-sign-in-"))
        try:
            process, group = await system.start(*command, private=True, env=env | system.browser(folder), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL)
        except OSError as error:
            shutil.rmtree(folder, True)
            log.exception("Could not start the sign-in of %s", program.name)
            raise FileProblem(f"The sign-in of {program.account or program.name} could not start; see the service log", 500) from error
        one = self.running[key] = SignIn(account, process, group, folder)
        one.watch = asyncio.create_task(self.follow(key, one))
        return one

    async def follow(self, key: str, one: SignIn) -> None:
        try:
            async with asyncio.timeout(PATIENCE):
                self.last[key] = await one.process.wait() == 0
        except TimeoutError:
            log.info("Nobody finished the sign-in of %s", PROGRAMS[key].name)
        finally:
            if self.running.get(key) is one:
                del self.running[key]
            one.group.kill()
            shutil.rmtree(one.folder, True)

    async def cancel(self, key: str) -> None:
        if (one := self.running.get(key)) is not None:
            one.group.kill()
            await one.process.wait()
            await asyncio.wait([one.watch])

    async def close(self) -> None:
        for key in list(self.running):
            await self.cancel(key)
