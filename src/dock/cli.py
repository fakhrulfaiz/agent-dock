"""dock serve | check | run | new | bring | skills | docs"""

from __future__ import annotations

import json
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
from dock.connections import through
from dock.process import AgentError, Worker
from dock.servers import Servers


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
            await through.close()
    if missing:
        print(f"Problem: {agent.name} needs {missing}")
        return 1
    print("OK")
    return 0


async def run(settings: Settings, agent: Agent, message: str, model: str | None) -> int:
    if model is not None and not agent.offers(model):
        print(f"{agent.name} does not offer the model '{model}'", file=sys.stderr)
        return 1
    if missing := agent.missing_variable():
        print(f"{agent.name} needs {missing}", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        servers = Servers(settings.idle_seconds)
        worker = Worker(agent, servers)

        async def tool(run_id: str, event: dict) -> None:
            """Uses a tool of an MCP server, after a yes when it needs one. Without a terminal nobody can say yes."""
            wanted = worker.tools.get(event["name"])
            if wanted is None:
                worker.answer(run_id, event["id"], False, "There is no such tool")
                return
            if wanted.asks:
                shown = json.dumps(event["arguments"], ensure_ascii=False, indent=2)
                yes = sys.stdin.isatty() and input(f"\n{agent.name} wants to use {wanted.original} of {wanted.server.name}:\n{shown}\nAllow it? (yes or no) > ")
                if str(yes).strip().lower() not in ("y", "yes"):
                    worker.answer(run_id, event["id"], False, "The person did not allow this. Do not try it again in another way")
                    return
            worker.answer(run_id, event["id"], *await servers.call(agent.directory, wanted, event["arguments"]))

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
                while (event := await events.get())["type"] not in ("done", "interrupt", "error"):
                    if event["type"] == "step":
                        print(f"[{event['node']}]", file=sys.stderr)
                    elif event["type"] == "call":
                        await tool(run_id, event)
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
            await servers.close()
            await through.close()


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


def new(settings: Settings, options) -> None:
    from dock import making

    agent_id = making.free_id(settings.agents_dir, options.id)
    making.create(settings.agents_dir, agent_id, blank(options.framework), {"name": options.name or agent_id})
    print(settings.agents_dir / agent_id)


def blank(framework: str) -> str:
    """The starter to begin with code, by the name of a framework or by its own."""
    from dock.kinds import KINDS, STARTERS

    return next(s.id for s, kind in STARTERS if s.blank and (s.id == framework or kind is KINDS.get(framework)))


def bring_in(settings: Settings, options) -> None:
    from dock import bring, making

    agent_id, place = making.free_id(settings.agents_dir, options.id), bring.found_folder(str(Path(options.folder).expanduser().resolve()), settings)
    making.put_in_place(settings.agents_dir, agent_id, lambda folder: bring.bring(place, folder, agent_id, options.name or agent_id))
    print(settings.agents_dir / agent_id)
    print(f"Next: uv run dock check {agent_id}")


def docs(options) -> None:
    from dock import knowledge

    words = " ".join(options.words)
    if options.context7:
        print(asyncio.run(knowledge.context7(options.framework, words)))
        return
    if words.startswith("https://"):
        start: int | None = 0
        while start is not None:
            part = asyncio.run(knowledge.read(options.framework, words, start))
            print(part["text"], end="")
            start = part.get("next")
        print()
        return
    found = asyncio.run(knowledge.search(options.framework, words))
    for page in found:
        print(f"{page['title']}\n  {page['page']}" + (f"\n  {page['about']}" if page["about"] else ""))
    if not found:
        print("Nothing found. Try other words", file=sys.stderr)
        raise SystemExit(1)


def main() -> None:
    from dock.files import FileProblem

    try:
        command()
    except FileProblem as problem:
        raise SystemExit(str(problem)) from None


def command() -> None:
    from dock import knowledge
    from dock.kinds import STARTERS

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
    making = commands.add_parser("new", help="make a small working agent to build on")
    making.add_argument("framework", choices=[*knowledge.frameworks(), *(s.id for s, kind in STARTERS if s.group)])
    making.add_argument("id")
    making.add_argument("--name")
    bringing = commands.add_parser("bring", help="copy a folder with an agent's code into the agents folder")
    bringing.add_argument("folder")
    bringing.add_argument("id")
    bringing.add_argument("--name")
    commands.add_parser("skills", help="copy the skills for coding agents into a folder, such as ~/.claude/skills").add_argument("folder")
    reading = commands.add_parser("docs", help="search the official documentation of a framework, or read one page")
    reading.add_argument("framework", metavar="source", help="a framework, or a name from DOCK_DOCS; any library with --context7")
    reading.add_argument("--context7", action="store_true", help="ask Context7 instead, which gets your words; needs DOCK_CONTEXT7=1")
    reading.add_argument("words", nargs="+", help="what to look for, or the address of a page")
    for stream in (sys.stdout, sys.stderr):  # Windows would use an old character set for a pipe or a file
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    options = parser.parse_args()
    if options.command == "docs":
        return docs(options)
    if options.command == "skills":
        for place in knowledge.install(Path(options.folder).expanduser()):
            print(place)
        return
    settings = Settings.from_env()
    if options.command in ("check", "run") and os.environ.get("DOCK_TOKEN"):  # it opens the keys that were set on the page
        from dock.keys import keys

        keys.open(settings.state_dir, os.environ["DOCK_TOKEN"])
    if options.command == "new":
        return new(settings, options)
    if options.command == "bring":
        return bring_in(settings, options)
    if options.command == "serve":
        serve(settings, options.until_input_ends)
        return
    agent = find(settings, options.id)
    if options.command == "check":
        raise SystemExit(asyncio.run(check(settings, agent)))
    raise SystemExit(asyncio.run(run(settings, agent, options.message, options.model)))
