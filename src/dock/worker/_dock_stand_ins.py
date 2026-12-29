"""Stand-ins for packages that are not installed yet, so that the code of an agent can be imported and its graph shown.

Anything can be taken from one, called, subclassed or used as a decorator. Nothing happens. Only for a look: an agent never answers with them.
"""

from __future__ import annotations

import importlib.abc
import importlib.machinery
import sys
import types


def is_dunder(name: str) -> bool:
    return name.startswith("__") and name.endswith("__")


class Kind(type):
    def __getattr__(cls, name: str):
        if is_dunder(name):
            raise AttributeError(name)
        return made(name)

    def __iter__(cls):
        return iter(())

    def __or__(cls, other):
        return cls

    __ror__ = __or__


class StandIn(metaclass=Kind):
    def __new__(cls, *args, **kwargs):
        return decorated(args, kwargs) or super().__new__(cls)

    def __init__(self, *args, **kwargs) -> None:
        pass

    def __init_subclass__(cls, **kwargs) -> None:
        pass

    def __class_getitem__(cls, item):
        return cls

    @classmethod
    def __get_pydantic_core_schema__(cls, source, handler):
        from pydantic_core import core_schema

        return core_schema.any_schema()

    def __getattr__(self, name: str):
        if is_dunder(name):
            raise AttributeError(name)
        return StandIn()

    def __call__(self, *args, **kwargs):
        return decorated(args, kwargs) or StandIn()

    def __iter__(self):
        return iter(())

    def __bool__(self) -> bool:  # torch.cuda.is_available(), for example
        return False

    def __len__(self) -> int:
        return 0

    def __int__(self) -> int:
        return 0

    def __float__(self) -> float:
        return 0.0

    __index__ = __int__

    def __contains__(self, item) -> bool:
        return False

    def __getitem__(self, item):
        return StandIn()

    def __setitem__(self, item, value) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *error) -> None:
        pass


def _same(self, *others):
    return StandIn()


for _name in ("add", "sub", "mul", "truediv", "floordiv", "mod", "pow", "matmul", "and", "or", "xor", "neg", "invert"):
    setattr(StandIn, f"__{_name}__", _same)
    setattr(StandIn, f"__r{_name}__", _same)


def decorated(args: tuple, kwargs: dict):
    """What a decorator gets stays as it is."""
    return args[0] if len(args) == 1 and not kwargs and isinstance(args[0], types.FunctionType) else None


def made(name: str) -> type:
    return Kind(name, (StandIn,), {})


class Module(types.ModuleType):
    __version__ = "0.0.0"

    def __getattr__(self, name: str):
        if is_dunder(name):
            raise AttributeError(name)
        found = made(name)
        setattr(self, name, found)
        return found


class Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self, names: list[str]) -> None:
        self.names = names

    def find_spec(self, fullname, path=None, target=None):
        if any(fullname == name or fullname.startswith(f"{name}.") for name in self.names):
            return importlib.machinery.ModuleSpec(fullname, self, is_package=True)
        return None

    def create_module(self, spec):
        return Module(spec.name)

    def exec_module(self, module) -> None:
        pass


def use(names: list[str]) -> None:
    sys.meta_path.insert(0, Finder(names))  # before those that are installed: some would download a model
