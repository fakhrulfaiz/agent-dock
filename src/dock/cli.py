"""dock serve | send | check | test | run | new | bring | backup | restore | build | export | skills | docs"""

from __future__ import annotations

import json
import argparse
import asyncio
import logging
import base64
import os
import re
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from dock import attachments, forms
from dock.agents import Agent, load_agent
from dock.cases import Case
from dock.config import Settings, file_bytes, port
from dock.connections import through
from dock.process import AgentError, Worker
from dock.servers import Servers
from dock.team import TEAM
from dock.trials import Result, ask_agent, attempt_all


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


def opened(paths: list[str]) -> list[dict]:
    """The files of --file, as they are sent with a message. Raises attachments.Refused."""
    files = []
    for path in map(Path, paths):
        try:
            files.append(attachments.made(path.name, "", path.expanduser().read_bytes()))
        except OSError as problem:
            raise attachments.Refused(f"There is no file {path}" if isinstance(problem, FileNotFoundError) else f"{path} could not be read") from None
    return files


def saved(file: dict) -> str:
    """Puts a file of an agent into the current folder, and never in the place of another."""
    name = re.sub(r'[<>:"|?*]', "_", file["name"]).lstrip(".") or "file"
    for number in range(1, 1000):
        path = Path(name if number == 1 else f"{Path(name).stem}-{number}{Path(name).suffix}")
        try:
            with path.open("xb") as target:
                target.write(file["data"])
            return str(path)
        except FileExistsError:
            continue
    raise attachments.Refused(f"There are too many files with the name {name} here")


