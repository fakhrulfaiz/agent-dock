"""Another model than the one an agent's code names, without a change of the code: `swap` in agent.yaml. See docs/design/model-swap.md.

An agent asks agent-dock (dock.connections), which puts another model in the request and sends it to that provider. A request in a form that the provider does not know
is put into plain chat requests first, see dock.translating.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

EVERY = "*"
CUSTOM_PROVIDERS: dict[str, Answers] = {}  # loaded from state/.providers.json
PROVIDERS_FILE = ".providers.json"
PROVIDER_ID = re.compile(r"[a-z][a-z0-9-]{0,30}")


@dataclass(frozen=True)
class Answers:
    """A provider that can answer instead: where it takes plain chat requests."""

    name: str
    chat: str
    variable: str | None  # the usual name of its key; None: it needs none
    base: str = ""  # its own address, without what `chat` has after it
    schemas: bool = True  # whether it keeps to a JSON Schema by itself

    def address(self, provider: str) -> str:
        """`DOCK_<PROVIDER>_URL` as for a connection: in place of `base`."""
        given = os.environ.get(f"DOCK_{provider.upper()}_URL")
        return (given or self.base).rstrip("/") + self.chat


ANSWERS = {
    "deepseek": Answers("DeepSeek", "", "DEEPSEEK_API_KEY", "https://api.deepseek.com/v1", schemas=False),
    "openai": Answers("OpenAI", "", "OPENAI_API_KEY", "https://api.openai.com/v1"),
    "anthropic": Answers("Anthropic", "/v1", "ANTHROPIC_API_KEY", "https://api.anthropic.com", schemas=False),
    "gemini": Answers("Gemini", "/v1beta/openai", "GOOGLE_API_KEY", "https://generativelanguage.googleapis.com"),
    "groq": Answers("Groq", "", "GROQ_API_KEY", "https://api.groq.com/openai/v1", schemas=False),
    "openrouter": Answers("OpenRouter", "", "OPENROUTER_API_KEY", "https://openrouter.ai/api/v1"),
    "ollama": Answers("Ollama", "", None, "http://127.0.0.1:11434/v1"),
}


@dataclass(frozen=True)
class Asks:
    """A provider that the code asks: where its libraries look for the key and the address, and where its own requests go when they are not swapped."""

    variables: tuple[str, ...]
    addresses: tuple[str, ...]
    form: str  # the one of its own, which it takes too
    header: str = "Authorization"


ASKS = {
    "deepseek": Asks(("DEEPSEEK_API_KEY",), ("DEEPSEEK_API_BASE", "DEEPSEEK_BASE_URL"), "chat"),
    "openai": Asks(("OPENAI_API_KEY",), ("OPENAI_BASE_URL", "OPENAI_API_BASE"), "responses"),
    "gemini": Asks(("GOOGLE_API_KEY", "GEMINI_API_KEY"), ("GOOGLE_GEMINI_BASE_URL",), "gemini", "x-goog-api-key"),
    "anthropic": Asks(("ANTHROPIC_API_KEY",), ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_URL", "ANTHROPIC_API_BASE"), "messages", "x-api-key"),
    "groq": Asks(("GROQ_API_KEY",), ("GROQ_BASE_URL", "GROQ_API_BASE"), "chat"),
}
KEYS = {name for one in ASKS.values() for name in one.variables}


# A name for code that reads its model from a variable, which has to be one that its framework knows.
IN_CODE = {
    "adk": "gemini-2.5-flash",
    "openai-agents": "gpt-4o-mini",
    "langgraph": "gpt-4o-mini",
    "crewai": "gpt-4o-mini",
    "pydantic-ai": "openai:gpt-4o-mini",
}


def names_model(variable: str) -> bool:
    return re.search(r"(^|_)MODEL(_NAME|_ID)?$", variable) is not None and "EMBED" not in variable


def is_key(name: str) -> bool:
    """Of a provider that the code asks, also one with something after it, for another account."""
    return any(name == usual or name.startswith(f"{usual}_") for usual in KEYS)


def all_answers() -> dict[str, Answers]:
    return {**ANSWERS, **CUSTOM_PROVIDERS}


def load_providers(state_dir: Path) -> None:
    CUSTOM_PROVIDERS.clear()
    try:
        raw = json.loads((state_dir / PROVIDERS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if isinstance(raw, dict):
        for pid, one in raw.items():
            if isinstance(pid, str) and pid not in ANSWERS and isinstance(one, dict) and isinstance(one.get("base"), str):
                CUSTOM_PROVIDERS[pid] = Answers(str(one.get("name") or pid), "", one.get("variable") or None, one["base"].rstrip("/"))


def save_provider(state_dir: Path, pid: str, name: str, base: str, variable: str | None = None) -> None:
    from dock.config import allowed_variable

    pid = pid.strip().lower()
    if not PROVIDER_ID.fullmatch(pid) or pid in ANSWERS:
        raise ValueError("Provider id must be small letters, digits and hyphens, and not a built-in provider")
    name = " ".join(name.split())[:60] or pid
    base = base.strip().rstrip("/")
    if not re.fullmatch(r"https?://[^\s/?#]+[^\s?#]*", base):
        raise ValueError("Address must start with http:// or https://")
    var = (variable or "").strip() or None
    if var and not allowed_variable(var):
        raise ValueError("Key variable must be a name such as TOGETHER_API_KEY")
    CUSTOM_PROVIDERS[pid] = Answers(name, "", var, base)
    _write_providers(state_dir)


def remove_provider(state_dir: Path, pid: str) -> None:
    if pid not in CUSTOM_PROVIDERS:
        raise ValueError("There is no such custom provider")
    del CUSTOM_PROVIDERS[pid]
    _write_providers(state_dir)


def _write_providers(state_dir: Path) -> None:
    data = {pid: {"name": one.name, "base": one.base, "variable": one.variable} for pid, one in sorted(CUSTOM_PROVIDERS.items())}
    (state_dir / PROVIDERS_FILE).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


@dataclass(frozen=True)
class Target:
    provider: str
    model: str

    @property
    def answers(self) -> Answers:
        return all_answers()[self.provider]

    def __str__(self) -> str:
        return f"{self.provider}/{self.model}"


def target(text) -> Target:
    provider, _, model = text.partition("/") if isinstance(text, str) else ("", "", "")
    available = all_answers()
    if provider not in available or not model.strip() or not model.isprintable() or len(model) > 200:
        *most, last = available
        raise ValueError(f"swap in agent.yaml takes a provider and its model, such as deepseek/deepseek-chat. Providers: {', '.join(most)} and {last}")
    return Target(provider, model.strip())


@dataclass(frozen=True)
class Swap:
    to: tuple[tuple[str, Target], ...]  # by the model that the code names; EVERY for all others; "embeddings" for any embedding model
    held: tuple[str, ...] = ()  # keys that the agent asks for and does not need any more

    def of(self, model: str | None, form: str | None = None) -> Target | None:
        known = dict(self.to)
        name = (model or "").removeprefix("models/")
        if form == "embeddings":
            return known.get(name) or known.get("embeddings")
        return known.get(name) or known.get(EVERY)

    @property
    def every(self) -> Target | None:
        return dict(self.to).get(EVERY)

    @property
    def keys(self) -> list[str]:
        return list(dict.fromkeys(one.answers.variable for _, one in self.to if one.answers.variable))

    def only(self, text: str) -> Swap:
        """What a person chose for one conversation answers everything."""
        return Swap(((EVERY, target(text)),), self.held)

    def written(self) -> str | dict[str, str]:
        return str(self.to[0][1]) if len(self.to) == 1 and self.to[0][0] == EVERY else {name: str(one) for name, one in self.to}


def read(value) -> Swap | None:
    """`deepseek/deepseek-chat`, or by the model in the code: `{gpt-5.6-luna: deepseek/deepseek-chat}`. ValueError says what is wrong."""
    if value is None or value == "" or value == {}:
        return None
    if isinstance(value, str):
        return Swap(((EVERY, target(value)),))
    if not isinstance(value, dict) or len(value) > 50 or not all(isinstance(name, str) and name.strip() for name in value):
        raise ValueError("swap in agent.yaml must be a provider and its model, or a list of them by the model in the code")
    return Swap(tuple((name.strip().removeprefix("models/"), target(one)) for name, one in value.items()))


# ---------- requests ----------


def form_of(path: str) -> str | None:
    """How a request is written, by the end of its address. None: it is no question to a model."""
    if path.endswith("/chat/completions"):
        return "chat"
    if path.endswith("/embeddings"):
        return "embeddings"
    if path.endswith("/responses"):
        return "responses"
    if path.endswith("/messages"):
        return "messages"
    return "gemini" if path.endswith((":generateContent", ":streamGenerateContent")) else None


def model_in(path: str, body) -> str | None:
    if found := re.search(r"/models/([^/:?]+):", path):
        return unquote(found[1])
    return body["model"] if isinstance(body, dict) and isinstance(body.get("model"), str) else None


def left_out(form: str, body: dict) -> tuple[dict, list[str]]:
    """The request without tools that only its own provider has, and their names."""
    names, tools = [], []
    for tool in body.get("tools") or []:
        if not isinstance(tool, dict):
            continue
        if form == "gemini":
            mine = {k: v for k, v in tool.items() if k in ("functionDeclarations", "function_declarations")}
            names += [k for k in tool if k not in mine]
        else:
            kind = tool.get("type")
            mine = tool if kind in (None, "function", "custom") else None
            names += [] if mine else [str(kind)]
        if mine:
            tools.append(mine)
    if "web_search_options" in body:
        names.append("web_search")
    body = {k: v for k, v in body.items() if k not in ("tools", "web_search_options")} | ({"tools": tools} if tools else {})
    if names and not tools:  # nothing is left to choose from
        body = {k: v for k, v in body.items() if k not in ("tool_choice", "toolConfig", "tool_config", "parallel_tool_calls")}
    return body, names


ONLY_OPENAI = {"store", "metadata", "service_tier", "prompt_cache_key", "prompt_cache_retention", "safety_identifier", "verbosity", "prediction", "modalities", "user",
               "reasoning_effort", "parallel_tool_calls"}
NO_TEMPERATURE = re.compile(r"(?:gpt-[5-9]|o\d)")
JSON = "Answer with JSON only, without anything around it. It has to fit this JSON Schema:\n"


def fitted(body: dict, to: Target) -> dict:
    """A chat request as the provider of `to` takes it."""
    body = {**body, "model": to.model}
    if to.provider == "openai":
        if "max_tokens" in body:
            body["max_completion_tokens"] = body.pop("max_tokens")
        if NO_TEMPERATURE.match(to.model):
            body = {k: v for k, v in body.items() if k not in ("temperature", "top_p", "presence_penalty", "frequency_penalty", "stop")}
        return body
    if to.provider != "openrouter":
        body = {k: v for k, v in body.items() if k not in ONLY_OPENAI}
    if "max_completion_tokens" in body:
        body["max_tokens"] = body.pop("max_completion_tokens")
    messages = [plain(one) for one in body.get("messages") or [] if isinstance(one, dict)]
    asked = body.get("response_format")
    if not to.answers.schemas and isinstance(asked, dict) and asked.get("type") == "json_schema":
        schema = (asked.get("json_schema") or {}).get("schema") or {}
        said = JSON + json.dumps(schema, ensure_ascii=False)
        at = next((i for i, one in enumerate(messages) if one.get("role") == "system" and isinstance(one.get("content"), str)), None)
        if at is None:
            messages.insert(0, {"role": "system", "content": said})
        else:
            messages[at] = {**messages[at], "content": f"{messages[at]['content']}\n\n{said}"}
        body["response_format"] = {"type": "json_object"}
        if to.provider == "anthropic":  # it takes no other
            del body["response_format"]
    if to.provider == "deepseek" and body.get("tools") and any(one.get("tool_calls") and "reasoning_content" not in one for one in messages):
        # DeepSeek wants the thoughts before a tool call back, and other forms have no place for them. Without thinking it does not ask for them.
        body = {**{k: v for k, v in body.items() if k != "reasoning_effort"}, "thinking": {"type": "disabled"}}
    return {**body, "messages": messages}


def plain(message: dict) -> dict:
    """`developer` is OpenAI's word for the system. Text in one piece where there is only text, as not all take a list."""
    parts = message.get("content")
    if isinstance(parts, list) and parts and all(isinstance(one, dict) and one.get("type") == "text" for one in parts):
        message = {**message, "content": "\n".join(str(one.get("text") or "") for one in parts)}
    return {**message, "role": "system"} if message.get("role") == "developer" else message


