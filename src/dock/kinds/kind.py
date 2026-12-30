"""What the service knows about a kind of agent before a process of it runs."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from dock import fence
from dock.starters import USUAL
from dock.templates import Code

if TYPE_CHECKING:
    from dock.agents import Agent


@dataclass(frozen=True)
class Starter:
    """A new agent: writes its files from what a person filled in."""

    id: str
    name: str
    make: Callable[[str, dict], dict[str, str]]  # (id of the agent, the form) -> text by file name
    blank: bool = False  # nothing to fill in: it opens in the editor
    choices: Sequence[dict] = ()  # what its form on the page offers
    form: str = ""  # the part of the page's form it needs; empty for the usual name and description
    providers: Sequence[str] = USUAL  # of models, when its form asks for one
    checks: bool = False  # its form can ask what must be right, and the agent then checks its answers and writes them again
    about: str = ""  # one sentence for a person who has to choose
    architecture: str = ""  # the way the agent works, by its usual name; the form lists these together
    picture: Sequence[tuple[str, str]] = ()  # of an architecture: the lines of its graph, from `start` to `end`
    prompt: str = ""  # what the prompt of a template's form begins with
    fields: Sequence[dict] = ()  # of a template's form, see dock.templates
    tools: Sequence[str] | None = None  # ticked at first in a template's form; None when it takes no tools
    icon: str = ""  # when it is not that of its kind
    group: str = ""  # what it stands under for a person; empty for the name of its kind
    folder: bool = False  # its form can ask for the folder it works in


@dataclass(frozen=True)
class Setting:
    """A field of agent.yaml that only some kinds have."""

    name: str
    label: str
    hint: str = ""
    choices: Sequence[dict] = ()  # `id` and `name`, when only these are possible
    folder: bool = False  # it is a folder of this computer


def has_entry(agent: Agent) -> None:
    if not re.fullmatch(r"[\w.]+:\w+", agent.entry):
        raise ValueError("entry in agent.yaml must look like module:object")


@dataclass(frozen=True)
class Kind:
    name: str  # for people
    adapter: str  # its module in worker/
    file: str  # where its code usually is
    starters: tuple[Starter, ...]
    icon: str = ""  # what the page draws for it; an agent with a `program` has the one of that
    shared: bool = False  # one process serves several runs at once; the ability `shared` says the same
    processes: int | None = None  # most at once for one agent; None is DOCK_CREW_PROCESSES
    stops: bool = False  # a run can be stopped without ending the process; true of every kind that is `shared`
    picture: bool = False  # it has a graph or a crew to draw; the ability `picture` says the same
    waits: bool = False  # a question holds the process; the ability `waits` says the same
    own_models: bool = False  # its program knows the models: without `models` in agent.yaml, a caller may name any of them
    code: bool = True  # the agent's folder has its code and packages
    harness: bool = False  # its parts are files that the page shows as cards, see dock.harness
    apart: tuple[str, ...] = ()  # folders beside its code that it writes itself, so no part of a version
    state: bool = False  # it has values with names that a page can be shown, see dock.pages
    files: str = "message"  # how it gets files: text as part of the message and pictures shown to its model, or "path"
    sees: tuple[str, ...] = ("image/*", "application/pdf")  # what its model can be shown of a message, when `accepts` in agent.yaml has it
    connects: bool = True  # its model can be asked through agent-dock, see dock.connections
    again: bool = False  # a run can go on from an earlier step; the ability `again` says the same
    here: bool = True  # it runs where we say, with a model and tools of ours; False when it is somewhere else
    settings: tuple[Setting, ...] = ()
    input_label: str | None = None  # what `input` in agent.yaml names; None when it is not used
    output: bool = False  # whether `output` in agent.yaml is used
    templates: Code | None = None  # how the code of its templates is written
    packages: tuple[str, ...] = ()  # what an agent of this kind always needs
    least: tuple[str, ...] = ()  # the oldest of them that our adapter works with, such as crewai>=1.14
    made_by: dict[str, tuple[str, ...]] = field(default_factory=dict)  # packages, and their names that make its entry, to recognise code from elsewhere
    docs: str = ""  # the list of pages (llms.txt) of its official documentation
    asks_note: str = ""  # the same for other agents
    tools_note: str = ""  # how its code gets the tools of MCP servers, when it does not get them by itself
    editor: Callable | None = None  # changes what the picture shows, see dock.edit; made from the agent and its files
    # Raises ValueError with one sentence: a wrong setting, or something missing on this computer.
    check: Callable[[Agent], None] = has_entry
    # For programs that are not ours. What starts it, instead of our worker, and what has to run after its files changed.
    command: Callable[[Agent], list[str]] | None = None
    build: Callable[[Agent], list[list[str]]] | None = None
    places: tuple[str, ...] = ()  # variables that say where its tools keep things; its build gets them too
    sources: tuple[str, ...] = (".py", ".yaml", ".yml", ".toml")  # files that are its code; an agent may write others into its own folder
    logo: Callable[[Agent], str] | None = None  # when the icon depends on the agent
    own_account: Callable[[Agent], dict | None] = lambda agent: None  # the account of a program it uses: `program`, `account`, `signed_in`
    # Packages of npm it needs in its sandbox, when it runs in one: `agent.there` is then the folder of agent-dock there.
    installs: Callable[[Agent], dict | None] = lambda agent: None  # `packages`, and `scripts`: those that may run something then
    elsewhere: Callable[[Agent], dict[str, str]] | None = None  # files that another server needs to run it, by name
    bundled: Callable[[Agent], str | None] = lambda agent: None  # the program of dock.programs that an image with it needs
    # What its adapter needs beside the usual, in `load`.
    options: Callable[[Agent], dict] = lambda agent: {}
    # Behind a fence (dock.fence): what it needs beside its folder, and whether its program makes namespaces of its own there.
    needs: Callable[[Agent], fence.Needs] = lambda agent: fence.Needs()
    nests: bool = False
    # Extra variables for its process, given the folder with its saved state.
    environment: Callable[[Agent, Path], dict[str, str]] = lambda agent, state: {}
