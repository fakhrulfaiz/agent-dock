"""dock serve | send | check | test | improve | run | new | bring | backup | restore | build | export | skills | docs"""

from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import json
import logging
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
from dock.cases import dollars
from dock.config import Settings, file_bytes, port
from dock.connections import through
from dock.process import AgentError, Worker
from dock.servers import Servers
from dock.terminal import use_tool
from dock.trials import LIKELY, Job, Side, Tested, attempt_all, packages_for, side_by_side, turns, two_sides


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
        print(f"Problem: {agent.needs()}")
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
    if needs := agent.needs():
        print(needs, file=sys.stderr)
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
        agent = agent.choosing(model)
        worker = Worker(agent, servers)

        given: list[dict] = []  # by the agent, for the message it works on

        def keep(file: dict) -> None:
            given.append(file)
            print(f"[{saved(file)}]", file=sys.stderr)

        async def allowed(wanted, arguments: dict) -> bool:
            """Without a terminal nobody can say yes."""
            shown = json.dumps(arguments, ensure_ascii=False, indent=2)
            yes = sys.stdin.isatty() and input(f"\n{agent.name} wants to use {wanted.original} of {wanted.server.name}:\n{shown}\nAllow it? (yes or no) > ")
            return str(yes).strip().lower() in ("y", "yes")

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
                    model=model or agent.model, resume=resume, history=None, attended=sys.stdin.isatty(), **({} if resume else data),
                )
                shown = ""
                while (event := await events.get())["type"] not in ("done", "interrupt", "error"):
                    if event["type"] == "step":
                        print(f"[{event['node']}]", file=sys.stderr)
                    elif event["type"] == "fenced":
                        print(event["text"], file=sys.stderr)
                    elif event["type"] == "site" and not event["answered"].done():
                        yes = input(f"\n{agent.name} wants to reach {event['host']}:{event['port']}, which is not on its list of sites.\nAllow it? (yes or no) > ")
                        if not event["answered"].done():
                            event["answered"].set_result(yes.strip().lower() in ("y", "yes"))
                    elif event["type"] == "call":
                        for file in await use_tool(worker, servers, run_id, event, allowed, message, Path(scratch), given, files):
                            keep(file)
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
                    if shown and shown.endswith(event["reply"]):
                        print()
                    else:
                        print(("\n" if shown else "") + event["reply"])
                    return 0
                choices = [choice["name"] for choice in (event.get("ask") or {}).get("choices", ())]
                print(f"{event['ask']['text']} ({' / '.join(choices)})" if choices else event["question"])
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


def _error_text(response, agent_id: str) -> str:
    try:
        if message := response.json().get("error"):
            return str(message)
    except ValueError:
        pass
    return {
        401: "The token in DOCK_TOKEN is not the one of that agent-dock",
        404: f"No agent '{agent_id}' there",
    }.get(response.status_code, f"agent-dock answered {response.status_code}")


def _print_round(entry: dict) -> None:
    status = "accepted" if entry.get("accepted") else "not accepted"
    best = entry.get("best")
    files = ", ".join(entry.get("files") or ())
    detail = f" ({best}{f': {files}' if files else ''})" if best else ""
    why = f" — {entry['why']}" if entry.get("why") else ""
    print(f"Round {entry['round']}: {status}{detail}{why}", flush=True)
    summary = ", ".join(
        f"{t['name']}: {t['result']['good']}/{t['result']['tries']}"
        for t in entry.get("tries", ())
        if t.get("result")
    )
    if summary:
        print(f"  {summary}", flush=True)


