"""The process that puts a request to a model into another provider's words, with LiteLLM. It is installed when an agent needs it first, in an environment of its own,
and ends when nobody asked for a while. See docs/design/model-swap.md."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import shutil
import sys
import time
from pathlib import Path

from dock import system
from dock.config import base_env

log = logging.getLogger("dock")

HERE = Path(__file__).parent / "worker"
PACKAGES, PROGRAM = HERE / "_dock_translate.txt", HERE / "_dock_translate.py"
IDLE = 15 * 60
INSTALL_SECONDS, START_SECONDS = 15 * 60, 120


class NoTranslator(Exception):
    """With one sentence for a person."""


class Translator:
    def __init__(self) -> None:
        self.home: Path | None = None  # where its packages are
        self.token, self.port = secrets.token_urlsafe(32), 0
        self.process: asyncio.subprocess.Process | None = None
        self.group = None
        self.used, self.open = 0.0, 0
        self._lock, self._ending = asyncio.Lock(), None

    @property
    def python(self) -> Path:
        return self.home / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")

    @property
    def installed(self) -> bool:
        try:
            return self.home is not None and (self.home / "done").read_bytes() == PACKAGES.read_bytes() and self.python.exists()
        except OSError:
            return False

    async def ready(self) -> str:
        """Its address, when it runs."""
        async with self._lock:
            self.used = time.monotonic()
            if self.process is None or self.process.returncode is not None:
                if not self.installed:
                    await self._install()
                await self._start()
            return f"http://127.0.0.1:{self.port}/"

    async def _install(self) -> None:
        from dock.process import uv_path

        if self.home is None:
            raise NoTranslator("There is no folder for LiteLLM")
        log.info("Installing LiteLLM, which translates between model providers")
        await asyncio.to_thread(shutil.rmtree, self.home, True)
        python = sys.executable or "3.13"
        await self._run(uv_path(), "venv", "--quiet", "--no-project", "--python", python, str(self.home))
        await self._run(uv_path(), "pip", "install", "--quiet", "--no-deps", "--require-hashes", "--python", str(self.python), "-r", str(PACKAGES))
        (self.home / "done").write_bytes(PACKAGES.read_bytes())

    async def _run(self, *command: str) -> None:
        env = base_env() | {name: value for name, value in os.environ.items() if name.startswith("UV_")}
        try:
            process, group = await system.start(*command, merged=True, env=env, cwd=self.home.parent, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE)
        except OSError as error:
            raise NoTranslator("LiteLLM could not be installed: uv is not there") from error
        try:
            async with asyncio.timeout(INSTALL_SECONDS):
                said, _ = await process.communicate()
        except TimeoutError:
            raise NoTranslator("LiteLLM could not be installed: it took too long") from None
        finally:
            group.kill()
        if process.returncode:
            log.error("LiteLLM could not be installed: %s", said.decode(errors="replace")[-2000:])
            raise NoTranslator("LiteLLM could not be installed; see the service log")

    async def _start(self) -> None:
        env = base_env() | {"PYTHONUTF8": "1", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
        self.process, self.group = await system.start(str(self.python), "-I", str(PROGRAM), env=env, cwd=self.home, stdin=asyncio.subprocess.PIPE,
                                                      stdout=asyncio.subprocess.PIPE)
        self.process.stdin.write(f"{self.token}\n".encode())
        try:
            async with asyncio.timeout(START_SECONDS):
                self.port = json.loads(await self.process.stdout.readline())["port"]
        except (TimeoutError, ValueError, KeyError):
            await self.close()
            raise NoTranslator("LiteLLM did not start; see the service log") from None
        self._ending = asyncio.create_task(self._end_when_idle())

    async def _end_when_idle(self) -> None:
        while self.open or time.monotonic() - self.used < IDLE:
            await asyncio.sleep(30)
        async with self._lock:
            if not self.open and time.monotonic() - self.used >= IDLE:
                self._ending = None  # not itself
                await self.close()

    async def close(self) -> None:
        if self._ending is not None:
            self._ending.cancel()
            self._ending = None
        if self.process is not None:
            self.group.kill()
            await self.group.gone()
            self.process = None
