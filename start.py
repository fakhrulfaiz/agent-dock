"""Starts agent-dock.

    uv run start.py          to use it: the finished page, on http://127.0.0.1:8790
    uv run start.py dev      to work on agent-dock itself: a change in the code or the page shows at once

The token to sign in is made the first time and used again after that. Settings such as DOCK_PORT work as always, see docs/settings.md.
To keep some, write them as NAME=value into the file `env` next to the token: ~/.config/agent-dock/env, or %APPDATA%\\agent-dock\\env.
"""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB, CODE = ROOT / "web", ROOT / "src" / "dock"
PAGE_PORT = 5173
OWN_COMPUTER = ("127.0.0.1", "localhost", "::1")


def own_folder() -> Path:
    """For the token and settings. Not the state folder: the saved keys there are locked with this token."""
    place = os.environ.get("APPDATA") if sys.platform == "win32" else os.environ.get("XDG_CONFIG_HOME")
    return Path(place or Path.home() / ".config") / "agent-dock"


def kept_settings() -> dict[str, str]:
    """Those in the file `env`, one NAME=value on each line."""
    try:
        lines = (own_folder() / "env").read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return {}
    found = {}
    for line in lines:
        name, equals, value = line.strip().removeprefix("export ").partition("=")
        value = value.strip()
        if equals and not name.startswith("#"):
            found[name.strip()] = value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"" else value
    return found


def token(settings: dict[str, str]) -> str:
    if os.environ.get("DOCK_TOKEN"):
        print("Token:  the one in DOCK_TOKEN")
        return os.environ["DOCK_TOKEN"]
    if given := settings.get("DOCK_TOKEN"):
        print(f"Token:  {given}\n        kept in {own_folder() / 'env'}")
        return given
    file = own_folder() / "token"
    try:
        kept = file.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        kept = secrets.token_hex(32)
        file.parent.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as opened:
            opened.write(kept + "\n")
    print(f"Token:  {kept}\n        kept in {file}")
    return kept


def must_be_free(host: str, port: int) -> None:
    with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET) as one:
        one.settimeout(1)
        if one.connect_ex((host, port)) == 0:
            raise SystemExit(f"Port {port} is in use. Perhaps agent-dock already runs: stop it first with Ctrl+C in its terminal")


def service(env: dict[str, str]) -> subprocess.Popen:
    """It stops by itself when this script ends, however that happens. In a group of its own, so Ctrl+C reaches it only through us."""
    apart = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"start_new_session": True}
    return subprocess.Popen([sys.executable, "-m", "dock", "serve", "--until-input-ends"], cwd=ROOT, env=env, stdin=subprocess.PIPE, **apart)


def stop(process: subprocess.Popen) -> None:
    process.stdin.close()
    try:
        process.wait(20)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def newest() -> float:
    """When the code of the service last changed. The page is not part of it: Vite looks after that."""
    times = [0.0]
    for path in CODE.rglob("*"):
        if path.suffix in (".py", ".md", ".mjs", ".go") and CODE / "page" not in path.parents:
            try:
                times.append(path.stat().st_mtime)
            except OSError:  # an editor is just saving it
                pass
    return max(times)


def page(service_port: int) -> subprocess.Popen:
    node, pnpm = shutil.which("node"), shutil.which("pnpm")
    if node is None or pnpm is None:
        raise SystemExit("Working on the page needs Node.js and pnpm. Install them, or use: uv run start.py")
    if not (WEB / "node_modules").is_dir():
        print("Installing what the page needs, only this once ...")
        if subprocess.run([pnpm, "install", "--ignore-workspace", "--frozen-lockfile"], cwd=WEB).returncode:
            raise SystemExit("The packages of the page could not be installed")
    return subprocess.Popen(
        [node, str(WEB / "node_modules" / "vite" / "bin" / "vite.js"), "--host", "127.0.0.1", "--port", str(PAGE_PORT), "--strictPort", "--clearScreen", "false"],
        cwd=WEB, env=os.environ | {"DOCK_URL": f"http://127.0.0.1:{service_port}"}, stdin=subprocess.DEVNULL,
    )


def dev(env: dict[str, str], port: int) -> int:
    web = page(port)
    running, seen = None, newest()
    try:
        running = service(env)
        told = False
        while web.poll() is None:
            time.sleep(0.5)
            if running.poll() is not None and not told:
                told = True
                print("The service has stopped. It starts again when its code changes")
            if (now := newest()) != seen:
                time.sleep(0.3)  # several files may be saved together
                seen, told = newest(), False
                print("The code changed, starting the service again")
                stop(running)
                running = service(env)
        return web.returncode
    finally:
        if web.poll() is None:
            web.terminate()
        if running:
            stop(running)


def prod(env: dict[str, str]) -> int:
    running = service(env)
    try:
        return running.wait()
    finally:
        stop(running)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", nargs="?", choices=("prod", "dev"), default="prod")
    parser.add_argument("--no-edit", action="store_true", help="agents cannot be made or changed on the page")
    options = parser.parse_args()

    env = kept_settings() | os.environ
    host = env.get("DOCK_HOST", "127.0.0.1")
    try:
        port = int(env.get("DOCK_PORT", "8790"))
    except ValueError:
        raise SystemExit("DOCK_PORT must be a number") from None
    must_be_free("127.0.0.1" if host == "0.0.0.0" else host, port)
    if options.mode == "dev":
        if host not in (*OWN_COMPUTER, "0.0.0.0"):
            raise SystemExit("dev is for this computer only. Remove DOCK_HOST")
        must_be_free("127.0.0.1", PAGE_PORT)

    print(f"Open:   http://127.0.0.1:{PAGE_PORT}/page/" if options.mode == "dev" else f"Open:   http://{'127.0.0.1' if host == '0.0.0.0' else host}:{port}")
    env["DOCK_TOKEN"] = token(env)
    if options.no_edit:
        env["DOCK_EDIT"] = "0"
    elif host in OWN_COMPUTER:  # changing agents is running code, so for others it has to be asked for
        env.setdefault("DOCK_EDIT", "1")
    print("Stop:   Ctrl+C\n", flush=True)

    def end(*_) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, end)
    try:
        return dev(env, port) if options.mode == "dev" else prod(env)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
