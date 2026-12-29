"""A practice run: models and tools give the answers that were kept, and nothing goes out. See docs/tests.md.

A model is stood in for where its library sends a request, in the form of its provider, so the code of the agent and of its framework runs as it always does.
A tool is stood in for where the framework calls it.
"""

from __future__ import annotations

import base64
import concurrent.futures
import functools
import hashlib
import json
import random
import re
import socket
import sys
import threading
from urllib.parse import urlsplit

import _dock_way_out
from _dock_calls import chat

DOWNLOADS = ("huggingface.co", "hf.co", "openaipublic.blob.core.windows.net")  # models and word lists that libraries only read
PASSES_ON = ("transfer_to_agent", "exit_loop", "set_model_response", "finish_task", "delegate_work_to_coworker", "ask_question_to_coworker")  # they only say who goes on
MODEL = re.compile(r"/(chat/completions|responses|messages|api/chat|embeddings|api/embed)$|:(generateContent|streamGenerateContent|embedContent|batchEmbedContents)$")


class Failed(RuntimeError):
    """A tool that fails, in the words that were kept."""


def mark(text: str) -> str:
    """Tells a message again without its words. dock.practice does the same."""
    return hashlib.sha256(" ".join(text.split())[:2000].encode()).hexdigest()[:12]


def marks(messages: list[dict]) -> list[str]:
    return [mark(one["text"] or json.dumps(one.get("calls") or "", sort_keys=True, ensure_ascii=False)) for one in messages]


def plain(name: str) -> str:
    return re.sub(r"\W+", "_", str(name)).strip("_").casefold()


class Practice:
    """The answers that are left."""

    def __init__(self, answers: list[dict]) -> None:
        self.answers = answers
        self.used: set[int] = set()
        self.missed: list[str] = []  # what the agent wanted and nobody has an answer for
        self.closed: list[str] = []  # where it wanted to go
        self.lock = threading.Lock()

    def left(self, kind: str) -> list[tuple[int, dict]]:
        return [(at, one) for at, one in enumerate(self.answers) if one["kind"] == kind and at not in self.used]

    def miss(self, text: str) -> str:
        if text not in self.missed:
            self.missed.append(text)
        return text

    def model(self, messages: list[dict]) -> dict | None:
        """The answer to the request that is most like this one. When none is like it, the next."""
        asked = marks(messages)

        def like(one: dict) -> tuple:
            known = one.get("like") or []
            return len({*known} & {*asked}) / (len({*known} | {*asked}) or 1), bool(known and asked and known[-1] == asked[-1])

        with self.lock:
            if not (left := self.left("model")):
                self.miss("The agent asked its model more often than in the run that was kept")
                return None
            at, found = max(left, key=lambda pair: (*like(pair[1]), -pair[0]))
            self.used.add(at)
            return found

    def tool(self, name: str, arguments=None) -> dict:
        """The answer of a tool. Raises Failed when there is none, so that it never runs."""
        with self.lock:
            left = [(at, one) for at, one in self.left("tool") if plain(one["name"]) == plain(name)]
            if not left:
                raise Failed(self.miss(f"The agent used {name} more often than in the run that was kept" if any(plain(one["name"]) == plain(name) for one in self.answers if one["kind"] == "tool")
                                       else f"No answer of {name} was kept, so it did not run"))
            at, found = next(((at, one) for at, one in left if same(one.get("got"), arguments)), left[0])
            self.used.add(at)
        return found

    def says(self, name: str, arguments=None):
        """The same as what the tool gives back."""
        found = self.tool(name, arguments)
        if found.get("failed"):
            raise Failed(found["gave"] or f"{name} failed")
        return opened(found["gave"]) if found.get("json") else found["gave"]

    def close(self, host: str) -> str:
        if host not in self.closed:
            self.closed.append(host)
        return f"Nothing goes out in a practice run, so {host} was not asked"

    def report(self) -> dict:
        return {"type": "practice", "used": len(self.used), "of": len(self.answers), "missed": self.missed, "closed": self.closed,
                "tools": [one["name"] for at, one in enumerate(self.answers) if one["kind"] == "tool" and at in self.used]}