def improve(agent_id: str, rounds: int = 1, money: float = 2.0, apply: bool = False, *, poll_interval: float = 0.5) -> int:
    """Runs multi-round auto-improve via the HTTP API, prints progress, and optionally applies the winning changes."""
    import httpx

    from dock.past import WAY

    address = (os.environ.get("DOCK_URL") or f"http://127.0.0.1:{port()}").rstrip("/")

    def fail(text: str) -> int:
        print(text, file=sys.stderr)
        return 1

    if not (token := os.environ.get("DOCK_TOKEN")):
        return fail("DOCK_TOKEN must be set")

    base = f"/agents/{quote(agent_id, safe='')}"
    headers = {"Authorization": f"Bearer {token}", "A2A-Version": "1.0", WAY: "terminal"}
    try:
        with httpx.Client(base_url=address, headers=headers, timeout=httpx.Timeout(30, connect=10)) as client:
            if apply:
                existing = client.get(f"{base}/improve")
                if existing.status_code >= 400:
                    return fail(_error_text(existing, agent_id))
                existing_job = existing.json().get("job")
                if existing_job and not existing_job.get("running") and existing_job.get("best"):
                    found = client.get(f"{base}/ask/changes")
                    if found.status_code >= 400:
                        return fail(_error_text(found, agent_id))
                    body = found.json()
                    changes = body.get("changes") or []
                    if body.get("clash"):
                        return fail(f"{body['clash']} was changed in the agent meanwhile. Start over, so the coding agent sees it")
                    if changes:
                        saved = client.post(f"{base}/ask/save", json={"shown": {c["path"]: [c["version"], c["becomes"]] for c in changes}})
                        if saved.status_code >= 400:
                            return fail(_error_text(saved, agent_id))
                        print(f"Applied {len(changes)} file(s).")
                        return 0
            started = client.post(f"{base}/improve", json={"rounds": rounds, "money": money})
            if started.status_code >= 400:
                return fail(_error_text(started, agent_id))
            job = started.json()["job"]
            printed_rounds = 0
            last_doing = None
            try:
                while job["running"]:
                    history = job.get("history") or []
                    for entry in history[printed_rounds:]:
                        _print_round(entry)
                    printed_rounds = len(history)
                    doing = (job.get("round"), job.get("doing"))
                    if doing != last_doing and job.get("doing"):
                        print(f"[round {job['round']}/{job['rounds']}] {job['doing']}", flush=True)
                        last_doing = doing
                    time.sleep(poll_interval)
                    polled = client.get(f"{base}/improve")
                    if polled.status_code >= 400:
                        return fail(_error_text(polled, agent_id))
                    job = polled.json()["job"] or {"running": False, "history": history}
            except KeyboardInterrupt:
                with contextlib.suppress(httpx.HTTPError):
                    client.delete(f"{base}/improve", json={})
                print("\nStopped", file=sys.stderr)
                return 130

            for entry in (job.get("history") or [])[printed_rounds:]:
                _print_round(entry)
            if job.get("kept"):
                kept = job["kept"]
                print(f"Kept-back tests: {kept['before']} -> {kept['now']} of {kept['of']}")
            if job.get("best"):
                print(f"Best: {job['best']} (${job.get('spent', 0):.2f} of ${job.get('money', money):.2f})")
            elif job.get("why"):
                print(job["why"])

            found = client.get(f"{base}/ask/changes")
            if found.status_code >= 400:
                return fail(_error_text(found, agent_id))
            body = found.json()
            changes = body.get("changes") or []
            if changes:
                print("Changed files:")
                for change in changes:
                    print(f"  {change['path']}")
            has_win = bool(job.get("best")) or any(c["path"] != "lessons.md" for c in changes)
            if apply:
                if body.get("clash"):
                    return fail(f"{body['clash']} was changed in the agent meanwhile. Start over, so the coding agent sees it")
                if not changes or not has_win:
                    print("No winning improvement is waiting to apply.")
                    return 0
                saved = client.post(f"{base}/ask/save", json={"shown": {c["path"]: [c["version"], c["becomes"]] for c in changes}})
                if saved.status_code >= 400:
                    return fail(_error_text(saved, agent_id))
                print(f"Applied {len(changes)} file(s).")
            elif changes and has_win:
                print("Changes remain in the copy. Re-run with --apply to save them.")
            return 0
    except httpx.HTTPError:
        return fail(f"agent-dock does not answer at {address}")


