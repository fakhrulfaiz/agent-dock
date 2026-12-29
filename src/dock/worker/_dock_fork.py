"""Going on from an earlier state of a LangGraph run, with other values in it than it had. See docs/run-again.md."""

from __future__ import annotations

import dataclasses
from collections import defaultdict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import START
from langgraph.types import Command, StateUpdate

from _dock_graph_view import like as like_graph

MESSAGES = {"human": HumanMessage, "user": HumanMessage, "ai": AIMessage, "assistant": AIMessage, "system": SystemMessage, "tool": ToolMessage}


class Unfit(Exception):
    """A value that cannot be put into the state."""


def as_message(value):
    """A message as the page has it, as one of LangChain. Anything else stays."""
    kind = MESSAGES.get(str(value.get("type") or value.get("role"))) if isinstance(value, dict) and "content" in value else None
    return kind(**{name: one for name, one in value.items() if name not in ("type", "role")}) if kind else value


def put_back(old, new, read):
    """The value that a person changed as text, as what the code of the agent had there: what is the same stays the same object. `read` gives a value as the person saw it."""
    seen = read(old)
    if seen == new:
        return old
    if isinstance(old, str) and isinstance(new, str) and "***" in new and seen != old:
        raise Unfit("It has the value of a key in it, which is hidden here. Take the *** out")
    if isinstance(old, (list, tuple, set, frozenset)) and isinstance(new, list):
        return type(old)(items(list(old), new, read)) if type(old) in (list, tuple, set, frozenset) else items(list(old), new, read)
    if isinstance(new, dict) and not isinstance(old, dict) and old is not None:
        return like(old, new, read)
    if isinstance(old, dict) and isinstance(new, dict):
        return {name: put_back(old[name], value, read) if name in old else value for name, value in new.items()}
    return new


def items(old: list, new: list, read) -> list:
    """Each of a list as the one it was: the one that is still the same, else the one at its place, else one of the kind of its neighbours."""
    left = [(read(one), one) for one in old]
    # One that is the same is taken first, so a list from which one was removed keeps the others.
    same: dict[int, object] = {}
    begin = 0
    for i, value in enumerate(new):
        at = next((k for k in range(begin, len(left)) if left[k][0] == value), None)
        if at is not None:
            same[i], begin = left[at][1], at + 1
    kept = {id(one) for one in same.values()}
    free = {i: one for i, one in enumerate(old) if id(one) not in kept}
    found = []
    for i, value in enumerate(new):
        if i in same:
            found.append(same[i])
        elif i in free and type(read(free[i])) is type(value):
            found.append(put_back(free[i], value, read))
        elif isinstance(value, dict) and old and not isinstance(old[0], dict):
            found.append(like(old[0], value, read, new_one=True))
        else:
            found.append(value)
    return found


def like(old, new: dict, read, new_one: bool = False):
    """An object with these fields, of the class that `old` has."""
    if isinstance(old, BaseMessage):
        kind = MESSAGES.get(str(new.get("type", old.type)))
        if kind is None:
            raise Unfit(f"There is no message of the type {new.get('type')}")
        fields = {name: value for name, value in new.items() if name != "type"}
        if not new_one and new.get("type", old.type) == old.type:
            # Its id stays, but not what the provider counted or signed for the text that was there.
            return old.model_copy(update={"tool_calls": [], **fields} if hasattr(old, "tool_calls") else fields)
        return kind(**fields)
    if dataclasses.is_dataclass(old):
        before = {} if new_one else {field.name: getattr(old, field.name) for field in dataclasses.fields(old) if field.init}
        return type(old)(**{**before, **{name: put_back(before[name], value, read) if name in before else value for name, value in new.items()}})
    if hasattr(type(old), "model_validate"):
        before = {} if new_one else {name: getattr(old, name) for name in type(old).model_fields}
        return type(old).model_validate({**before, **{name: put_back(before[name], value, read) if name in before else value for name, value in new.items()}})
    raise Unfit(f"Its {type(old).__name__} cannot be changed here")


def updates(builder, before, after, values: dict) -> list[StateUpdate]:
    """What makes the state after some steps have other values. It counts as given by those steps, so that what comes next is chosen again.
    `before` and `after`: the state in which these steps began, and the one they left."""
    names = list(dict.fromkeys(task.name for task in before.tasks))
    found = []
    for i, name in enumerate(names):
        value, node = values if i == 0 else None, builder.nodes.get(name)
        if node is not None and node.ends:  # the node itself said where to go, with a Command
            if any(task.path and task.path[0] == "__pregel_push" for task in after.tasks):
                raise Unfit(f"{name} sent the next steps values of their own, so nothing can be changed after it")
            drawn = {end for start, end in builder.edges if start == name}
            value = Command(update=value, goto=[task.name for task in after.tasks if task.name not in drawn])
        found.append(StateUpdate(value, name))
    return found


def alone(graph, name: str):
    """The graph with only one way in, straight to this node. What comes after it stays, so that the node still decides where it would go."""
    builder = like_graph(graph.builder)
    builder.edges = {(begin, end) for begin, end in builder.edges if begin != START} | {(START, name)}
    builder.branches = defaultdict(dict, {begin: ways for begin, ways in builder.branches.items() if begin != START})
    made = builder.compile(checkpointer=graph.checkpointer, store=graph.store, cache=getattr(graph, "cache", None), name=graph.name)
    return made.copy({one: getattr(graph, one) for one in ("config", "step_timeout", "retry_policy") if hasattr(graph, one)})
