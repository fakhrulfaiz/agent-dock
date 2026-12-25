"""A program in any language that speaks our messages: docs/any-language.md. A process for each running message."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from dock import fence, starters
from dock.config import words
from dock.kinds.kind import Kind, Setting, Starter

# An agent may write .json and .xml into its folder, so only those that are code by their name.
SOURCES = (".yaml", ".yml", ".toml", "package.json", "package-lock.json", "tsconfig.json", "pom.xml", ".go", ".mod", ".sum", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".rs", ".lock", ".java", ".kt", ".kts", ".gradle",
           ".cs", ".csproj", ".fs", ".c", ".h", ".cc", ".cpp", ".hpp", ".rb", ".php", ".swift", ".ex", ".exs", ".lua", ".sh", ".py", ".zig", ".dart", ".scala")
# Where the tools of the languages keep what they downloaded, when it is not the usual place.
PLACES = ("GOPATH", "GOCACHE", "GOMODCACHE", "GOROOT", "GOTOOLCHAIN", "CARGO_HOME", "RUSTUP_HOME", "JAVA_HOME", "DOTNET_ROOT", "DENO_DIR", "BUN_INSTALL")
LOGOS = {"node": "javascript", "deno": "javascript", "bun": "javascript", "npm": "javascript", "npx": "javascript", "go": "go", "cargo": "rust", "rustc": "rust",
         "java": "java", "javac": "java", "mvn": "java", "gradle": "java", "python": "python", "python3": "python", "uv": "python"}


def found(agent, word: str) -> str | None:
    """The program a command names: in the agent's folder when it has a / in it, or else on the PATH."""
    if agent.in_sandbox:  # it is looked for there
        return word
    if "/" in word or "\\" in word:
        path = agent.directory / word
        return shutil.which(path.name, path=str(path.parent)) if path.name else None
    return shutil.which(word)


def command(agent) -> list[str]:
    first, *rest = words(agent.command)
    return [found(agent, first) or first, *rest]


def build(agent) -> list[list[str]]:
    """Several commands have && in between. There is no shell, so this works in the same way everywhere."""
    steps: list[list[str]] = [[]]
    for word in words(agent.build or ""):
        if word == "&&":
            steps.append([])
        else:
            steps[-1].append(word)
    return [[found(agent, step[0]) or step[0], *step[1:]] for step in steps if step]


def check(agent) -> None:
    if not words(agent.command or ""):
        raise ValueError("command in agent.yaml is missing. It starts the program, such as: node agent.mjs")
    for name in ("entry", "input", "output"):
        if getattr(agent, name):
            raise ValueError(f"A program does not use {name} in agent.yaml. Remove it")
    if agent.in_sandbox:
        return
    built = build(agent)
    for first in (*(step[0] for step in built), command(agent)[0]):
        if not Path(first).is_absolute():
            if "/" in first or "\\" in first:
                if built:  # the build makes it
                    continue
                raise ValueError(f"There is no program {first} in the folder of the agent")
            raise ValueError(f"{first} is not installed, or agent-dock cannot find it. Install it and start agent-dock again")


def needs(agent) -> fence.Needs:
    """What it starts and what builds it, when that is not in a system folder."""
    built = [step[0] for step in build(agent)]
    return fence.Needs(tools=[*(word for word in (*built, command(agent)[0]) if not Path(word).is_relative_to(agent.directory)), "node", "git"])


def logo(agent) -> str:
    for text in (agent.build, agent.command):
        if found := words(text or ""):
            name = re.split(r"[/\\]", found[0])[-1].removesuffix(".exe")
            if name in LOGOS:
                return LOGOS[name]
    return KIND.icon


def javascript(agent_id: str, data: dict) -> dict[str, str]:
    return {
        "agent.yaml": starters.about(data, framework="program", command="node agent.mjs"),
        "agent.mjs": starters.example("agent.mjs"), "dock.mjs": starters.example("dock.mjs"),
    }


def go(agent_id: str, data: dict) -> dict[str, str]:
    return {
        "agent.yaml": starters.about(data, framework="program", command=".build/agent", build="go build -o .build/ ."),
        "main.go": starters.example("main.go"), "dock.go": starters.example("dock.go"), "go.mod": "module agent\n\ngo 1.22\n",
    }


def recognise(read) -> tuple[dict, dict[str, str]] | None:
    """(settings, files to add) for a folder with a program. `read` gives the text of a file, or None."""
    if (module := read("go.mod")) is not None:
        name = re.search(r"^module\s+(\S+)", module, re.MULTILINE)
        added = {} if read("dock.go") is not None else {"dock.go": starters.example("dock.go")}
        name = re.sub(r"/v\d+$", "", name[1]).split("/")[-1] if name else "agent"
        return {"command": f".build/{name}", "build": "go build -o .build/ ."}, added
    if (package := read("package.json")) is not None:
        try:
            about = json.loads(package)
            main = about.get("main") if isinstance(about, dict) else None
        except ValueError:
            about, main = {}, None
        first = main if isinstance(main, str) else next((n for n in ("agent.mjs", "index.mjs", "index.js", "main.js", "server.js", "src/index.js") if read(n) is not None), "agent.mjs")
        needs = isinstance(about, dict) and about.get("dependencies")
        added = {} if read("dock.mjs") is not None else {"dock.mjs": starters.example("dock.mjs")}
        return {"command": f'node "{first}"' if " " in first else f"node {first}", "build": ("npm ci" if read("package-lock.json") is not None else "npm install") if needs else ""}, added
    if (cargo := read("Cargo.toml")) is not None:
        name = re.search(r'^name\s*=\s*"([^"]+)"', cargo, re.MULTILINE)
        return {"command": f"target/release/{name[1] if name else 'agent'}", "build": "cargo build --release"}, {}
    return None


KIND = Kind(
    name="Other language", icon="code", state=True, files="path", adapter="", file="agent.yaml", check=check, command=command, build=build, needs=needs, logo=logo, places=PLACES, sources=SOURCES, waits=True,
    settings=(Setting("command", "Command that starts it", "node agent.mjs"), Setting("build", "Command that builds it", "Empty when there is nothing to build")),
    asks_note="Your program asks with run.askAgent(\"writer\", \"…\") in JavaScript, and run.AskAgent in Go.",
    tools_note="Your program uses them with run.use(\"github_search\", { query: \"…\" }) in JavaScript, and run.Use in Go. run.tools lists them.",
    starters=(
        Starter("javascript", "JavaScript", javascript, blank=True, icon="javascript", group="JavaScript",
                about="A program for Node.js with a small helper file, and no packages. It opens in Code."),
        Starter("go", "Go", go, blank=True, icon="go", group="Go",
                about="A program in Go with a small helper file, built when its code changes. Go has to be installed. It opens in Code."),
    ),
)
