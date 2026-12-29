"""What was sent to a model or a tool and what came back, in one form for all frameworks. The page shows it under Runs; apps never get it. See docs/agent-yaml.md.

A message is `{"role": …, "text": …}`, with `calls` when a model wants to use tools and `name` for the answer of one. Nothing here may stop a run: what cannot be read is
left out.
"""

from __future__ import annotations

import ast
import contextlib
import functools
import itertools
import json
import threading
import time

MOST = 20_000  # characters of one side of a call
MOST_OF_ONE = 8_000  # and of one message in it
MOST_ANSWERED = 100_000  # of what a model answers, which a practice run needs whole


def words(content) -> str:
    """The text of a message, whose content may be a list of parts. A picture is only named."""
    if content is None or isinstance(content, str):
        return content or ""
    if not isinstance(content, (list, tuple)):
        return content if isinstance(content := getattr(content, "text", None), str) else ""
    found = []
    for part in content:
        read = part.get if isinstance(part, dict) else functools.partial(lambda one, name, other=None: getattr(one, name, other), part)
        kind = str(read("type") or read("kind") or "")
        if isinstance(part, str):
            found.append(part)
        elif isinstance(text := read("text"), str):
            found.append(text)
        elif "image" in kind:
            found.append("[picture]")
        elif "tool" not in kind and "thinking" not in kind and "reasoning" not in kind:
            found.append(f"[{kind or 'file'}]")
    return "\n".join(found)


def said(role: str, text="", calls=(), name: str | None = None) -> dict:
    calls = [{"name": str(bare(tool)), "arguments": opened(bare(given))} for tool, given in calls]
    return {"role": role, "text": words(text), **({"calls": calls} if calls else {}), **({"name": str(name)} if name else {})}


def bare(given):
    """CrewAI has the texts of a call in quotes, as Python writes them."""
    if isinstance(given, str) and len(given) > 1 and given[0] == given[-1] and given[0] in "'\"":
        with contextlib.suppress(ValueError, SyntaxError):
            return ast.literal_eval(given)
    return given


def opened(given):
    if isinstance(given, str):
        with contextlib.suppress(ValueError):
            return json.loads(given)
    return given


def chat(messages) -> list[dict]:
    """Messages as in the chat API of OpenAI, which most others use too, or as in its newer API."""
    if isinstance(messages, str):
        return [said("user", messages)]
    found = []
    for one in messages or ():
        one = one if isinstance(one, dict) else one.model_dump(exclude_none=True)
        kind = one.get("type")
        if kind == "function_call":
            found.append(said("assistant", calls=[(one.get("name"), one.get("arguments"))]))
        elif kind == "function_call_output":
            found.append(said("tool", one.get("output")))
        elif kind == "reasoning":
            continue
        elif "role" in one:
            calls = [((call.get("function") or call).get("name"), (call.get("function") or call).get("arguments")) for call in one.get("tool_calls") or () if isinstance(call, dict)]
            if isinstance(parts := one.get("content"), list):  # as Anthropic has them
                calls += [(part.get("name"), part.get("input")) for part in parts if isinstance(part, dict) and part.get("type") == "tool_use"]
                parts = [text for part in parts for text in ([words(part.get("content"))] if isinstance(part, dict) and part.get("type") == "tool_result" else [part])]
            found.append(said(str(one["role"]), parts, calls, one.get("name")))
    return found


def fitting(messages: list[dict], most: int = MOST, of_one: int = MOST_OF_ONE) -> list[dict]:
    """The first message and the latest ones, as many as may be kept."""
    def short(one: dict) -> dict:
        more = len(one["text"]) - of_one
        return one if more <= 0 else {**one, "text": f"{one['text'][:of_one]}\n… and {more} more characters"}

    size = lambda one: len(one["text"]) + len(json.dumps(one.get("calls") or "", ensure_ascii=False, default=str))  # noqa: E731
    messages = [short(one) for one in messages]
    if sum(map(size, messages)) <= most:
        return messages
    first, left, last = messages[0], most - size(messages[0]), []
    for one in reversed(messages[1:]):
        left -= size(one)
        if left < 0 and last:
            break
        last.insert(0, one)
    skipped = len(messages) - 1 - len(last)
    return [first, *([{"role": "", "text": "", "skipped": skipped}] if skipped else []), *last]


def quiet(function):
    @functools.wraps(function)
    def tried(*args, **more):
        try:
            return function(*args, **more)
        except Exception as problem:  # of a version that has it in another form
            print(f"A call could not be shown: {type(problem).__name__}: {problem}")

    return tried


