# Run with a fence

An agent on this computer normally runs as you: it can read your files and use any site. With a fence it still runs on this
computer, but only sees what it needs.

```yaml
runs_in: fence
network: [api.deepseek.com, "*.github.com"]
```

Or in **Settings** on the page: **Runs in**, **This computer, fenced**.

## What it needs

Linux with [bubblewrap](https://github.com/containers/bubblewrap): `sudo apt install bubblewrap` or `sudo dnf install bubblewrap`.
Some systems refuse it even then: Ubuntu 24.04 and later can, by an AppArmor setting, and so can a container. agent-dock tries it
once and says why it cannot. On Windows and macOS there is no fence; use a [sandbox](sandbox.md).

A fenced agent **does not start** where no fence can be made. It never runs without it instead.

## Files

| The agent can | What |
|---|---|
| Write | Its own folder (a [harness](harness.md) only `work` and `memory` in it), the folder a coding agent works in, a home folder and a `/tmp` of its own |
| Only read | The system (`/usr`, `/etc`, `/opt`), Python and the programs it starts. In its folder also `agent.yaml`, `tests.yaml`, `.git/config`, `.git/hooks`, `.claude`, `.vscode`, `.idea`, `.mcp.json`, `.envrc` and `.venv`, when they are there |
| Not see | Everything else: your home folder, other agents, the folders of agent-dock, the Docker socket and other sockets. `.env` files are empty to it |

Its own home, its saved conversations and its packages are in `state/<agent>.fence/`. They are apart from those without a fence,
so switching the fence on or off starts with no conversations.

## Sites

`network` is what it can reach:

| `network` | Meaning |
|---|---|
| Left out | Nothing is listed. You are asked about each site |
| A list | These, and you are asked about others |
| `none` | Nothing, and nobody is asked |

A name is `api.deepseek.com`, `*.github.com` (all names below it) or `example.com:8443` (only that port). A service on this
computer needs its port: `localhost:5432`. HTTP and HTTPS go through; other protocols, such as SSH, only for listed ports of
this computer. A [connection](keys.md#keep-a-key-away-from-the-agent) always works, as it goes through agent-dock.

## Being asked

In the chat of the page, and with `dock run` in a terminal, a site that is not listed is a question with **Allow** and
**Do not allow**. An allow lasts while the agent's process runs, and counts for all messages to it. To keep it, add the site in **Settings**. An agent that this
agent asks is asked about in the same chat.

Everywhere else it is blocked: apps, other programs, Agentry workflow steps, `dock send`, tests and tries, and installing or
building. It is also blocked when two messages are being worked on in one process, as it is not known whose request it is, and
when nobody answers in time. The run then says, for example: `The fence blocked example.com:443, which is not on its list of sites`.

A program that does not use `HTTPS_PROXY` has no network at all, and nothing is said about it. Python's `aiohttp` is made to use it, and `httpx` also when code gives it a transport of its own.

## Packages, builds and tools

Installing packages and building happen inside the fence, which there also reaches the usual package registries (PyPI, npm, Go,
crates.io, Maven, NuGet) and the one set with `UV_INDEX_URL` or `npm_config_registry`. A proxy of your own (`HTTPS_PROXY` of
agent-dock) is not used by a fenced agent. Python has to be installed already: `uv python install 3.13`.

[MCP servers](mcp-servers.md) given as a command get the same fence and list, and are never asked about. MCP servers with an
address, other agents and a connection are reached by agent-dock, outside the fence.

## Coding agents

The program gets a home of its own. Of yours it gets only the file of its sign-in, so your settings, hooks, MCP servers,
skills and history are not there. With an API key in `env` it gets no file. Set its model service on the list, such as
`api.anthropic.com` or `api.openai.com`, or you are asked.

This has been tried with a stand-in, not with the real programs. When a program renews its sign-in it may fail to save it, and
you may then have to sign in again. Codex can still make its own sandbox inside the fence.

## What it does not protect

- What the agent writes stays. Before you run its files yourself, or take the fence off, read them. A `.envrc`, `.mcp.json`,
  `.claude`, `.vscode` or `.git` that was not there can be made by the agent, and your own tools may run what is in it.
- A listed site can be given anything the agent can read.
- A `.env` file made while the agent runs is not hidden from that process, and a change you make to `agent.yaml` in your own
  editor is not protected until the agent is loaded again. Changes on the page are.
- A refused file looks like a missing one, so the run does not say why.
- Kernel flaws, and no limits on memory or processor. See the [design](design/fence.md).
