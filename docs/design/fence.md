# A fence for agents on this computer

For people who build agent-dock. The guide is [fence.md](../fence.md).

## Goal

A third place to run, between "as you" and "in a sandbox": `runs_in: fence`. The agent runs on this computer, but it writes only its own folder
and what it needs, does not see the person's home folder, and reaches only the sites on its list, or one a person just allowed.

Not the goal: to hold code that attacks the kernel, or to replace a sandbox of its own computer. Memory and processor are not limited.

## Two ways, compared

| | Anthropic's `sandbox-runtime` (`srt`) | `bwrap` from Python, with a proxy of our own |
|---|---|---|
| To install | Node 22, the npm package, `bwrap`, `socat`, `ripgrep` | `bwrap` |
| Files | All can be read, apart from what is denied | Nothing is there, apart from what is given |
| Asking about a site | Only as a library, so it needs a Node program of ours between | A function call in the service |
| Unix sockets | A seccomp filter | Not needed: a socket that is not mounted cannot be opened, and a network of its own has its own abstract sockets |
| Pinned version | The npm package; the three programs are those of the system | Our code is pinned with agent-dock; `bwrap` is that of the system |
| Also gives | SOCKS, macOS, Windows (alpha), and it is maintained by others | Linux only, HTTP and HTTPS only |

**Chosen: `bwrap` directly.** Starting from an empty root is stronger than a list of denied places: a new file with a secret, a drive under `/mnt`
or a socket under `/run` is not there, without anybody naming it. agent-dock needs no Node, one program is to install, and asking a person is
plain Python. The cost is a small proxy that we keep (`fence.py`), and that a program which speaks neither HTTP nor HTTPS gets no network.
No code of `sandbox-runtime` was copied.

## How it is built

`fence.py` makes one fence for each process: an agent's process, one step of its build, the install of its packages, and each MCP server given
as a command. `system/posix.py` says whether a fence can be made here. It tries once with `bwrap`; on Windows the answer is no.

**Files.** The root is empty. Read only: `/usr`, `/etc`, `/opt` and their links, the Python of the service and of uv and pyenv, the programs it
starts, its message files. Writable: its folder, the folder of a coding agent, `state/<agent>.fence/` (a private home, its conversations, its
packages) and a `/tmp` of its own, which goes with the process. The root is then made read-only, so a write elsewhere fails and is not lost
silently.

**Read-only inside what is writable**, as something outside the fence reads or runs it: `agent.yaml` (it says what the fence is), `tests.yaml`,
`.git/config`, `.git/hooks`, `.claude`, `.vscode`, `.idea`, `.mcp.json`, `.envrc`, `.venv`. `.env` files are covered with an empty file.

**Network.** A network namespace of its own has only loopback. `worker/_dock_fenced.py` listens there and passes each connection through a Unix
socket to the service: the proxy, the port of a model connection, and listed ports of this computer. The proxy takes `CONNECT` and plain HTTP,
resolves a name only after it is allowed, and refuses a name that leads to this computer. agent-dock's own port is always refused.

**Asking.** The proxy holds the request and the run gets an event, which takes the path of a question about a tool: the message ends with
"input required", the process waits, the next message answers. It asks only when exactly one run is in the process and that run came from the
chat of the page, or from an agent that was asked by such a run, or from `dock run` in a terminal.

## Decisions

- **`runs_in: fence` with the `network` of a sandbox.** Left out: nothing is on the list, and a person is asked. `none`: nothing, and nobody is
  asked. A list: those, and a person is asked about others.
- **Only the chat of the page can allow**, and `dock run` in a terminal. Every other way (apps, A2A programs, AG-UI, JSON, MCP, workflow steps,
  `dock send`, which timers use, tests, tries) may have nobody there, or a program that would say yes to itself.
- **Ways to answer are Allow and Do not allow.** An allow lasts while the process lives. A lasting one is the list.
- **Nobody answers:** as for a tool, the run fails after `DOCK_ANSWER_MINUTES`, and the request is refused.
- **A private home for each agent**, not the person's. Caches and settings persist there and are not shared, so one agent cannot change the
  packages of another.
- **A site on this computer is listed with its port.** Inside, `localhost` is the agent's own, and programs do not send it to a
  proxy, so it cannot be asked about.
- **Coding agents get their sign-in file, not their settings folder.** The folders of Claude Code and Codex hold hooks and MCP servers that run
  outside the fence, and every conversation of the person.
- **Coding agents may make namespaces inside** (`Kind.nests`), as Codex puts its commands in a sandbox of its own. Others may not
  (`--disable-userns`, where `bwrap` has it).
- **Saving a change to a fenced agent ends its processes first.** A file that is replaced outside is no longer covered inside a running one.
- **A fenced agent keeps its conversations apart** from those without the fence, as one in a sandbox does. What it saved is read by its
  framework, which should not read it outside.
- **Installing is inside the fence too**, with the package registries added. A `pyproject.toml` can name code that runs during the install.

## Limits

- What the agent writes stays. Taking the fence off, or running its files yourself, means trusting it. Files that your tools run
  (`.envrc`, `.git/hooks`, `.claude`) are kept read-only only when they are there already.
- A site on the list can be given anything the agent can read. A name is checked, not what is sent; an HTTPS connection is not opened.
- A `.env` file made or replaced while a process runs is not covered in it. So is `agent.yaml` changed in your own editor while it runs.
- Kernel flaws are not covered. There is no seccomp filter.
- MCP servers with an address, agents it may ask, a connection and the judge of tests are reached by agent-dock, outside.
- A refused file cannot be told from one that is missing, so the run does not say it.