class Calls:
    """The calls of one run. `got` and `gave` are functions, so that nothing is read when nothing is kept."""

    def __init__(self, emit, request: dict) -> None:
        self.on, self.emit = bool(request.get("record")), emit
        self.count, self.open, self.early = itertools.count(1), {}, {}
        self.lock = threading.Lock()  # CrewAI tells of both ends in threads, and not always in order

    @quiet
    def begin(self, key, name, got, parent: str | None = None, kind: str = "model", at: float | None = None) -> None:
        if self.on:
            call, given = f"call-{next(self.count)}", got()
            self.emit({"type": "trace", "id": call, "kind": kind, "name": str(name or kind), "state": "running", "at": at or time.time(), "got": fitting(given) if kind == "model" else given,
                       **({"parent": parent} if parent else {})})
            with self.lock:
                self.open[key] = call
                early = self.early.pop(key, None)
            if early:
                self.end(key, **early)

    @quiet
    def end(self, key, gave=None, usage: dict | None = None, state: str = "done", at: float | None = None) -> None:
        if not self.on:
            return
        at = at or time.time()
        with self.lock:
            if (call := self.open.pop(key, None)) is None:
                self.early[key] = {"gave": gave, "usage": usage, "state": state, "at": at}
        if call:
            given = gave() if gave else None
            self.emit({"type": "trace", "id": call, "state": state, "at": at, "gave": fitting(given, MOST_ANSWERED, MOST_ANSWERED) if isinstance(given, list) and given and "role" in given[0] else given, "usage": usage})


class States:
    """The state of a run, as what changed in it: `set` has fields with a new value, `add` what came at the end of a list. dock.tracing puts it together again."""

    def __init__(self, emit, request: dict) -> None:
        self.on, self.emit, self.read = bool(request.get("record")), emit, request.get("seen")
        self.known: dict[str, dict] = {}  # by the graph it belongs to

    @quiet
    def now(self, values, after=(), of: str = "") -> None:
        """`after`: the steps that have just ended. `of`: the step that a graph inside another one is in."""
        if not self.on or not isinstance(values, dict):
            return
        known, new, more = self.known.setdefault(of, {}), {}, {}
        for name, value in values.items():
            name, value = str(name), self.read(value)
            before = known.get(name)
            if name in known and before == value:
                continue
            if isinstance(before, list) and isinstance(value, list) and value[:len(before)] == before:
                more[name] = held(value[len(before):])
            else:
                new[name] = held(value)
            known[name] = value
        if new or more or after:
            self.emit({"type": "changed", "of": of, "after": list(after), "set": new, "add": more})


def held(value, most: int = MOST):
    """A value of the state, cut when it is long. A list stays a list, so that more can come at its end."""
    size = lambda one: len(json.dumps(one, ensure_ascii=False))  # noqa: E731
    if size(value) <= most:
        return value
    if not isinstance(value, list):
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)
        return f"{text[:most]}\n… and {max(0, len(text) - most)} more characters"
    left, last = most, []
    for one in reversed(value):
        one = held(one, MOST_OF_ONE)
        left -= size(one)
        if left < 0 and last:
            break
        last.insert(0, one)
    skipped = len(value) - len(last)
    return [*([f"… {skipped} before these were not kept"] if skipped else []), *last]


# ---------- Python functions, which have no framework that tells ----------


class Latest:
    """The run of a process that has only one at a time."""

    calls: Calls | None = None
    step: str | None = None


def used(answer) -> dict | None:
    usage = getattr(answer, "usage", None)
    if usage is None:
        return None
    first = lambda *names: next((n for name in names if isinstance(n := getattr(usage, name, None), int)), 0)  # noqa: E731
    more = getattr(usage, "prompt_tokens_details", None) or getattr(usage, "input_tokens_details", None)
    cached = getattr(more, "cached_tokens", None) or getattr(usage, "cache_read_input_tokens", None) or 0
    counted = first("prompt_tokens", "input_tokens") + (getattr(usage, "cache_read_input_tokens", None) or 0)  # Anthropic leaves those out
    return {"input_tokens": counted, "output_tokens": first("completion_tokens", "output_tokens"), "cached_tokens": cached}


def answered(answer) -> list[dict]:
    if choices := getattr(answer, "choices", None):
        return chat([choices[0].message])
    if isinstance(output := getattr(answer, "output", None), list):
        return chat(output)
    return chat([{"role": "assistant", "content": [part.model_dump() for part in answer.content]}])


def asked(more: dict) -> list[dict]:
    system = more.get("system") or more.get("instructions")
    return [*([said("system", system)] if isinstance(system, (str, list)) else []), *chat(more.get("messages") or more.get("input"))]


class Pieces:
    """Puts together what comes in pieces."""

    def __init__(self) -> None:
        self.text, self.calls, self.whole, self.usage = "", {}, None, None

    @quiet
    def take(self, piece) -> None:
        if (whole := getattr(piece, "response", None)) is not None and str(getattr(piece, "type", "")).endswith("completed"):
            self.whole = whole
        if getattr(piece, "usage", None) is not None:
            self.usage = used(piece) or self.usage
        for choice in getattr(piece, "choices", None) or ():
            self.text += getattr(choice.delta, "content", None) or ""
            for call in getattr(choice.delta, "tool_calls", None) or ():
                name, given = self.calls.get(call.index, ("", ""))
                self.calls[call.index] = (name + (call.function.name or ""), given + (call.function.arguments or ""))
        if isinstance(text := getattr(getattr(piece, "delta", None), "text", None), str):
            self.text += text

    def end(self, calls: Calls, key, state: str = "done") -> None:
        if self.whole is not None:
            calls.end(key, lambda: answered(self.whole), used(self.whole), state)
        else:
            calls.end(key, lambda: [said("assistant", self.text, self.calls.values())], self.usage, state)