async def test(settings: Settings, agent: Agent, compare: str | None = None, against: str | None = None, agents: str | None = None, practices: bool = False, times: int | None = None) -> int:
    """Its kept tests, each as a message of its own. With `compare`, on that side and on `against`. With `practices`, those that have answers, and nobody is asked."""
    from dock import cases, limits, practice
    from dock.prices import prices

    found, _ = cases.read(agent.directory)
    if not found:
        raise SystemExit(f"{agent.name} has no tests yet. They are in {cases.FILE} in its folder")
    if practices:
        if why := practice.lacks(agent):
            raise SystemExit(why)
        if not (found := [one for one in found if one.practice]):
            raise SystemExit(f"No test of {agent.name} has answers to practice with. Keep one from a run on the page")
    settings.prepare_state()
    limits.book.open(settings.state_dir)
    prices.open(settings.state_dir)
    through.translator.home = settings.state_dir / "litellm"
    servers = Servers(settings.idle_seconds, lambda agent_id: load_agent(settings.agents_dir, agent_id))
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
            if agents:
                others = [one.strip() for one in agents.split(",") if one.strip()]
                return await beside(agent, Job.of(found, side_by_side(settings.agents_dir, agent, others), times=times, tests=True), servers, Path(scratch))
            if compare:
                return await compared(agent, Job.of(found, sides_of(settings, agent, servers, Path(scratch), compare, against or "now"), times=times, tests=True), servers, Path(scratch))
            [tests] = Job.of(found, [Side()], practices, times, tests=True).tested
            for one in tests:
                await attempt_all(agent, one.tries, Path(scratch), servers)
                print("\n".join(lines_of(one)), flush=True)
    finally:
        await servers.close()
        await through.close()
    passed = sum(one.passed for one in tests)
    print(f"{passed} of {len(tests)} passed")
    return 0 if passed == len(tests) else 1


def lines_of(one: Tested) -> list[str]:
    """What happened with one test: a line for it, and below it what is worth knowing."""
    many = len(one.tries) > 1
    lines = [f"{'ok    ' if one.passed else 'failed'}  {' '.join(one.case.message.split())[:100]}{f'  ({one.good} of {len(one.tries)} passed)' if many else ''}"]
    for number, result in enumerate(one.tries, 1):
        before = f"{number}: " if many else ""
        lines += [f"        {before}{why}" for why in result.wrong]
        if not result.wrong and result.verdict and result.verdict.reason:
            lines.append(f"        {before}The judge says yes: {result.verdict.reason}")
        elif many and not result.wrong:
            lines.append(f"        {before}passed")
        if result.held:
            lines.append(f"        {before}Not used, because it asks a person first: {', '.join(result.held)}")
    return lines


def sides_of(settings: Settings, agent: Agent, servers: Servers, root: Path, *said: str) -> list[Side]:
    """`3`, `now` or `change`, and a model after @, such as now@deepseek-v4-pro."""
    from dock.files import FileProblem
    from dock.helper import Helper

    asked = []
    for text in said:
        name, _, model = text.partition("@")
        name, _, without = name.partition("-")
        if without not in ("", "unchecked"):
            raise FileProblem(f"'{text}' is no side. After - only unchecked can come")
        if name not in ("", "now", "change") and not name.isdecimal():
            raise FileProblem(f"'{text}' is no side. Use the number of a version, now or change, with @ and a model after it if you like")
        asked.append({**({"version": int(name)} if name.isdecimal() else {"changed": True} if name == "change" else {}), **({"model": model} if model else {}), **({"unchecked": True} if without else {})})
    helper = Helper(settings, None, None, servers)
    return two_sides(settings.state_dir, agent, asked, lambda one: helper.changes(one)["changes"], helper.copy_of(agent), root)


def named(side: Side) -> str:
    return f"{'the change' if side.changed else f'version {side.version}'}{f' with {side.model}' if side.model else ''}{', unchecked' if side.unchecked else ''}"


