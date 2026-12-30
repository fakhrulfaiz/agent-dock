# `dock chat`: a harness in the terminal

Status: planned on 2026-12-30, nothing is built. The full-screen view comes later, see the end.

    cd my-project
    dock chat my-harness

The harness works in the folder you are in, streams its answer, and asks in the terminal before it changes something.

## What is there already

| | |
|---|---|
| `dock run` | One message, with steps, questions, files, MCP tools and sites of the fence. Its loop becomes the one `dock chat` uses too |
| `dock send` | One message to the service that runs. It stays as it is |
| `Worker` | Runs an agent, streams, stops a run, asks and goes on. Nothing new is needed |
| `harness.yaml` | Allow, ask or off for reading, changing and commands |

## Choices

1. **A process of its own, not the service.** The service has one process for all conversations of a harness, and its folder is set when that starts. A terminal needs its own folder.
   So `dock chat` works when the service is off, and ends with the terminal. The price: these chats are not under **Runs** on the page at first.
2. **The folder comes with the start, not from agent.yaml.** `dock chat` sets `DOCK_FOLDER`, and `harness.py` takes it before `folder`. agent.yaml does not change, so there is no new version.
   A harness made before this needs that one line in its `harness.py`; `dock chat` says so and does not work in the wrong folder.
3. **Every agent can chat, the harness gets the extras.** Another agent works as with `dock run`, message after message, in its own folder. No picture of a graph.
4. **`prompt_toolkit` for typing and `rich` for showing.** Both work on Windows and are free to use (BSD and MIT). They are installed with `agent-dock[terminal]`, so the service stays small.

## What you see

- The answer as it is written, then as Markdown.
- A line for each tool: `read src/app.py`, `run pytest -q`. A subagent's lines are indented under its name.
- Before a change: the difference, old and new. Before a command: the command and its folder. Then **yes**, **no**, or words that tell it what to do instead.
- At the end of a message: tokens and cost, when the price is known.

| Type | |
|---|---|
| `/new` `/resume` | A new chat, or an earlier one of this folder |
| `/model` | Another model for the next messages |
| `/parts` | What is on, and what asks first |
| `/skills` | Its skills. `/<name>` asks it to use one |
| `/file` | Send a file with the message |
| `/help` `/exit` | |

Ctrl+C stops the run, not the program. A second one at an empty line leaves.

`dock chat my-harness --continue` goes on with the last chat of this folder. For scripts, `dock run` gets `--here` (work in this folder) and `--json` (one event per line). Without a
terminal nobody can say yes, so what asks is refused there.

## Safety

- **The first time in a folder it asks whether you trust it.** After a yes, `AGENTS.md` of that folder is read as instructions. Without one, it does not start there.
- It does not start in your home folder, at the root of a drive, or in a folder that holds agents, state or settings of agent-dock.
- File tools stay in the folder, also through links. They cannot read files that are named like secrets, such as `.env`. **A command could**, which is why commands are off in a new harness, and
  ask each time without a fence.
- What it reads goes to the provider of its model.
- `allow` for changes in harness.yaml holds here too. When it is set, the first line says `Changes files without asking`.
- Behind a fence only this folder and its memory can be written (Linux). Windows has no fence.
- A harness that runs in a sandbox cannot work in a folder of this computer, and says so.
- It does not undo changes. When the folder is a git repository with changes that are not committed, it says so at the start.

## Steps

1. **The loop of `dock run` as a part of its own** (`src/dock/terminal.py`), used by both. The tests of `dock run` stay as they are.
2. **The folder**: `DOCK_FOLDER` in the starter, the fence and the files an agent may give; the refused folders; files named like secrets; trust.
3. **`dock chat`**: typing, streaming, tool lines, questions with the difference, Ctrl+C, conversations kept by folder in the state folder.
4. **The commands** above, then `--here` and `--json`.
5. **Documentation**, and a try with a real model in a small git repository, on Linux and on Windows.

Tests, few and with the stand-in for the model: it writes in the folder it was started in and nowhere else; no is no; a link out of the folder and `.env` are refused; it does not
start in the home folder; Ctrl+C stops a command and the chat goes on; `--continue` finds the chat of this folder only.

## Later

- **A full screen** on [Textual](https://textual.textualize.io) (MIT): the chat in the middle, plan, subagents and changed files beside it, and the switches of the harness with **Save**.
- These chats under **Runs** on the page, and the limits in money that the service counts.
- "Yes to this for the whole chat".
- Taking back what it changed.
