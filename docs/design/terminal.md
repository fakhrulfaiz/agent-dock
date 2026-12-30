# A harness as a program

Status: done on 2026-12-30. The guide is [harness.md](../harness.md#as-a-program-of-its-own).

Agent dock is where a harness is made. What comes out is a command with its name, which works in the folder where it is started and does not need agent-dock.

## Choices

- **One file, a wheel** (`product.py`): the harness, the code of `dock` without its page, and what both need. `uv tool install` gives it an environment and a command, on Linux, macOS and
  Windows. Nothing is signed and nothing is compiled, so there is no program file of ours that an antivirus could dislike.
- **Its own process, not the service**: `terminal.py` runs the same `Worker` as the service, with the same contract. `screen.py` draws it with [Textual](https://textual.textualize.io) (MIT).
- **`<name> acp` is for hosts** (`speaks.py`): the same `Session` as the screen, over the [Agent Client Protocol](https://agentclientprotocol.com) in place of a drawing. It is written against
  the schema of version 1, without the library, as the worker has its own lines too. Tried with the official Python client 1.2.0.
- **The folder comes with the start** as `DOCK_FOLDER`, which `harness.py` takes before `folder`.
- **A home of its own** on that computer. `settle` puts the files of a new version there and keeps memory, keys, chats, and a `harness.yaml` that the person changed.
- **The address to install from holds a secret** and works for 30 minutes, as `uv` has no token. It is kept in memory only.
- Files named like secrets are refused in the two functions of `FilesystemBackend` through which every path goes, so lists and searches leave them out too.
- `HARNESS_HOME` is for tests.

## Later

See [the backlog](../backlog.md): limits in money, these chats under **Runs**, taking back what it changed, webhooks and a gateway.
