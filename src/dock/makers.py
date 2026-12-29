"""Who made a key: where a person gets one, and whether it works. Asks that provider only, and only when a person wants to know."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

from dock import keys
from dock.connections import address_of
from dock.files import FileProblem

log = logging.getLogger("dock")


@dataclass(frozen=True)
class Maker:
    name: str
    variable: str  # the usual name of its key
    page: str  # where a person gets one
    models: str  # the path of its list of models, or of something else that needs the key and costs nothing
    address: str = ""  # empty: that of its connection
    header: str = "Authorization"
    more: tuple[tuple[str, str], ...] = ()
    others: tuple[str, ...] = ()  # other usual names of its key


MAKERS = {
    "deepseek": Maker("DeepSeek", "DEEPSEEK_API_KEY", "https://platform.deepseek.com/api_keys", "/models"),
    "openai": Maker("OpenAI", "OPENAI_API_KEY", "https://platform.openai.com/api-keys", "/models"),
    "anthropic": Maker("Anthropic", "ANTHROPIC_API_KEY", "https://platform.claude.com/settings/keys", "/v1/models", "https://api.anthropic.com", "x-api-key",
                       (("anthropic-version", "2023-06-01"),)),
    "gemini": Maker("Gemini", "GOOGLE_API_KEY", "https://aistudio.google.com/apikey", "/v1beta/models", header="x-goog-api-key", others=("GEMINI_API_KEY",)),
    "groq": Maker("Groq", "GROQ_API_KEY", "https://console.groq.com/keys", "/models", "https://api.groq.com/openai/v1"),
    "firecrawl": Maker("Firecrawl", "FIRECRAWL_API_KEY", "https://www.firecrawl.dev/app/api-keys", "/v2/team/credit-usage", "https://api.firecrawl.dev"),
}

MODELS = MAKERS.keys() - {"firecrawl"}  # those with models that can write


def maker_of(name: str) -> str | None:
    """By its name: the usual one, or that with something after it for another account."""
    return next((key for key, m in MAKERS.items() if any(name == usual or name.startswith(f"{usual}_") for usual in (m.variable, *m.others))), None)


def listed() -> list[dict]:
    return [{"id": key, "name": m.name, "variable": m.variable, "page": m.page, "models": key in MODELS} for key, m in MAKERS.items()]


async def attempt(name: str) -> dict:
    """`works`: yes, no, or None when nobody can tell."""
    value, key = keys.value(name), maker_of(name)
    if value is None:
        raise FileProblem("This key is not set", 404)
    if key is None:
        raise FileProblem("agent-dock does not know who made this key, so it cannot try it", 422)
    maker = MAKERS[key]
    try:
        address = maker.address or address_of(key)
        async with httpx.AsyncClient(timeout=15) as client:
            answer = await client.get(address + maker.models, headers={maker.header: f"Bearer {value}" if maker.header == "Authorization" else value, **dict(maker.more)})
    except (httpx.HTTPError, ValueError) as error:  # ValueError: an address or a key that cannot be sent
        log.warning("The key %s could not be tried: %s", name, type(error).__name__)
        return {"works": None, "says": f"{maker.name} could not be reached"}
    if answer.status_code == 200:
        return {"works": True, "says": f"{maker.name} accepts it"}
    if answer.status_code == 401 or (key == "gemini" and answer.status_code == 400):  # Google calls a wrong key a bad request
        return {"works": False, "says": f"{maker.name} does not accept it"}
    return {"works": None, "says": f"{maker.name} answered {answer.status_code}, so this is not clear"}