# ---------- what an agent asked for ----------


def seen(state_dir: Path, agent_id: str) -> list[str]:
    """The models that the code of an agent named so far, while it had a swap."""
    try:
        found = json.loads((state_dir / f"{agent_id}.asked.json").read_text(encoding="utf-8"))
        return [one for one in found if isinstance(one, str)]
    except (OSError, ValueError, TypeError):
        return []


def note(state_dir: Path, agent_id: str, model: str) -> None:
    if model not in (known := seen(state_dir, agent_id)) and len(known) < 50:
        (state_dir / f"{agent_id}.asked.json").write_text(json.dumps([*known, model], ensure_ascii=False), encoding="utf-8")


# ---------- the usual one ----------

FILE = ".model.json"


def usual(state_dir: Path) -> str | None:
    """The model a person chose for agents that have none that works. It is offered, and never taken without them."""
    try:
        return str(target(json.loads((state_dir / FILE).read_text(encoding="utf-8"))))
    except (OSError, ValueError, TypeError):
        return None


def set_usual(state_dir: Path, text: str) -> None:
    if text:
        (state_dir / FILE).write_text(json.dumps(str(target(text))), encoding="utf-8")
    else:
        (state_dir / FILE).unlink(missing_ok=True)


def listed() -> list[dict]:
    from dock import keys

    return [
        {"id": name, "name": one.name, "variable": one.variable, "ready": one.variable is None or bool(keys.value(one.variable)),
         **({"base": one.base, "custom": True} if name in CUSTOM_PROVIDERS else {})}
        for name, one in all_answers().items()
    ]
