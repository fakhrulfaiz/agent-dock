"""Behind a fence the only way out is the proxy in HTTPS_PROXY. Two libraries do not always look at that, so their code would seem to have no network:
aiohttp never does by itself, and httpx, or httpx2 which newer libraries bring, does not once code gives it a transport of its own, as clients that try again do."""

import importlib.abc
import importlib.util
import os
import sys

HERE = ("127.0.0.1", "localhost", "::1", "[::1]")  # NO_PROXY of the fence


def aiohttp_client(module) -> None:
    made = module.ClientSession.__init__

    def start(session, *args, **named) -> None:
        named["trust_env"] = True
        made(session, *args, **named)

    module.ClientSession.__init__ = start


def httpx_transports(module) -> None:
    for kind, handle, close in ((module.HTTPTransport, "handle_request", "close"), (module.AsyncHTTPTransport, "handle_async_request", "aclose")):
        through(kind, handle, close)


def through(kind, handle: str, close: str) -> None:
    """Gives each transport without a proxy a second one with it, for every address that is not here."""
    made, handled, closed = kind.__init__, getattr(kind, handle), getattr(kind, close)

    def start(self, *args, **named) -> None:
        made(self, *args, **named)
        self._dock_out = None
        if named.get("proxy") is None and named.get("uds") is None and len(args) < 7:  # both can only follow the first six
            self._dock_out = kind.__new__(kind)
            made(self._dock_out, *args, **named | {"proxy": os.environ["HTTPS_PROXY"]})

    def way(self, request):
        out = getattr(self, "_dock_out", None)
        return self if out is None or request.url.host in HERE else out

    if close == "aclose":
        async def end(self) -> None:
            if out := getattr(self, "_dock_out", None):
                await closed(out)
            await closed(self)
    else:
        def end(self) -> None:
            if out := getattr(self, "_dock_out", None):
                closed(out)
            closed(self)

    kind.__init__ = start
    setattr(kind, handle, lambda self, request: handled(way(self, request), request))
    setattr(kind, close, end)


CHANGES = {"aiohttp.client": aiohttp_client, "httpx._transports.default": httpx_transports, "httpx2._transports.default": httpx_transports}


class Wrapped(importlib.abc.Loader):
    def __init__(self, real, change) -> None:
        self.real, self.change = real, change

    def create_module(self, spec):
        return self.real.create_module(spec)

    def exec_module(self, module) -> None:
        self.real.exec_module(module)
        try:
            self.change(module)
        except AttributeError:  # another version of it, which stays as it is
            pass


class Finder(importlib.abc.MetaPathFinder):
    def __init__(self, changes: dict) -> None:
        self.left = dict(changes)

    def find_spec(self, name, path=None, target=None):
        change = self.left.pop(name, None)  # asked once for each, so that it does not find itself
        spec = importlib.util.find_spec(name) if change else None
        if spec and spec.loader:
            spec.loader = Wrapped(spec.loader, change)
        return spec


def change(changes: dict) -> None:
    """Changes modules, by their name, once the agent's code imports them."""
    sys.meta_path.insert(0, Finder(changes))


def use() -> None:
    if os.environ.get("DOCK_FENCED") and os.environ.get("HTTPS_PROXY"):
        change(CHANGES)