async def run(settings: Settings, agent: Agent, message: str, model: str | None, paths: list[str] = ()) -> int:
    if model is not None and not agent.offers(model):
        print(f"{agent.name} does not offer the model '{model}'", file=sys.stderr)
        return 1
    if missing := agent.missing_variable():
        print(f"{agent.name} needs {missing}", file=sys.stderr)
        return 1
    try:
        files = opened(paths)
        attachments.total(files, file_bytes())
        attachments.check(agent, files)
    except attachments.Refused as problem:
        print(problem, file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        servers = Servers(settings.idle_seconds, lambda agent_id: load_agent(settings.agents_dir, agent_id))
        worker = Worker(agent, servers)

        given: list[dict] = []  # by the agent, for the message it works on

        def keep(file: dict) -> None:
            given.append(file)
            print(f"[{saved(file)}]", file=sys.stderr)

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
            if wanted.server is TEAM:
                asked = Result(Case(message), sent=files, given=[*given])
                worker.answer(run_id, event["id"], *await ask_agent(agent, wanted.original, event, asked, Path(scratch), servers))
                for file in asked.given[len(given):]:
                    keep(file)
                return
            worker.answer(run_id, event["id"], *await servers.call(agent.directory, wanted, event["arguments"]))

        try:
            await worker.start(Path(scratch) / "checkpoints.sqlite3")
            resume = False
            try:
                data = forms.taken(agent, message)
            except ValueError as problem:
                print(problem, file=sys.stderr)
                return 1
            sent = []
            for entry, file in zip(await asyncio.to_thread(attachments.save, worker.files / "cli", files, "person"), files):
                sent.append(attachments.for_process(entry, await worker.place(worker.files / "cli" / entry["stored"]), file["data"]))
            while True:
                run_id = str(uuid.uuid4())
                events = worker.run(
                    run_id, context="cli", messages=[{"id": run_id, "text": message, **({"files": sent} if sent and not resume else {})}],
                    model=model or agent.model, resume=resume, history=None, **({} if resume else data),
                )
                shown = ""
                while (event := await events.get())["type"] not in ("done", "interrupt", "error"):
                    if event["type"] == "step":
                        print(f"[{event['node']}]", file=sys.stderr)
                    elif event["type"] == "call":
                        await tool(run_id, event)
                    elif event["type"] == "file" and (file := await worker.take(run_id, event, len(given))):
                        keep(file)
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
        except (AgentError, attachments.Refused) as error:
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


def send(agent_id: str, message: str, conversation: str | None, paths: list[str] = ()) -> int:
    """A message to an agent of a service that runs, as a timer sends it. The run shows on the page like any other."""
    import httpx

    from dock.past import WAY

    address = (os.environ.get("DOCK_URL") or f"http://127.0.0.1:{port()}").rstrip("/")

    def fail(text: str) -> int:
        print(text, file=sys.stderr)
        return 1

    if not (token := os.environ.get("DOCK_TOKEN")):
        return fail("DOCK_TOKEN must be set")
    try:
        files = [{"raw": base64.b64encode(file["data"]).decode(), "filename": file["name"], "mediaType": file["type"]} for file in opened(paths)]
    except attachments.Refused as problem:
        return fail(str(problem))
    asked = {"message": {"messageId": str(uuid.uuid4()), "contextId": conversation or str(uuid.uuid4()), "role": "ROLE_USER", "parts": [{"text": message}, *files]}}
    try:
        answer = httpx.post(
            f"{address}/agents/{quote(agent_id, safe='')}/a2a", json={"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": asked},
            headers={"Authorization": f"Bearer {token}", "A2A-Version": "1.0", WAY: "terminal"}, timeout=httpx.Timeout(None, connect=10),
        )
    except httpx.HTTPError:
        return fail(f"agent-dock does not answer at {address}")
    if answer.status_code != 200:
        return fail({401: "The token in DOCK_TOKEN is not the one of that agent-dock", 404: f"No agent '{agent_id}' there"}.get(answer.status_code, f"agent-dock answered {answer.status_code}"))
    found = answer.json()
    if "error" in found:
        return fail(found["error"].get("message", "The message was not accepted"))
    task = found["result"]["task"]
    state, said = task["status"]["state"], "".join(p.get("text", "") for p in task["status"].get("message", {}).get("parts", []))
    if state == "TASK_STATE_COMPLETED":
        for part in (p for a in task.get("artifacts", []) for p in a["parts"] if p.get("url")):  # they open with the token
            print(f"[{part.get('filename', 'file')}] {part['url']}", file=sys.stderr)
        print("".join(p.get("text", "") for a in task.get("artifacts", []) for p in a["parts"]))
        return 0
    if state == "TASK_STATE_INPUT_REQUIRED":  # a person can answer on the page
        print(said)
        return 2
    return fail(said or "The run did not finish")


async def test(settings: Settings, agent: Agent) -> int:
    """Its kept tests, each as a message of its own."""
    from dock import cases, limits
    from dock.prices import prices

    found, _ = cases.read(agent.directory)
    if not found:
        raise SystemExit(f"{agent.name} has no tests yet. They are in {cases.FILE} in its folder")
    settings.prepare_state()
    limits.book.open(settings.state_dir)
    prices.open(settings.state_dir)
    servers, results = Servers(settings.idle_seconds, lambda agent_id: load_agent(settings.agents_dir, agent_id)), [Result(one) for one in found]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        try:
            for result in results:
                await attempt_all(agent, [result], Path(scratch), servers)
                about = result.for_page()
                print(f"{'ok    ' if about['passed'] else 'failed'}  {' '.join(result.case.message.split())[:100]}", *([f"        {about['why']}"] if about["why"] else []), sep="\n", flush=True)
        finally:
            await servers.close()
            await through.close()
    passed = sum(result.for_page()["passed"] for result in results)
    print(f"{passed} of {len(results)} passed")
    return 0 if passed == len(results) else 1


def app(settings: Settings, options) -> int:
    """Tokens for apps, also while the service runs."""
    from dock.apps import Apps

    settings.prepare_state()
    apps = Apps(settings.state_dir)
    if options.what == "add":
        for agent_id in options.agents:
            if load_agent(settings.agents_dir, agent_id) is None:
                print(f"There is no agent {agent_id}", file=sys.stderr)
                return 1
        print(f"The token of {options.name}, which is shown only now:\n{apps.add(options.name, options.agents)[1]}")
    elif options.what == "remove":
        if not apps.remove(options.id):
            print("There is no such app. See dock app list", file=sys.stderr)
            return 1
        print("Its token opens nothing any more")
    else:
        for one in apps.listed():
            print(f"{one['id']}  {one['name']}  ({', '.join(one['agents'])})")
    return 0


def new(settings: Settings, options) -> None:
    from dock import making

    agent_id = making.free_id(settings.agents_dir, options.id)
    making.create(settings.agents_dir, agent_id, blank(options.framework), {"name": options.name or agent_id})
    print(settings.agents_dir / agent_id)


def blank(framework: str) -> str:
    """The starter to begin with code, by the name of a framework or by its own."""
    from dock.kinds import KINDS, STARTERS

    return next(s.id for s, kind in STARTERS if s.blank and (s.id == framework or kind is KINDS.get(framework)))


def bring_in(settings: Settings, options) -> int | None:
    from dock import bring, making, repositories
    from dock.files import FileProblem

    agent_id = making.free_id(settings.agents_dir, options.id)
    if "://" in options.folder or not Path(options.folder).expanduser().exists() and re.match(r"[\w-]+(\.[\w-]+)+/", options.folder):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
            place = repositories.Repositories(Path(scratch) / "code")
            seen = asyncio.run(place.look(options.folder, None, options.inside))
            if not seen["agent"]:
                raise FileProblem(f"{seen['problem']} with --folder:\n" + "\n".join(f"  {name}" for name in seen["folders"]) if seen["folders"] else seen["problem"])
            told(seen)
            if not options.yes and not sure(f"Copy this into {settings.agents_dir / agent_id}?"):
                print("Nothing was copied.")
                return 1
            making.put_in_place(settings.agents_dir, agent_id, lambda folder: place.make(seen["looked"], folder, agent_id, options.name or agent_id))
        print(settings.agents_dir / agent_id)
        print(f"Next: uv run dock check {agent_id}. This installs the packages and runs its code as you.")
        return None
    place = bring.found_folder(str(Path(options.folder).expanduser().resolve()), settings)
    making.put_in_place(settings.agents_dir, agent_id, lambda folder: bring.bring(place, folder, agent_id, options.name or agent_id))
    print(settings.agents_dir / agent_id)
    print(f"Next: uv run dock check {agent_id}")


def back_up(settings: Settings, options) -> None:
    from dock import backup

    target = Path(options.file or f"agent-dock-{time.strftime('%Y%m%d-%H%M%S')}.zip").expanduser().resolve()
    agents = backup.save(settings, target)
    print(f"{target}  ({target.stat().st_size / 1024 / 1024:,.1f} MB, {len(agents)} agents with their conversations)")
    print("Keep it in a safe place: it has all your conversations. The keys in it only open with the same DOCK_TOKEN, which is not in the file.")


def put_back(settings: Settings, options) -> int | None:
    from dock import backup

    file = Path(options.file).expanduser().resolve()
    settings.prepare_state()
    lock = settings.claim_state()  # not while agent-dock works with these files
    try:
        seen = backup.what(settings, file)
        print(f"A backup of {time.strftime('%Y-%m-%d %H:%M', time.localtime(seen['made']))} with {len(seen['agents'])} agents: {', '.join(seen['agents']) or 'none'}")
        if seen["replaced"]:
            print(f"It replaces these agents in {settings.agents_dir}: {', '.join(seen['replaced'])}")
        if seen["conversations"]:
            print(f"It replaces the conversations and keys in {settings.state_dir}")
        if not options.yes and not sure("Put it back? What it replaces is kept aside."):
            print("Nothing was changed.")
            return 1
        aside = backup.restore(settings, file)
    finally:
        lock.close()
    print("Done. Start agent-dock with the same DOCK_TOKEN as before. The packages of agents are installed again with the first message.")
    if aside:
        print(f"What was here before is in {aside}")


def told(seen: dict) -> None:
    """What a person wants to know of code of others before it is among the agents."""
    agent = seen["agent"]
    print(f"{seen['address']} at {seen['commit'][:12]}{', folder ' + seen['folder'] if seen['folder'] else ''}\n")
    for title, lines in (
        ("Files", [f"{f['path']}  ({f['size']:,} bytes)" for f in seen["files"]]), ("Packages it installs", agent["packages"]),
        ("Keys it gets", [f"{e['name']}{'' if e['set'] else '  (not set)'}" for e in agent["env"]]), ("Keys that its example of a .env file also names", agent["may_need"]), ("Commands it runs", agent["runs"]),
    ):
        if lines:
            print("\n".join([title, *(f"  {line}" for line in lines), ""]))
    if seen["problem"]:
        print(f"{seen['problem']}\n")


def sure(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def build(settings: Settings, options) -> int:
    from dock import packing

    return packing.build(settings, options.agents, options.tag, options.base, options.platform)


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
    commands.add_parser("test", help="send an agent the messages in its tests.yaml and check the replies").add_argument("id")
    once = commands.add_parser("run", help="send one message to an agent")
    once.add_argument("id")
    once.add_argument("message")
    once.add_argument("--model")
    once.add_argument("--file", action="append", default=[], help="a file to send with it; can be used several times. Files of the reply are saved in the current folder")
    sending = commands.add_parser("send", help="send one message to an agent of a service that runs, for example from a timer")
    sending.add_argument("id")
    sending.add_argument("message")
    sending.add_argument("--conversation", help="a name of your own, to go on with the same conversation each time")
    sending.add_argument("--file", action="append", default=[], help="a file to send with it; can be used several times")
    apps = commands.add_parser("app", help="tokens for apps, each for chosen agents only").add_subparsers(dest="what", required=True)
    adding = apps.add_parser("add", help="make a token")
    adding.add_argument("name")
    adding.add_argument("agents", nargs="+")
    apps.add_parser("list", help="the apps, without their tokens")
    apps.add_parser("remove", help="switch a token off").add_argument("id")
    making = commands.add_parser("new", help="make a small working agent to build on")
    making.add_argument("framework", choices=[*knowledge.frameworks(), *(s.id for s, kind in STARTERS if s.group)])
    making.add_argument("id")
    making.add_argument("--name")
    bringing = commands.add_parser("bring", help="copy an agent's code from a folder or a Git address into the agents folder")
    bringing.add_argument("folder", help="a folder on this computer, or an address such as https://github.com/someone/agents")
    bringing.add_argument("id")
    bringing.add_argument("--name")
    bringing.add_argument("--folder", dest="inside", help="the folder in the repository that has the agent")
    bringing.add_argument("--yes", action="store_true", help="do not ask before copying from a Git address")
    saving = commands.add_parser("backup", help="write all agents, conversations and saved keys into one file")
    saving.add_argument("file", nargs="?", help="the new file; without it, one with the date in this folder")
    returning = commands.add_parser("restore", help="put a backup back, here or on another computer")
    returning.add_argument("file")
    returning.add_argument("--yes", action="store_true", help="do not ask first")
    packing = commands.add_parser("build", help="make a Docker image with chosen agents and their packages in it")
    packing.add_argument("agents", nargs="+", metavar="agent")
    packing.add_argument("--tag", required=True, help="the name of the image, such as my-agents")
    packing.add_argument("--base", help="an image of your own to begin with; it must start FROM agent-dock")
    packing.add_argument("--platform", help="for a server with another processor, such as linux/amd64")
    exporting = commands.add_parser("export", help="write a LangGraph agent into a folder, for LangGraph's own server or Aegra")
    exporting.add_argument("id")
    exporting.add_argument("folder")
    commands.add_parser("prepare", help="used by dock build inside the image: installs what the agents need").add_argument("programs", nargs="*")
    commands.add_parser("skills", help="copy the skills for coding agents into a folder, such as ~/.claude/skills").add_argument("folder")
    reading = commands.add_parser("docs", help="search the official documentation of a framework, or read one page")
    reading.add_argument("framework", metavar="source", help="a framework, or a name from DOCK_DOCS; any library with --context7")
    reading.add_argument("--context7", action="store_true", help="ask Context7 instead, which gets your words; needs DOCK_CONTEXT7=1")
    reading.add_argument("words", nargs="+", help="what to look for, or the address of a page")
    for stream in (sys.stdout, sys.stderr):  # Windows would use an old character set for a pipe or a file
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    options = parser.parse_args()
    if options.command == "send":
        raise SystemExit(send(options.id, options.message, options.conversation, options.file))
    if options.command == "docs":
        return docs(options)
    if options.command == "skills":
        for place in knowledge.install(Path(options.folder).expanduser()):
            print(place)
        return
    settings = Settings.from_env()
    if options.command in ("check", "run", "test") and os.environ.get("DOCK_TOKEN"):  # it opens the keys that were set on the page
        from dock.keys import keys

        keys.open(settings.state_dir, os.environ["DOCK_TOKEN"])
    if options.command == "app":
        raise SystemExit(app(settings, options))
    if options.command == "build":
        raise SystemExit(build(settings, options))
    if options.command == "export":
        from dock import packing

        target = Path(options.folder).expanduser().resolve()
        for note in packing.export(settings.agents_dir, options.id, target):
            print(f"Note: {note}")
        print(f"{target}\nNext: put the keys into {target / '.env'}")
        return
    if options.command == "prepare":
        from dock import packing

        return asyncio.run(packing.prepare(settings, options.programs))
    if options.command == "new":
        return new(settings, options)
    if options.command == "bring":
        return bring_in(settings, options)
    if options.command == "backup":
        return back_up(settings, options)
    if options.command == "restore":
        raise SystemExit(put_back(settings, options))
    if options.command == "serve":
        serve(settings, options.until_input_ends)
        return
    agent = find(settings, options.id)
    if options.command == "test":
        raise SystemExit(asyncio.run(test(settings, agent)))
    if options.command == "check":
        raise SystemExit(asyncio.run(check(settings, agent)))
    raise SystemExit(asyncio.run(run(settings, agent, options.message, options.model, options.file)))
