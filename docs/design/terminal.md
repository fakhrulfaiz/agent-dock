# A harness as a program

Status: done on 2026-12-30. The guide is [harness.md](../harness.md#as-a-cli).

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
- **Undo stands around the file functions of Deep Agents** (`worker/_dock_undo.py`), not in `harness.py`, so it holds for harnesses that were made before. A copy is made before each change, and the
  hash afterwards says whether somebody else changed the file since. `git` was no choice: many folders have none, and it would mix with the person's own work.
- **Money is counted in the program** (`spending.py`): the worker tells the tokens after each answer of a model (`tally`, only with `DOCK_TALLY`), so a run can be ended in the middle.
- **Updates come from the agent-dock that made it** (`clis.py`): the file is made anew when asked, and a mark over its content says whether anything changed. The key is kept there as a hash. A place
  such as PyPI would make private harnesses public.
- **`@file` mentions and pictures** (`terminal.py`, `screen.py`): typing `@` lists non-secret files in the project folder; before sending, existing mentions resolve to `attachments.for_process` entries on the message (text files and PNG/JPEG/GIF/WEBP images).
- **Per-folder exact command allow-list** (`AllowedCommands` in `terminal.py`): stored in `state/allowed.json` keyed by resolved folder path and exact command string, so any changed flag or argument asks again.
- **Background commands** (`jobs.py`, `starters/harness.py`): long-running commands run in their own process group / Windows job object with a 500-line output buffer and are terminated on `Session.close()` and `atexit`.
- **Custom look & opt-in Runs reporting** (`product.py`, `clis.py`, `studio.py`, `ledger.py`): `look` (`title`, `color`, `greeting`) and `runs` live in `about.json` (preserved on `update`). Reporting is off by default, uses the CLI's `cli_` key against `POST /programs/runs` (best-effort, non-blocking), and records runs with `source = "cli:<command>"`.
- `HARNESS_HOME` is for tests.

## Later

See [the backlog](../backlog.md): hooks, going back to any earlier message, webhooks and a gateway.