def through(stream, calls: Calls, key):
    """The same stream, read along."""
    inner, pieces = stream._iterator, Pieces()

    def now():
        state = "stopped"
        try:
            for piece in inner:
                pieces.take(piece)
                yield piece
            state = "done"
        except Exception:
            state = "failed"
            raise
        finally:
            pieces.end(calls, key, state)

    async def later():
        state = "stopped"
        try:
            async for piece in inner:
                pieces.take(piece)
                yield piece
            state = "done"
        except Exception:
            state = "failed"
            raise
        finally:
            pieces.end(calls, key, state)

    stream._iterator = later() if hasattr(inner, "__anext__") else now()


def watched(kind) -> None:
    """Has a class of the package of OpenAI or Anthropic tell of each request."""
    create = kind.create

    def begin(more: dict):
        calls, key = Latest.calls, object()
        if calls is None or not calls.on:
            return None, None
        calls.begin(key, more.get("model"), lambda: asked(more), Latest.step)
        return calls, key

    @quiet
    def ended(calls, key, answer, streams) -> None:
        if hasattr(answer, "parse") and hasattr(answer, "headers"):  # another framework took the answer as it came
            if streams:
                return calls.end(key)
            answer = answer.parse()
        if streams and hasattr(answer, "_iterator"):
            return through(answer, calls, key)
        calls.end(key, lambda: answered(answer), used(answer))

    if kind.__name__.startswith("Async"):
        @functools.wraps(create)
        async def later(self, *args, **more):
            calls, key = begin(more)
            try:
                answer = await create(self, *args, **more)
            except BaseException as error:
                if calls:
                    calls.end(key, lambda text=str(error): text, state="failed" if isinstance(error, Exception) else "stopped")
                raise
            if calls:
                ended(calls, key, answer, more.get("stream") is True)
            return answer

        kind.create = later
    else:
        @functools.wraps(create)
        def now(self, *args, **more):
            calls, key = begin(more)
            try:
                answer = create(self, *args, **more)
            except BaseException as error:
                if calls:
                    calls.end(key, lambda text=str(error): text, state="failed" if isinstance(error, Exception) else "stopped")
                raise
            if calls:
                ended(calls, key, answer, more.get("stream") is True)
            return answer

        kind.create = now


def of(*names: str):
    return lambda module: [watched(getattr(module, name)) for name in names]


def tool_kept(name: str, given, answered):
    """Tells of the use of a tool: a function that takes its answer, or its error."""
    calls, key = Latest.calls, object()
    if calls is None or not calls.on:
        return lambda answer=None, error=None: None
    calls.begin(key, name, lambda: opened(given), Latest.step, "tool")
    return lambda answer=None, error=None: calls.end(key, lambda: str(error) if error else answered(answer), state="failed" if error else "done")


def told_later(function, about, answered=lambda answer: answer):
    """The same function, whose use is kept. `about` gives the name of the tool and what goes into it."""
    @functools.wraps(function)
    async def later(*args, **more):
        end = tool_kept(*about(args, more), answered)
        try:
            answer = await function(*args, **more)
        except Exception as error:
            end(error=error)
            raise
        end(answer)
        return answer

    return later


def told_now(function, about, answered=lambda answer: answer):
    @functools.wraps(function)
    def now(*args, **more):
        end = tool_kept(*about(args, more), answered)
        try:
            answer = function(*args, **more)
        except Exception as error:
            end(error=error)
            raise
        end(answer)
        return answer

    return now


def openai_tools(module) -> None:
    name = next(name for name in ("_invoke_function_tool_with_metadata", "invoke_function_tool", "") if not name or hasattr(module, name))
    if name:
        setattr(module, name, told_later(getattr(module, name), lambda args, more: (more["function_tool"].name, more["arguments"]), lambda answer: getattr(answer, "output", answer)))


def langchain_tools(module) -> None:
    kind = module.BaseTool
    about = lambda args, more: (args[0].name, args[1] if len(args) > 1 else more.get("tool_input"))  # noqa: E731
    words_of = lambda answer: getattr(answer, "content", answer)  # noqa: E731
    kind.run, kind.arun = told_now(kind.run, about, words_of), told_later(kind.arun, about, words_of)


def pydantic_tools(module) -> None:
    kind = module.FunctionToolset
    kind.call_tool = told_later(kind.call_tool, lambda args, more: (args[1], args[2]))


# For functions only: the adapters of these frameworks tell of their tools themselves.
CHANGES = {
    "agents.tool": openai_tools, "langchain_core.tools.base": langchain_tools, "pydantic_ai.toolsets.function": pydantic_tools,
    "openai.resources.chat.completions.completions": of("Completions", "AsyncCompletions"),
    "openai.resources.responses.responses": of("Responses", "AsyncResponses"),
    "anthropic.resources.messages.messages": of("Messages", "AsyncMessages"),
}
