# Agents in a sandbox

For people who build agent-dock. The guide is [sandbox.md](../sandbox.md).

## The idea

The [contract](contract.md) is JSON lines over standard input and output. Agentry Sandbox can start a program in a sandbox and carry both, so only the place of
the process changes. The executor, the page, questions, Stop and tokens know nothing of it.

`Remote` in `sandbox.py` has the parts of asyncio's `Process` and of `system.Group` that `process.py` uses. It speaks the Connect protocol of E2B's `envd` through
the relay of the service: `Start` (a stream), `SendInput`, `CloseStdin` and `SendSignal`, all in JSON, so no generated code is needed.

## In the sandbox

`agent-dock/` in the workspace holds `agent/` (its files), `worker/` (our adapters), `state/` (its saved conversations), `work/` (for coding agents) and what was installed.
A copy that somebody changes with **Ask** is tried in `agent-dock-copy/` of the same sandbox.

`worker/_dock_there.py` is our helper there. It runs with the Python of the image, before anything is installed.

- `setup` removes files that are gone here, installs `uv`, packages or a coding agent, and builds a program.
- `run` starts the agent in a process group, and ends the whole group on SIGTERM. A signal of `envd` reaches one process only.
- `relay` opens a port whose connections come back over its standard output. That is how a [model connection](model-connections.md) works there: the sandbox cannot reach this
  computer, and nothing has to listen on a network.

## When something dies

- agent-dock is killed: the program there goes on, as nobody closed its input. The next start of agent-dock ends it before it starts its own (`running/`). Until then
  the sandbox stops when it is idle.
- The connection breaks: the agent's process counts as stopped, and the next message starts a new one.

## The network

`set_network` tells the service `open`, `sites` or `off`. `prepare` opens it only when something is new to install (`service.installed`), and closes it in a `finally`, before
anything of the agent starts. An error there is an error of the start. `<agent>.network` in the state folder says that we closed it once, so that a removed setting is undone,
and that a sandbox we never closed is left as the person set it. An agent that works on an older version while the new one is installed has the internet for that time too.

## Decisions

- **One sandbox for each agent**, not for each conversation: packages are installed once, and it is what a person expects of "its" computer.
- **No sandbox of our own.** Isolation is the work of Agentry Sandbox.
- **A key here, not read from its `keys.json`**, so it works the same for a service on another computer.
- **Deleting an agent leaves the sandbox**, as deleting here only moves to the trash.
