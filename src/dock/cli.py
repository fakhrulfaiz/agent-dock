"""dock serve | check | run"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import tempfile
import threading
import uuid
from pathlib import Path

from dock.agents import Agent, load_agent
from dock.config import Settings
from dock.process import AgentError, Worker


def find(settings: Settings, agent_id: str) -> Agent:
    agent = load_agent(settings.agents_dir, agent_id)
    if agent is None:
        raise SystemExit(f"No agent '{agent_id}' in {settings.agents_dir}")
    if agent.problem:
        raise SystemExit(agent.problem)
    return agent


async def check(settings: Settings, agent: Agent) -> int:
    missing = agent.missing_variable()
    settings.prepare_state()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        worker = Worker(agent)
        try:
            await worker.start(Path(scratch) / "checkpoints.sqlite3", settings.state_dir)
            info = worker.info
            print(f"{agent.name} ({agent.framework})")
            print(f"  input fields:  {', '.join(info['inputs'])}  (message goes to: {info['input']})")
            print(f"  output fields: {', '.join(info['outputs'])}  (reply comes from: {info['output']})")
            for warning in info.get("warnings", []):
                print(f"Warning: {warning}")
            print(f"  model: {agent.model or '-'}  choices: {', '.join(agent.models) or '-'}")
        except AgentError as error:
            print(f"Problem: {error}")
            if not missing:
                return 1
        finally:
            await worker.stop()
    if missing:
        print(f"Problem: {agent.name} needs {missing}")
        return 1
    print("OK")
    return 0


async def run(settings: Settings, agent: Agent, message: str, model: str | None) -> int:
    if model is not None and model != agent.model and model not in agent.models:
        print(f"{agent.name} does not offer the model '{model}'", file=sys.stderr)
        return 1
    if missing := agent.missing_variable():
        print(f"{agent.name} needs {missing}", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        worker = Worker(agent)
        try:
            await worker.start(Path(scratch) / "checkpoints.sqlite3")
            resume = False
            while True:
                run_id = str(uuid.uuid4())
                events = worker.run(
                    run_id, context="cli", messages=[{"id": run_id, "text": message}],
                    model=model or agent.model, resume=resume, history=None,
                )
                shown = ""
                while (event := await events.get())["type"] in ("step", "node", "token"):
                    if event["type"] == "step":
                        print(f"[{event['node']}]", file=sys.stderr)
                    elif event["type"] == "token":
                        shown += event["text"]
                        print(event["text"], end="", flush=True)
                worker.forget(run_id)
                if event["type"] == "error":
                    print(event["message"], file=sys.stderr)
                    return 1
                if event["type"] == "done":
                    if shown and shown == event["reply"]:
                        print()
                    else:
                        print(("\n" if shown else "") + event["reply"])
                    return 0
                print(event["question"])
                if not sys.stdin.isatty():
                    return 0
                try:
                    message, resume = input("> "), True
                except EOFError:  # nobody is there to answer
                    return 0
        except AgentError as error:
            print(error, file=sys.stderr)
            return 1
        finally:
            await worker.stop()


def stop_at_end_of_input(server) -> None:
    """A clean stop for a program that started the service, which needs no signals and also works when it crashes."""

    def wait() -> None:
        try:
            while os.read(0, 4096):
                pass
        except OSError:
            pass
        logging.getLogger("dock").info("The input has ended, stopping")
        server.should_exit = True

    threading.Thread(target=wait, daemon=True).start()


def serve(settings: Settings, until_input_ends: bool = False) -> None:
    import uvicorn

    from dock.server import check_token, create_app

    token = check_token(os.environ.pop("DOCK_TOKEN", None))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = create_app(settings, token)
    server = uvicorn.Server(uvicorn.Config(app, host=settings.host, port=settings.port, timeout_graceful_shutdown=5))
    if until_input_ends:
        stop_at_end_of_input(server)
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    if not server.started:
        raise SystemExit(3)


def main() -> None:
    parser = argparse.ArgumentParser(prog="dock")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="run the service").add_argument(
        "--until-input-ends", action="store_true", help="stop when the standard input is closed, for a program that starts the service"
    )
    commands.add_parser("check", help="load an agent and report problems").add_argument("id")
    once = commands.add_parser("run", help="send one message to an agent")
    once.add_argument("id")
    once.add_argument("message")
    once.add_argument("--model")
    for stream in (sys.stdout, sys.stderr):  # Windows would use an old character set for a pipe or a file
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    options = parser.parse_args()
    settings = Settings.from_env()
    if options.command == "serve":
        serve(settings, options.until_input_ends)
        return
    agent = find(settings, options.id)
    if options.command == "check":
        raise SystemExit(asyncio.run(check(settings, agent)))
    raise SystemExit(asyncio.run(run(settings, agent, options.message, options.model)))