def same(kept, given) -> bool:
    return opened(kept) == opened(given) if kept is not None else given is None


def opened(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def here(host) -> bool:
    host = (host.decode() if isinstance(host, bytes) else str(host or "")).strip("[]").casefold()
    return host in ("", "localhost", "::1", "0.0.0.0") or host.startswith("127.")


def may_go(host) -> bool:
    return here(host) or any(host == one or host.endswith(f".{one}") for one in DOWNLOADS)


# ---------- models ----------


def reply_to(practice: Practice, path: str, body) -> tuple[int, str, bytes] | None:
    """Status, kind and bytes of the answer to a request to a model. None: it is not one."""
    path = path.rstrip("/")
    if not (found := MODEL.search(path)) or not isinstance(body, dict):
        return None
    what = found[1] or found[2]
    if "mbed" in what:
        return as_json(vectors(what, body))
    asked, make = FORMS[what]
    if (messages := asked(body)) is None:
        return None
    answer = practice.model(messages)
    if answer is None or answer.get("failed"):
        text = answer["gave"]["text"] if answer else practice.missed[-1]
        return 400, "application/json", json.dumps({"type": "error", "error": {"message": text, "type": "invalid_request_error", "code": 400, "status": "INVALID_ARGUMENT"}}).encode()
    calls = [(f"call_{number}_{random.randrange(16 ** 8):08x}", str(call["name"]), call.get("arguments")) for number, call in enumerate(answer["gave"].get("calls") or ())]
    return make(path, body, answer["gave"].get("text") or "", calls, {"input_tokens": 0, "output_tokens": 0, **(answer.get("usage") or {})})


def as_json(value) -> tuple[int, str, bytes]:
    return 200, "application/json", json.dumps(value).encode()


def as_events(events: list, named: bool = False, last: str = "") -> tuple[int, str, bytes]:
    lines = [("event: " + one["type"] + "\n" if named else "") + f"data: {json.dumps(one)}\n\n" for one in events]
    return 200, "text/event-stream", ("".join(lines) + last).encode()


def as_text(arguments) -> str:
    return arguments if isinstance(arguments, str) else json.dumps(arguments if arguments is not None else {}, ensure_ascii=False)


def as_object(arguments) -> dict:
    return value if isinstance(value := opened(arguments), dict) else {}


def of_openai(path: str, body: dict, text: str, calls: list, usage: dict):
    base = {"id": "chatcmpl-practice", "created": 0, "model": body.get("model") or "practice"}
    counted = {"prompt_tokens": usage["input_tokens"], "completion_tokens": usage["output_tokens"], "total_tokens": usage["input_tokens"] + usage["output_tokens"]}
    tools = [{"id": key, "type": "function", "function": {"name": name, "arguments": as_text(given)}} for key, name, given in calls]
    ended = "tool_calls" if tools else "stop"
    if not body.get("stream"):
        message = {"role": "assistant", "content": text or (None if tools else ""), **({"tool_calls": tools} if tools else {})}
        return as_json({**base, "object": "chat.completion", "choices": [{"index": 0, "finish_reason": ended, "message": message}], "usage": counted})
    piece = lambda delta, end=None: {**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": delta, "finish_reason": end}]}  # noqa: E731
    return as_events([piece({"role": "assistant", "content": text}), *([piece({"tool_calls": [{"index": at, **one} for at, one in enumerate(tools)]})] if tools else []), piece({}, ended),
                      {**base, "object": "chat.completion.chunk", "choices": [], "usage": counted}], last="data: [DONE]\n\n")


def of_responses(path: str, body: dict, text: str, calls: list, usage: dict):
    items = [*([{"id": "msg_practice", "type": "message", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": text, "annotations": []}]}] if text or not calls else []),
             *({"id": f"fc_{key}", "type": "function_call", "call_id": key, "name": name, "arguments": as_text(given), "status": "completed"} for key, name, given in calls)]
    whole = {"id": "resp_practice", "object": "response", "created_at": 0, "model": body.get("model") or "practice", "status": "completed", "output": items, "parallel_tool_calls": True,
             "tool_choice": "auto", "tools": [], "error": None, "incomplete_details": None, "instructions": None, "metadata": {},
             "usage": {"input_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"], "total_tokens": usage["input_tokens"] + usage["output_tokens"],
                       "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}}
    if not body.get("stream"):
        return as_json(whole)
    events = [{"type": "response.created", "response": {**whole, "status": "in_progress", "output": [], "usage": None}}]
    for at, item in enumerate(items):
        place = {"item_id": item["id"], "output_index": at}
        if item["type"] == "message":
            part = item["content"][0]
            events += [{"type": "response.output_item.added", "output_index": at, "item": {**item, "status": "in_progress", "content": []}},
                       {"type": "response.content_part.added", **place, "content_index": 0, "part": {**part, "text": ""}},
                       {"type": "response.output_text.delta", **place, "content_index": 0, "delta": text, "logprobs": []},
                       {"type": "response.output_text.done", **place, "content_index": 0, "text": text, "logprobs": []},
                       {"type": "response.content_part.done", **place, "content_index": 0, "part": part}]
        else:
            events += [{"type": "response.output_item.added", "output_index": at, "item": {**item, "status": "in_progress", "arguments": ""}},
                       {"type": "response.function_call_arguments.delta", **place, "delta": item["arguments"]},
                       {"type": "response.function_call_arguments.done", **place, "name": item["name"], "arguments": item["arguments"]}]
        events.append({"type": "response.output_item.done", "output_index": at, "item": item})
    events.append({"type": "response.completed", "response": whole})
    return as_events([{**one, "sequence_number": number} for number, one in enumerate(events)], named=True)


def of_anthropic(path: str, body: dict, text: str, calls: list, usage: dict):
    parts = [*([{"type": "text", "text": text}] if text or not calls else []), *({"type": "tool_use", "id": key, "name": name, "input": as_object(given)} for key, name, given in calls)]
    counted = {"input_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"]}
    ended = {"stop_reason": "tool_use" if calls else "end_turn", "stop_sequence": None}
    whole = {"id": "msg_practice", "type": "message", "role": "assistant", "model": body.get("model") or "practice", "content": parts, **ended, "usage": counted}
    if not body.get("stream"):
        return as_json(whole)
    events = [{"type": "message_start", "message": {**whole, "content": [], "stop_reason": None}}]
    for at, part in enumerate(parts):
        empty, delta = ({**part, "text": ""}, {"type": "text_delta", "text": part["text"]}) if part["type"] == "text" else ({**part, "input": {}}, {"type": "input_json_delta", "partial_json": json.dumps(part["input"])})
        events += [{"type": "content_block_start", "index": at, "content_block": empty}, {"type": "content_block_delta", "index": at, "delta": delta}, {"type": "content_block_stop", "index": at}]
    return as_events([*events, {"type": "message_delta", "delta": ended, "usage": counted}, {"type": "message_stop"}], named=True)


def of_gemini(path: str, body: dict, text: str, calls: list, usage: dict):
    parts = [*([{"text": text}] if text or not calls else []), *({"functionCall": {"name": name, "args": as_object(given)}} for _, name, given in calls)]
    whole = {"candidates": [{"index": 0, "content": {"role": "model", "parts": parts}, "finishReason": "STOP"}], "modelVersion": "practice",
             "usageMetadata": {"promptTokenCount": usage["input_tokens"], "candidatesTokenCount": usage["output_tokens"], "totalTokenCount": usage["input_tokens"] + usage["output_tokens"]}}
    return as_events([whole]) if path.endswith("streamGenerateContent") else as_json(whole)


def of_ollama(path: str, body: dict, text: str, calls: list, usage: dict):
    message = {"role": "assistant", "content": text, **({"tool_calls": [{"function": {"name": name, "arguments": as_object(given)}} for _, name, given in calls]} if calls else {})}
    line = {"model": body.get("model") or "practice", "created_at": "2026-01-01T00:00:00Z", "message": message, "done": True, "done_reason": "stop",
            "prompt_eval_count": usage["input_tokens"], "eval_count": usage["output_tokens"]}
    return 200, "application/x-ndjson" if body.get("stream", True) else "application/json", (json.dumps(line) + "\n").encode()


def messages_in(*names: str):
    """What was asked, as it was kept."""
    def asked(body: dict) -> list[dict] | None:
        given = next((body[name] for name in names if body.get(name)), None)
        if given is None or "model" not in body:
            return None
        system = body.get("system") or body.get("instructions")
        return [*(chat([{"role": "system", "content": system}]) if system else []), *chat(given)]

    return asked


def contents_in(body: dict) -> list[dict] | None:
    if not isinstance(contents := body.get("contents"), list):
        return None
    system = body.get("systemInstruction") or body.get("system_instruction")
    found = []
    for one in [*([system] if system else []), *contents]:
        parts = one.get("parts") or []
        calls = [{"name": call["name"], "arguments": call.get("args")} for part in parts if (call := part.get("functionCall"))]
        text = [part["text"] if "text" in part else json.dumps(part["functionResponse"].get("response"), ensure_ascii=False) for part in parts if "text" in part or "functionResponse" in part]
        found.append({"role": one.get("role") or "system", "text": "\n".join(text), **({"calls": calls} if calls else {})})
    return found


FORMS = {
    "chat/completions": (messages_in("messages"), of_openai), "responses": (messages_in("input"), of_responses), "messages": (messages_in("messages"), of_anthropic),
    "api/chat": (messages_in("messages"), of_ollama), "generateContent": (contents_in, of_gemini), "streamGenerateContent": (contents_in, of_gemini),
}


def vector(text, size: int) -> list[float]:
    """Always the same one for the same text. It says nothing about what the text means."""
    chance = random.Random(json.dumps(text, sort_keys=True))
    found = [chance.gauss(0, 1) for _ in range(size)]
    long = sum(value * value for value in found) ** 0.5
    return [value / long for value in found]


def vectors(what: str, body: dict) -> dict:
    if what == "embedContent":
        return {"embedding": {"values": vector(body.get("content"), body.get("outputDimensionality") or 3072)}}
    if what == "batchEmbedContents":
        return {"embeddings": [{"values": vector(one.get("content"), one.get("outputDimensionality") or 3072)} for one in body.get("requests") or ()]}
    texts = body.get("input")
    texts = texts if isinstance(texts, list) and texts and not isinstance(texts[0], int) else [texts]
    size = body.get("dimensions") or (3072 if "3-large" in str(body.get("model")) else 1536)
    found = [vector(text, size) for text in texts]
    if what == "api/embed":
        return {"model": body.get("model"), "embeddings": found}
    if body.get("encoding_format") == "base64":
        import struct

        found = [base64.b64encode(struct.pack(f"<{size}f", *one)).decode() for one in found]
    return {"object": "list", "model": body.get("model"), "data": [{"object": "embedding", "index": at, "embedding": one} for at, one in enumerate(found)], "usage": {"prompt_tokens": 0, "total_tokens": 0}}


def httpx_client(practice: Practice, name: str):
    """httpx, and httpx2 which newer libraries bring: each request goes through the client, whatever way it has to the network."""
    def change(module) -> None:
        library = sys.modules[name]

        class Way:
            def __init__(self, inner) -> None:
                self.inner = inner

            def answer(self, request, data: bytes):
                if request.method == "POST" and (found := reply_to(practice, request.url.path, opened(data.decode("utf-8", "replace")))):
                    status, kind, body = found
                    return library.Response(status, headers={"content-type": kind}, content=body, request=request)
                if not may_go(request.url.host):
                    raise library.ConnectError(practice.close(request.url.host), request=request)
                return None

            def handle_request(self, request):
                return self.answer(request, request.read()) or self.inner.handle_request(request)

            async def handle_async_request(self, request):
                return self.answer(request, await request.aread()) or await self.inner.handle_async_request(request)

        for kind in (module.Client, module.AsyncClient):
            chosen = kind._transport_for_url
            kind._transport_for_url = lambda self, url, chosen=chosen: Way(chosen(self, url))

    return change


# ---------- everything else that goes out ----------


def urllib3_pool(practice: Practice):
    def change(module) -> None:
        kind = module.HTTPConnectionPool
        asked = kind.urlopen

        @functools.wraps(asked)
        def urlopen(self, method, url, *args, **more):
            host = urlsplit(url).hostname or self.host
            if not may_go(host) or MODEL.search(urlsplit(url).path):
                raise OSError(practice.close(host))
            return asked(self, method, url, *args, **more)

        kind.urlopen = urlopen

    return change


def aiohttp_client(practice: Practice):
    def change(module) -> None:
        asked = module.ClientSession._request

        async def request(self, method, url, **more):
            address = urlsplit(str(self._build_url(url)))
            if not may_go(address.hostname or "") or MODEL.search(address.path):
                raise module.ClientConnectionError(practice.close(address.hostname or ""))
            return await asked(self, method, url, **more)

        module.ClientSession._request = request

    return change


def close_sockets(practice: Practice) -> None:
    """For what has no library of its own."""
    found = socket.getaddrinfo

    @functools.wraps(found)
    def getaddrinfo(host, *args, **more):
        if host is not None and not may_go(host.decode() if isinstance(host, bytes) else str(host)):
            raise socket.gaierror(socket.EAI_FAIL, practice.close(str(host)))
        return found(host, *args, **more)

    socket.getaddrinfo = getaddrinfo


# ---------- tools ----------


def langchain_tools(practice: Practice):
    def change(module) -> None:
        kind = module.BaseTool

        def instead(tool, given):
            """A tool with the same name and fields, which gives the kept answer. All that LangChain does around it stays."""
            left = [one for _, one in practice.left("tool") if plain(one["name"]) == plain(tool.name)]
            if left and str(left[0]["gave"]).startswith("Command("):  # it only says where the graph goes on
                practice.tool(tool.name, given)
                return tool
            from langchain_core.tools import StructuredTool

            pair = tool.response_format == "content_and_artifact"

            def answer(*args, **more):
                said = practice.says(tool.name, given)
                return (said, None) if pair else said

            async def answer_later(*args, **more):
                return answer()

            more = {name: getattr(tool, name) for name in ("callbacks", "tags", "metadata", "handle_tool_error", "handle_validation_error", "response_format", "return_direct")}
            return StructuredTool(name=tool.name, description=tool.description or tool.name, args_schema=tool.args_schema or tool.get_input_schema(), func=answer, coroutine=answer_later, **more)

        run, arun = kind.run, kind.arun
        kind.run = functools.wraps(run)(lambda self, tool_input, *args, **more: run(instead(self, tool_input), tool_input, *args, **more))

        @functools.wraps(arun)
        async def later(self, tool_input, *args, **more):
            return await arun(instead(self, tool_input), tool_input, *args, **more)

        kind.arun = later

    return change


def crewai_tools(practice: Practice, *kinds: tuple[str, str, str]):
    def change(module) -> None:
        def put(kind, now: str, later: str) -> None:
            run, arun = getattr(kind, now), getattr(kind, later)

            def given(args, more):
                return args[0] if args else more

            @functools.wraps(run)
            def answer(self, *args, **more):
                return run(self, *args, **more) if plain(self.name) in PASSES_ON else practice.says(self.name, given(args, more))

            @functools.wraps(arun)
            async def answer_later(self, *args, **more):
                return await arun(self, *args, **more) if plain(self.name) in PASSES_ON else practice.says(self.name, given(args, more))

            setattr(kind, now, answer)
            setattr(kind, later, answer_later)

        for name, now, later in kinds:
            put(getattr(module, name), now, later)

    return change


def openai_tools(practice: Practice):
    def change(module) -> None:
        kind = module.FunctionTool
        made = getattr(kind, "__post_init__", None)

        def begin(self) -> None:
            if made:
                made(self)
            real = self.on_invoke_tool
            if getattr(real, "_dock_practice", False):  # a copy of a tool
                return

            async def answer(context, given):
                if getattr(self, "_is_agent_tool", False):  # the model of that agent is stood in for too
                    return await real(context, given)
                try:
                    return practice.says(self.name, given)
                except Failed as problem:  # as this framework tells its model
                    return f"An error occurred while running the tool. Please try again. Error: {problem}"

            answer._dock_practice = True
            self.on_invoke_tool = answer

        kind.__post_init__ = begin

    return change


def pydantic_tools(practice: Practice, name: str):
    def change(module) -> None:
        kind = getattr(module, name)
        call = kind.call_tool

        @functools.wraps(call)
        async def answer(self, tool_name, tool_args, ctx, tool):
            if getattr(tool.tool_def, "kind", "function") != "function":  # its last answer, or one that somebody else gives
                return await call(self, tool_name, tool_args, ctx, tool)
            try:
                return practice.says(tool_name, tool_args)
            except Failed as problem:
                from pydantic_ai import ModelRetry

                raise ModelRetry(str(problem)) from None

        kind.call_tool = answer

    return change


def adk_tools(practice: Practice, name: str):
    def change(module) -> None:
        call = getattr(module, name)

        @functools.wraps(call)
        async def answer(tool, args, tool_context):
            if plain(tool.name) in PASSES_ON or type(tool).__name__ == "AgentTool":
                return await call(tool, args, tool_context)
            said = practice.says(tool.name, args)
            return found if isinstance(found := opened(said), dict) else said

        setattr(module, name, answer)

    return change


current: Practice | None = None


def use(answers: list[dict]) -> None:
    """Before the framework and the code of the agent are imported."""
    global current
    practice = current = Practice(answers)
    close_sockets(practice)
    _dock_way_out.change({
        "httpx._client": httpx_client(practice, "httpx"), "httpx2._client": httpx_client(practice, "httpx2"),
        "urllib3.connectionpool": urllib3_pool(practice), "aiohttp.client": aiohttp_client(practice),
        "langchain_core.tools.base": langchain_tools(practice),
        "crewai.tools.base_tool": crewai_tools(practice, ("BaseTool", "run", "arun"), ("Tool", "run", "arun")),
        "crewai.tools.structured_tool": crewai_tools(practice, ("CrewStructuredTool", "invoke", "ainvoke")),
        "agents.tool": openai_tools(practice),
        "pydantic_ai.toolsets.combined": pydantic_tools(practice, "CombinedToolset"), "pydantic_ai.toolsets.function": pydantic_tools(practice, "FunctionToolset"),
        "google.adk.flows.llm_flows.tools._caller": adk_tools(practice, "_call_tool_async"), "google.adk.flows.llm_flows.functions": adk_tools(practice, "__call_tool_async"),
    })


def answered(name: str, arguments: dict) -> concurrent.futures.Future:
    """For a tool that is used through agent-dock itself."""
    from dock_tools import Answer

    future = concurrent.futures.Future()
    try:
        future.set_result(Answer(current.says(name, arguments)))
    except Failed as problem:
        answer = Answer(f"Error: {problem}")
        answer.ok = False
        future.set_result(answer)
    return future