async def compared(agent: Agent, job: Job, servers: Servers, scratch: Path) -> int:
    judged = sum(bool(one.case.judge) for one in job.results)
    print(f"This sends {len(job.results)} messages{f', and asks a model to judge up to {judged} replies' if judged else ''}. Ctrl+C stops it.", flush=True)
    first, second = map(named, job.sides)
    async with packages_for(agent, job.sides):
        for one, other in zip(*job.tested):
            await attempt_all(agent, turns((one, other)), scratch, servers)
            mark = "same  " if one.passed == other.passed else "better" if other.passed else "worse "
            print(f"{mark}  {' '.join(one.case.message.split())[:100]}\n        {first}: {outcome(one)}\n        {second}: {outcome(other)}", flush=True)
    [one, other] = job.for_page()["sides"]
    for side, found in ((first, one), (second, other)):
        known = [f"{found[name]:,.1f} seconds" if name == "seconds" else f"{found[name]:,} tokens" for name in ("seconds", "tokens") if found[name] is not None]
        print(f"{side}: {found['passed']} of {found['of']} passed{f", {found['good']} of {found['tries']} tries" if found['tries'] > found['of'] else ''}{''.join(f', {text}' for text in known)}{', $' + dollars(found['cost']['amount']) if found['cost'] else ''}")
    if one["good"] != other["good"] and job.chance > LIKELY:
        print("This difference can be chance. --times sends each test more often")
    return 1 if other["passed"] < one["passed"] else 0


async def beside(agent: Agent, job: Job, servers: Servers, scratch: Path) -> int:
    """The same tests for several agents, and a table at the end."""
    print(f"This sends {len(job.results)} messages. Ctrl+C stops it.", flush=True)
    names = [(side.agent or agent).name for side in job.sides]
    for tests in zip(*job.tested):
        await attempt_all(agent, turns(tests), scratch, servers)
        print("\n".join([" ".join(tests[0].case.message.split())[:100], *(f"        {name}: {outcome(one)}" for name, one in zip(names, tests))]), flush=True)
    rows = [("", "right", "model calls", "tokens", "dollars", "seconds")]
    for name, found in zip(names, job.for_page()["sides"]):
        said = lambda value, how=",": "?" if value is None else format(value, how)  # noqa: E731
        rows.append((name, f"{found['passed']} of {found['of']}", said(found["requests"]), said(found["tokens"]), dollars(found["cost"]["amount"]) if found["cost"] else "?", said(found["seconds"], ",.1f")))
    wide = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    print("\n" + "\n".join("  ".join(cell.ljust(wide[0]) if i == 0 else cell.rjust(wide[i]) for i, cell in enumerate(row)).rstrip() for row in rows))
    return 0


def outcome(one: Tested) -> str:
    """How one test went on one side, in a line."""
    many = f" ({one.good} of {len(one.tries)})" if len(one.tries) > 1 else ""
    seconds = [result.seconds for result in one.tries if result.seconds is not None]
    return f"{'passed' if one.passed else 'failed'}{many}{f', {sum(seconds):,.1f} seconds' if seconds else ''}{'' if one.passed else f'. {one.why()}'}"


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
    """The starter of `dock new`: a template, or the one to begin with code, by the name of a framework or by its own."""
    from dock.kinds import KINDS, STARTERS

    return next(s.id for s, kind in STARTERS if s.id == framework and s.form == "template" or s.blank and (s.id == framework or kind is KINDS.get(framework)))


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
    making.put_in_place(settings.agents_dir, agent_id, lambda folder: (bring.bring_linked if options.stay else bring.bring)(place, folder, agent_id, options.name or agent_id))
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


