# Harness

A harness is the loop of a model and its tools with what long work needs around it: files, commands, skills, memory, subagents and approvals. It runs on
[Deep Agents](https://docs.langchain.com/oss/python/deepagents.md). Make one with **+**, **Deep Agents**: a prompt, a model, tools, and the folder it works in.

```yaml
name: Helper
framework: deepagents
entry: harness:agent
model: deepseek-flash
env: [DEEPSEEK_API_KEY]
folder: /home/me/papers   # leave it out for the folder work beside its files
```

## Its parts are files

| File | |
|---|---|
| `instructions.md` | The system prompt |
| `memory/MEMORY.md` | What it remembers in every conversation. It can write there |
| `skills/<name>/SKILL.md` | How to do one kind of work. The model sees the name and `description`, and reads the rest when it needs it |
| `subagents/<name>.md` | A helper with a clean conversation of its own. Between the lines of `---`: `description`, and when wanted `tools` (a list of names of `tools.py`) and `model` |
| `tools.py` | Tools in Python, each a function with `@tool` |
| `harness.yaml` | What is on, and what asks first |
| `harness.py` | Puts the parts together. Yours to change |

The tab **Harness** begins with a picture: the model, what it knows on the left and what it can do on the right. The parts light up while it works, and a press on one leads to it
in the list. There is no **Graph**, as the model finds its way itself. Below, the tab shows each part with a switch, its text, and about how many tokens it adds to every message. A new one with nothing in it sends about 4,000.
Switches wait for **Save**, so that a few of them are one [version](admin-page.md#versions), which you can go back to. The agent works with what is saved.
MCP servers from **Settings** work too; their tools and estimated token counts appear under **Tools** on the **Harness** tab. A collapsible **Work files** section lets you browse and preview files inside the harness's work folder, and opening a past run under **Runs** highlights which parts lit up on the harness picture.

An agent of yours that calls `create_deep_agent` itself runs as a [LangGraph agent](langgraph-agents.md), without this page.

## What it may do

```yaml
may:
  read: allow
  change: ask
  commands: "off"
tools:
  calculator: ask
without: [memory, skills/invoice, subagents/general-purpose]
```

Each takes `allow`, `ask` or `off`. What is off is not sent to the model either.

- Its file tools reach the folder it works in, its memory, and its skills to read. They cannot change its skills, instructions or settings.
- **Commands can reach all that you can.** So without a [fence](fence.md) or a [sandbox](sandbox.md) they ask each time, also when `harness.yaml` says `allow`. Windows has no fence yet.
- Commands get none of the keys in `env`, and no variable that is named like a key, token, secret or password.
- Behind a fence, commands can write in the folder it works in and in `memory` only, so an agent cannot give itself more.
- A subagent asks for the same things as the agent.

## Is it any good?

Write [tests](tests.md) for it. **Compare** under **Tests** runs them on two versions or two models, each test several times, with passed, cost and time. **Improve** has a coding agent
[change one thing at a time](tests.md#improve-a-harness), and keeps what the tests say is better.

In a test a harness may change files without a yes when it works in its own folder, as the test has a copy that is thrown away. In a folder of yours the question stays, and the test ends with it. Commands that ask end a test too.

## As a CLI

**Get as CLI** on the **Harness** tab makes your harness a CLI of its own. Choose its name, such as `reviewer`, and run the line it shows on the computer where you want it:

```bash
uv tool install --python 3.14 "https://…/agent_dock_harness_reviewer-….whl"
cd my-project
reviewer
```

It needs [uv](https://docs.astral.sh/uv/getting-started/installation/), which brings Python too, and nothing else: agent-dock does not have to run, or be there. The first start installs its packages and asks for its key.
If the command is not found, run `uv tool update-shell` and open a new terminal.

| | |
|---|---|
| `reviewer` | The full screen, in this folder |
| `reviewer "Look at the last commit"` | The same, with a first message |
| `reviewer -c` | Goes on with the last chat of this folder |
| `reviewer -p "How many tests?"` | One answer, for scripts. What asks first is refused when nobody is there |
| `reviewer acp` | For a program that starts it: [an editor or another host](#in-an-editor-or-another-host) |
| `reviewer skills list\|add\|remove` | Manage runtime skills (`~/.config/<name>/skills/` and `.agents/skills/`) without rebuilding the CLI |
| `reviewer update` | Installs the newest version from your Agent dock |
| `reviewer uninstall` | Removes it, and asks whether to delete its data too |
| `/undo` | Puts back the files that the last message changed (including shell commands) |
| `/rewind [n]` | Lists earlier messages and restores files back to before message `n` |
| `/compact [focus]` | Summarizes the chat into a fresh conversation (status bar shows `context <N>%`) |
| `/plan [on\|off]` | Toggles read-only plan mode (blocks file edits and commands without prompting) |
| `/skills` | Lists active skills with their source (`bundled`, `user`, `project`) |
| `/limit 2` | Stops a chat at 2 US dollars. `/limit off` ends it |
| `@file` | Suggests files in this folder and attaches text files or pictures (`.png`, `.jpg`, `.gif`, `.webp`) |
| `/allow` | Lists commands always allowed in this folder; `/allow clear` resets them |
| `/jobs` | Background commands: `/jobs`, `/jobs start <cmd>`, `/jobs read <id>`, `/jobs stop <id>` |
| `/runs` | Turns sending chats and cost to **Runs** in Agent dock `on` or `off` |
| `/` | Commands and skills: `/new`, `/resume`, `/model`, `/parts` for the switches, `/key`, `/price`, `/help` |
| **Esc** | Stops the work. **Ctrl+C** on an empty line leaves |

- **It works on your files.** It shows each change as a difference and asks, unless `change` is `allow`. You can answer with a choice, or write what to do instead.
- It asks once whether you trust a folder, and reads `AGENTS.md` there as instructions. It does not start in your home folder.
- Its file tools do not open files that are named like secrets, such as `.env`. `@file` skips them too. A command could, so commands ask each time unless you choose **Yes, always allow this command here** (remembered per folder for that exact command; any change asks again).
- Background commands started with `/jobs` or the harness's background tools end automatically when you exit the CLI.
- In **Get as CLI**, you can give the CLI a name, accent colour, and opening words, and optionally turn on **Send chats and cost to Runs** (off by default; toggle anytime with `/runs on` or `/runs off`).
- Its settings, memory, chats and keys are in `~/.local/share/agent-dock-harness/<name>` (Windows: `%LOCALAPPDATA%\agent-dock-harness`). An update keeps them, also the switches you changed there.
- What it remembers here goes along only when you tick it. Keys never do.
- `reviewer uninstall` leaves your projects as they are. On Windows it shows the line that removes the command, as a program that runs cannot be removed there. One from before this has no `uninstall`: `uv tool uninstall agent-dock-harness-reviewer` removes it, and its data stays.
- A name that another program has is up to your `PATH`: the first one found starts.
- A harness that asks other agents or runs in a sandbox cannot become a program.

### Custom `/` commands

A harness can add its own `/` commands that run directly without calling the model:

- **Shell commands in `harness.yaml`:**
  ```yaml
  commands:
    lint:
      run: "ruff check {args}"
      about: Check code style
  ```
- **Python commands in `commands.py`** (or `cli/commands.py` if you keep a `cli/` folder for a GitHub repo): each public function `def my_cmd(args: str, folder: Path) -> str:` becomes `/my-cmd`, with its first docstring line shown in the `/` menu. You can scaffold a full standalone `cli/` package (`cli/__init__.py`, `cli/main.py`, `cli/commands.py`, `cli/skills.py` + `[project.scripts]` in `pyproject.toml`) directly from the **Harness** tab.
- Built-in commands (`/undo`, `/rewind`, `/compact`, `/plan`, `/skills`, `/limit`, `/jobs`, `/allow`, `/runs`, `/parts`, etc.) always take precedence. Messages typed while the CLI is starting up (`Getting ready`) or while the agent is busy are queued automatically and sent as soon as it is ready. Shell commands run in the trusted project folder with secret environment variables stripped, and can invoke bundled skill scripts via `$DOCK_SKILLS_DIR/<name>/scripts/...`.

### Hooks

Add `hooks:` in `harness.yaml` to run shell commands automatically in the project folder (secret env vars stripped, 30s timeout):

```yaml
hooks:
  after_edit: "ruff check --fix {path}"
  after_turn: "pytest -q"
```

Supported events: `after_edit` (receives `{path}` and `DOCK_HOOK_PATH`), `after_turn`, and `before_tool`.

### Undo

`/undo` shows the files and asks. Again takes back the message before that one. The harness hears of it with your next message.

- It covers what its file tools wrote, changed and deleted, as well as workspace files changed by shell commands (up to 20 MB total / 2 MB per file).
- A file that was changed again since stays as it is, and is named. So does one over 20 MB.
- The copies are kept for 30 days, with its chats.

### What it may cost

The line at the bottom shows what the chat has cost, when the model has a [price](limits.md). Usual models ship with their prices (with their date), and any prices you set in Agent dock go along; `/price 0.3 1.2 0.006` sets or overrides one there, in US dollars for a million tokens
of input, output and cached input.

- `/limit` holds for each chat, also with `-p` and `acp`, and is remembered. It is checked after each answer of the model, so the last one can go a little over it.
- With a limit and no price it does not start, and says so.
- `limits` of agent.yaml for a day and a month hold as well, counted on that computer.

### Updates

With **Updates from this Agent dock** ticked, `reviewer update` asks the address of the page where you made it. Its settings, memory, keys and chats stay. It never updates by itself.

- That computer has to reach the address. The desktop app only answers on its own computer, so there it is for a CLI on the same one.
- When Agent dock is off, the command says so and `reviewer` works as before.
- On Windows a program that runs cannot be replaced: `update` fetches the new version and shows the line that installs it.
- The CLI holds a key that opens its own updates and nothing else. **End updates** in the same dialog ends it for all that have this name.

### In an editor or another host

`reviewer acp` speaks the [Agent Client Protocol](https://agentclientprotocol.com), as Claude Code and Codex do with their adapters. The host draws the chat and starts the program itself. In
[Zed](https://zed.dev/docs/ai/external-agents), for example, add this to the settings:

```json
{
  "agent_servers": {
    "Reviewer": { "type": "custom", "command": "reviewer", "args": ["acp"] }
  }
}
```

- Start `reviewer` once in a terminal first: there it asks for its key.
- The host shows its answer, thoughts, tools and plan, asks you before a change with the difference, stops it, opens earlier chats, and offers its skills as commands and its `models`.
- The folder is the one the host opens, and the choice of it is yours there: the program does not ask whether you trust it, and reads `AGENTS.md` in it.
- MCP servers that a host wants to give it are not used. Its own are in `agent.yaml`. Pictures and sound are not taken.

A `harness.py` from before 2026-12-31 needs one change first: `WORK` has to begin with `os.environ.get("DOCK_FOLDER") or`.

What it writes in `work` and `memory` is no part of its [versions](admin-page.md#versions).
