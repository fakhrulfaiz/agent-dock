"""Says a request to a model in another provider's words, with LiteLLM. Runs in an environment of its own, see dock.translating and docs/design/model-swap.md.

It gets what an agent sent in the form of OpenAI's newer API, of Anthropic or of Gemini, asks agent-dock with it as a plain chat request, and gives the answer back in the
form it came in. It never has a key: agent-dock adds that to the chat request. One line on stdout says the port. Started with the token that a request must have.
"""

import asyncio
import json
import os
import sys

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"  # it would get a list from the internet

import litellm  # noqa: E402
from aiohttp import web  # noqa: E402
from litellm.anthropic_interface import messages  # noqa: E402
from litellm.google_genai import main as gemini  # noqa: E402

litellm.telemetry, litellm.suppress_debug_info, litellm.drop_params = False, True, True
MOST = 64 * 1024 * 1024
OF_GEMINI = {"contents", "generationConfig", "tools", "systemInstruction", "toolConfig"}


def plain(piece):
    return piece if isinstance(piece, dict | list) else piece.model_dump(mode="json", exclude_none=True)


async def asked(form: str, stream: bool, model: str, body: dict, to: dict):
    """`hosted_vllm` is a provider that only knows chat requests, at any address."""
    to = {"model": f"hosted_vllm/{model}", "api_base": to["address"], "api_key": to["token"], "num_retries": 0, "timeout": 3600}
    body = {name: value for name, value in body.items() if name != "model" and value is not None}
    if form == "responses":
        return await litellm.aresponses(**body, **to, use_chat_completions_api=True)
    if form == "messages":
        return await messages.acreate(**body, **to)
    body = {{"system_instruction": "systemInstruction", "generation_config": "generationConfig", "tool_config": "toolConfig"}.get(k, k): v for k, v in body.items()}
    more = {name: body[name] for name in ("tools", "systemInstruction", "toolConfig") if name in body}
    ask = gemini.agenerate_content_stream if stream else gemini.agenerate_content
    return await ask(contents=body["contents"], config=body.get("generationConfig"), **more, **to)


def event(form: str, piece) -> bytes:
    if isinstance(piece, bytes | str):
        return piece if isinstance(piece, bytes) else piece.encode()
    piece = plain(piece)
    return (f"event: {piece['type']}\n" if form == "responses" else "").encode() + f"data: {json.dumps(piece)}\n\n".encode()


async def answer(request: web.Request) -> web.StreamResponse:
    if request.headers.get("authorization") != f"Bearer {TOKEN}":
        return web.Response(status=401)
    wanted = json.loads(await request.read())
    form, stream = wanted["form"], wanted["stream"]
    sent = None
    try:
        got = await asked(form, stream, wanted["model"], wanted["body"], wanted["to"])
        if not stream:
            return web.json_response(plain(got))
        async for piece in got:
            if sent is None:
                sent = web.StreamResponse(headers={"content-type": "text/event-stream"})
                await sent.prepare(request)
            await sent.write(event(form, piece))
        if sent is None:
            return web.json_response({"error": {"message": "The model said nothing"}}, status=502)
        await sent.write_eof()
        return sent
    except (ConnectionError, asyncio.CancelledError):
        raise
    except Exception as problem:
        if sent is not None:  # the answer just ends, unfinished, which a library can tell
            request.transport.abort()
            return sent
        said, code = str(getattr(problem, "message", "") or problem), getattr(problem, "status_code", 502)
        code = code if isinstance(code, int) and 400 <= code < 600 else 502
        return web.json_response({"error": {"message": said[:2000], "code": code, "status": "FAILED_PRECONDITION", "type": "invalid_request_error"}}, status=code)


async def main() -> None:
    app = web.Application(client_max_size=MOST)
    app.router.add_post("/", answer)
    runner = web.AppRunner(app, access_log=None, handler_cancellation=True)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    print(json.dumps({"port": runner.addresses[0][1]}), file=OUT, flush=True)
    await asyncio.to_thread(sys.stdin.buffer.read)  # until agent-dock goes


if __name__ == "__main__":
    TOKEN = sys.stdin.readline().strip()
    OUT, sys.stdout = sys.stdout, sys.stderr  # nobody else writes there
    asyncio.run(main())
