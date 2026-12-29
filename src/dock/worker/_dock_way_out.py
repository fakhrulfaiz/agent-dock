"""Behind a fence the only way out is the proxy in HTTPS_PROXY. aiohttp does not look at that by itself, so its code would seem to have no network."""

import importlib.abc
import importlib.util
import os
import sys

NAME = "aiohttp.client"


class Wrapped(importlib.abc.Loader):
    def __init__(self, real) -> None:
        self.real = real

    def create_module(self, spec):
        return self.real.create_module(spec)

    def exec_module(self, module) -> None:
        self.real.exec_module(module)
        made = module.ClientSession.__init__

        def start(session, *args, **named) -> None:
            named["trust_env"] = True
            made(session, *args, **named)

        module.ClientSession.__init__ = start


class Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name != NAME:
            return None
        sys.meta_path.remove(self)  # it is asked once, and must not find itself
        spec = importlib.util.find_spec(name)
        if spec and spec.loader:
            spec.loader = Wrapped(spec.loader)
        return spec


def use() -> None:
    if os.environ.get("DOCK_FENCED") and NAME not in sys.modules:
        sys.meta_path.insert(0, Finder())