def parser() -> argparse.ArgumentParser:
    from dock import knowledge
    from dock.kinds import STARTERS

    p = argparse.ArgumentParser(prog="dock")
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="run the service").add_argument(
        "--until-input-ends", action="store_true", help="stop when the standard input is closed, for a program that starts the service"
    )
    commands.add_parser("check", help="load an agent and report problems").add_argument("id")
    testing = commands.add_parser("test", help="send an agent the messages in its tests.yaml and check the replies")
    testing.add_argument("id")
    testing.add_argument("--compare", metavar="SIDE", help="run them on two sides: this one, and the agent as it is now. A side is the number of a version, now, or change for the one that is not saved, "
                         "and may have a model after it, such as 3 or now@deepseek-v4-pro. now-unchecked is without the check of its answers. Ends with 1 when the second side passes fewer tests")
    testing.add_argument("--times", type=int, choices=range(1, 21), metavar="1-20", help="send each test at least so often")
    testing.add_argument("--practice", action="store_true", help="with the kept answers of models and tools: free, without keys, and no tool runs. Only tests that have them")
    testing.add_argument("--agents", metavar="IDS", help="send the same tests to these agents too, such as writer,planner, and show all side by side")
    testing.add_argument("--with", dest="against", metavar="SIDE", help="with --compare: the second side, when it is not the agent as it is now")
    improving_cmd = commands.add_parser("improve", help="automatically improve a harness on its tests")
    improving_cmd.add_argument("agent")
    improving_cmd.add_argument("--rounds", type=int, default=1, help="maximum rounds (1 to 5)")
    improving_cmd.add_argument("--money", type=float, default=2.0, help="budget limit in US dollars")
    improving_cmd.add_argument("--apply", action="store_true", help="save the winning changes to the agent")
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
    making = commands.add_parser("new", help="make a working agent to build on: a small one of a framework, or a template")
    making.add_argument("framework", choices=[*knowledge.frameworks(), *(s.id for s, kind in STARTERS if s.group or s.form == "template")])
    making.add_argument("id")
    making.add_argument("--name")
    bringing = commands.add_parser("bring", help="copy an agent's code from a folder or a Git address into the agents folder")
    bringing.add_argument("folder", help="a folder on this computer, or an address such as https://github.com/someone/agents")
    bringing.add_argument("id")
    bringing.add_argument("--name")
    bringing.add_argument("--folder", dest="inside", help="the folder in the repository that has the agent")
    bringing.add_argument("--yes", action="store_true", help="do not ask before copying from a Git address")
    bringing.add_argument("--stay", action="store_true", help="use the code in its folder on this computer, without copying it")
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
    skills_cmd = commands.add_parser("skills", help="copy the skills for coding agents into a folder, or --list to see all bundled skills and topic guides")
    skills_cmd.add_argument("folder", nargs="?")
    skills_cmd.add_argument("--list", action="store_true", dest="list_only", help="list all skills, topic guides, and built-in capabilities")
    reading = commands.add_parser("docs", help="search the official documentation of a framework, or read one page")
    reading.add_argument("framework", metavar="source", help="a framework, or a name from DOCK_DOCS; any library with --context7")
    reading.add_argument("--context7", action="store_true", help="ask Context7 instead, which gets your words; needs DOCK_CONTEXT7=1")
    reading.add_argument("words", nargs="+", help="what to look for, or the address of a page")
    return p


def command() -> None:
    from dock import knowledge

    for stream in (sys.stdout, sys.stderr):  # Windows would use an old character set for a pipe or a file
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    p = parser()
    options = p.parse_args()
    if options.command == "send":
        raise SystemExit(send(options.id, options.message, options.conversation, options.file))
    if options.command == "improve":
        raise SystemExit(improve(options.agent, options.rounds, options.money, options.apply))
    if options.command == "docs":
        return docs(options)
    if options.command == "skills":
        if options.list_only or not options.folder:
            print("Skills:")
            for one in knowledge.every():
                print(f"  {one['id'] or 'agent-dock':16} {one['about']}")
            print("\nTopic guides:")
            for name, title in knowledge.topics().items():
                print(f"  {name:16} {title}")
            print("\nBuilt into Agent dock:")
            for item in knowledge.BUILT_IN:
                print(f"  - {item}")
            return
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
        if options.against and not options.compare:
            p.error("--with needs --compare")
        if options.agents and options.compare:
            p.error("Use --agents or --compare, not both")
        if options.practice and (options.agents or options.compare):
            p.error("--practice does not compare")
        try:
            raise SystemExit(asyncio.run(test(settings, agent, options.compare, options.against, options.agents, options.practice, options.times)))
        except KeyboardInterrupt:
            raise SystemExit(130) from None
    if options.command == "check":
        raise SystemExit(asyncio.run(check(settings, agent)))
    raise SystemExit(asyncio.run(run(settings, agent, options.message, options.model, options.file)))
