"""The card in which an A2A agent says what it is. Used by its process, and by the service when a person wants to add it."""

from __future__ import annotations

from urllib.parse import urlsplit

import httpx
from a2a.client import A2ACardResolver
from a2a.client.errors import AgentCardResolutionError
from a2a.types.a2a_pb2 import AgentCard

CARDS = ("/.well-known/agent-card.json", "/.well-known/agent.json")  # the second is where it was before version 0.3


class Problem(Exception):
    """One sentence for a person."""


def origin(address: str) -> tuple:
    parts = urlsplit(address)
    return parts.scheme, parts.hostname, parts.port or {"https": 443, "http": 80}.get(parts.scheme)


def base_of(address: str) -> str:
    """A person may also paste the address of its card."""
    address = address.strip()
    return next((address.removesuffix(card) for card in CARDS if address.endswith(card)), address).rstrip("/")


async def card_of(http: httpx.AsyncClient, address: str) -> AgentCard:
    """What it says about itself. Raises Problem."""
    base = base_of(address)
    for path in CARDS:
        try:
            return await A2ACardResolver(http, base).get_agent_card(relative_card_path=path)
        except AgentCardResolutionError as error:
            if error.status_code == 404:
                continue
            raise Problem(explained(error, urlsplit(base).netloc)) from error
        except (ValueError, TypeError) as error:
            raise Problem(f"{urlsplit(base).netloc} answered with something that is no agent card") from error
    raise Problem(f"There is no A2A agent at {base}")


def explained(error: Exception, host: str) -> str:
    cause: BaseException | None = error
    while cause is not None:
        if isinstance(cause, httpx.HTTPStatusError):
            code = cause.response.status_code
            return f"{host} did not accept the token, or needs one" if code in (401, 403) else f"{host} answered {code}"
        if isinstance(cause, httpx.TimeoutException):
            return f"{host} did not answer in time"
        if isinstance(cause, httpx.RequestError):
            return f"{host} cannot be reached"
        cause = cause.__cause__
    return str(getattr(error, "message", "") or error).splitlines()[0][:300] if str(error).strip() else f"{host} answered with an error"
