# agent.yaml

Every agent folder has an `agent.yaml`. Only `entry` is required, and not for a [coding agent](coding-agents.md), a [program](any-language.md) or an [agent somewhere else](agents-elsewhere.md).

```yaml
name: Invoice checker
description: Reads an invoice and says whether to approve it
framework: langgraph
entry: graph:builder
input: request
output: answer
model: deepseek-flash
models: [deepseek-flash, deepseek-v4-pro]
env: [DEEPSEEK_API_KEY]
```

| Field | Default | Meaning |
|---|---|---|
| `name` | the folder name | The name people see |
| `description` | empty | One line about what the agent does. Other programs use it to decide when to call the agent |
| `framework` | `langgraph` | `langgraph`, `deepagents`, `crewai`, `adk`, `pydantic-ai`, `openai-agents`, `python`, `program`, `acp` or `a2a` |
| `entry` | none | Where the code is, as `file:variable`. `graph:builder` is `builder` in `graph.py`. For a file in a subfolder, write `folder.file:variable` |
| `input` | found by itself | The field, or for a crew the placeholder, that receives the message. Not for a Python function |
| `output` | found by itself | The field shown as the reply. LangGraph only |
| `takes`, `returns` | text | The fields of the message and of the reply, for apps that send and want JSON. [See below](#json-in-and-out). Not for a coding agent |
| `accepts` | [by kind](files.md#what-an-agent-takes) | The types of files it takes, such as `[image/*, application/pdf]`. See [Files and pictures](files.md) |
| `record` | `true` | `false` does not keep [what goes in and out of steps, models and tools](#what-goes-in-and-out-of-steps). Not for a coding agent |
| `shows` | none | Fields of the state and tools, and the thoughts of the model, that [a web page may see](web-page.md#let-the-page-see-more) |
| `page_state` | none | Fields of the state that [a web page may change](web-page.md#let-the-page-change-something) |
| `page_tools` | none | Tools that [a web page carries out](web-page.md#tools-that-your-page-carries-out) for the agent |
| `model` | none | The model used when the caller does not choose one |
| `models` | none | The models a caller may choose. A [coding agent](coding-agents.md#models) without it offers all its program has |
| `needs` | none | [What runs beside it](needs.md), such as a database |
| `setup` | none | A command that makes its tables, see [needs](needs.md#tables) |
| `data` | none | [What it answers from](data.md), and the command that loads it |
| `serve` | none | Its [web app](#a-web-app) |
| `env` | none | Environment variables the agent may see. `NAME=OTHER` gives it the [key](keys.md#different-keys-for-different-agents) `OTHER` as `NAME` |
| `values` | none | Plain values for variables, such as `LLM_MODEL: deepseek-chat`. A value typed on the page counts first. Keys and passwords are refused here |
| `optional` | none | Names of variables that the agent works without |
| `connection` | none | `deepseek`, `openai` or `gemini`: agent-dock [keeps the key and asks the model](keys.md#keep-a-key-away-from-the-agent) for the agent. `deepseek=OTHER` uses the key `OTHER`. Not for a coding agent |
| `swap` | none | Another model than the one in the code: `deepseek/deepseek-chat` for all, or one for each, such as `{gpt-5.6-luna: deepseek/deepseek-chat}`. See [Use another model](keys.md#use-another-model). Not together with `connection`, and not for a coding agent |
| `judge` | the agent's `connection` and `model` | Which model [judges replies](tests.md#let-a-model-judge) in tests that ask for it: `{connection: deepseek, model: deepseek-flash}`. Not for a coding agent |
| `check` | none | What an answer must be [before you get it](check-answers.md), such as `{judge: It names a source, rounds: 3}`. One that is not right goes back to the agent |
| `limits` | none | [Limits](limits.md): `{minutes: 10, tokens: 200000, money: 5}` for one message, one day, and one month in US dollars. `at_once` and `waiting` for a busy agent |
| `runs_in` | this computer | `fence`: this computer, behind a [fence](fence.md) (Linux). `sandbox` or `desktop`: a [sandbox](sandbox.md). In all three it cannot reach your files |
| `network` | the internet, or with `fence` nothing listed | Only with `runs_in`: `none`, or a list of the addresses it can reach, in a [sandbox](sandbox.md#what-it-can-reach) or with a [fence](fence.md#sites) |
| `mcp` | none | [MCP servers](mcp-servers.md) whose tools the agent may use |
| `agents` | none | [Other agents](other-agents.md) it may ask |
| `command` | none | Only for a [program in any language](any-language.md#agentyaml), and required there: what starts it |
| `build` | none | The same: what builds it, when its code changes |
| `url`, `token` | none | Only for an [agent that runs somewhere else](agents-elsewhere.md): its address, and the name of the key with its token |
| `program` | none | Coding agent only, and required there: `opencode`, `codex`, `claude`, `antigravity` or `pi` |
| `folder` | `work` in the agent's folder | Coding agent and [harness](harness.md) only. [Where it works](coding-agents.md#the-folder) |
| `account` | your usual one | Coding agent only. [Which of your accounts](coding-agents.md#several-accounts) of Claude or Codex it uses, such as `work` |
| `asks` | before each change and command | Coding agent only. [`commands`](coding-agents.md#fewer-questions): it changes files in its folder without asking. Pi needs [`never`](coding-agents.md#pi-does-not-ask) |

## Models

agent-dock does not choose models itself. It hands the chosen name to your code, so the names can
be anything your code understands. See how to read it in
[LangGraph](langgraph-agents.md#choosing-a-model), [CrewAI](crewai-agents.md#the-entry) and
[Python functions](python-agents.md#what-else-is-in-context).

A caller who asks for a name that is not listed gets an error with the choices.

## JSON in and out

Without this, a message and a reply are text. For an app it is often easier to send an object and to get one:

```yaml
takes:
  amount: number
  currency: [USD, EUR]
  note: optional text
returns:
  allowed: yes or no
  reason: text
```

A field is `text`, `number`, `whole number`, `yes or no`, `list`, `object` or a list of choices. Put `optional` in front of one that may be left out. For more, write a
[JSON Schema](https://json-schema.org) with `type: object` and `properties` in its place.

| Kind | Where the fields go | How the reply is made |
|---|---|---|
| LangGraph | Into the fields of the state with the same names | From the fields with the names in `returns`. If the state has none, from the reply as JSON |
| CrewAI | Into the `{placeholders}` with the same names | The last task writes JSON |
| Python function | `context.data` | Return a `dict` |
| JavaScript, Go | `run.data`, `run.Data` | An object in JavaScript; JSON as text in Go |
| Google ADK, Pydantic AI, OpenAI Agents SDK | The agent reads the message as JSON | The agent writes JSON |

For CrewAI, Google ADK, Pydantic AI and the OpenAI Agents SDK, agent-dock tells the model the fields of `returns` with each request, unless the code has a type of its own, such as `output_type`. In a LangGraph graph
without such fields in its state, say it in the prompt yourself.

With `input` in `agent.yaml`, LangGraph and CrewAI put the whole JSON there as text instead.

On the page, choose the fields in **Settings** under **What goes in and out**. The chat and the tests then have a field for each of them. In a terminal, write the message
as JSON: `uv run dock run my-agent '{"amount": 30, "currency": "USD"}'`. A message or a reply that does not fit
is refused with a sentence that names the field. How apps use it is in [Use an agent from your app](use-from-your-app.md#json-in-and-out).

## What goes in and out of steps

Open a run under **Runs** to see its steps, and in them each call of a model or a tool, with the time each took. Press one to read what went in and what came out: the messages a model
got and its answer, its tokens and what they cost. While the agent still works, the steps come in one by one. A press on a box of the graph shows the same for that step.

| Kind | Steps | Models and tools in them |
|---|---|---|
| LangGraph | The state a node was given, and what it returned | Models and tools of LangChain |
| CrewAI | The task with the results it builds on, and its output | Models and tools |
| Google ADK, Pydantic AI, OpenAI Agents SDK | What an agent was told and what it said, and the arguments and answers of tools | Models |
| Python function | `context.step("Search", query)` and `context.gave(result)` | Models that it asks with the packages of OpenAI and Anthropic |
| JavaScript, Go | `run.step("Search", query)` and `run.gave(result)`, `run.Step("Search", query)` and `run.Gave(result)` | |
| Coding agents | Commands with their output, and changes of files | What they send to their model is not known: they do not tell |

**The state:** for LangGraph and Google ADK, a step also shows the whole state after it. What the step changed stands first, with **Changed**, or **+2** when two came at the end of a list.
The run itself shows the state at its end. Steps that ended at the same time share one state. Only changes are stored, so a long list is not kept again for each step.

- This can be private: whatever people write to the agent is in it. `record: false`, or **Settings**, **Runs**, turns it off for an agent. For a coding agent it cannot be turned off.
- It stays in the `state` folder for 14 days, and only with the latest 200 runs. [`DOCK_RECORD_DAYS`](settings.md) changes the days. It keeps up to 20,000 characters for each side of a step or
  call and each field of the state. Of a long conversation the first message and the latest ones are kept. The state of one run takes at most 2 million characters.
- Apps do not get it. The values of the keys in `env` are left out for all kinds but programs in other languages.
- When you press **Repair**, that of the steps is part of the text you see before it is sent to the coding agent.
- **Delete what was kept** in **Settings** says how much it is, and removes it from all runs. Turning it off only stops keeping more.

## Environment variables

An agent sees only a few basic variables, such as `PATH` and `HOME`, and the ones listed in `env`.
List the names here and set the values [on the page](keys.md), or where you start agent-dock:

```sh
export DEEPSEEK_API_KEY=your-key
uv run dock serve
```

```powershell
$env:DEEPSEEK_API_KEY = "your-key"
uv run dock serve
```

Plain values can be in the file itself, and a coding agent can fill them in for you:

```yaml
env: [DEEPSEEK_API_KEY, OPENAI_API_KEY]
values: {LLM_PROVIDER: deepseek, LLM_MODEL: deepseek-chat}
optional: [OPENAI_API_KEY]
```

Every other variable you list must have a value, unless it is a plain one for which Python code has its own (`os.getenv("LLM_MODEL", "deepseek-chat")`). Until then, the page shows **Needs a key** and the agent
does not run. Names that start with `DOCK_` are not allowed. `.env` files are not read.

To draw the graph before the values are there, agent-dock loads the code with made-up ones (`not-set`, `1` for a port or a number). When the code
cannot load with them, the page says **Needs values** with their names. Code is easier to work with when importing it needs no server and no real
value.

## A web app

For code that also has pages or an API:

```yaml
serve:
  command: python manage.py runserver 127.0.0.1:{port} --noreload
  port_variable: PORT        # optional: the variable that gets the port too
```

A person starts it under **Settings**, **Web app**. It stays on until you stop it, also when agent-dock starts again. agent-dock chooses a free port and puts it in place of `{port}`. The server
must listen on `127.0.0.1` only; on Linux and Windows one that listens for other computers is stopped. It gets the variables in `env` and nothing
else of yours, runs with the packages of the agent, and in the [fence](fence.md) when the agent does. It is not started for an agent in a sandbox.
A database that it needs goes under [`needs`](needs.md).

Pages in a folder of their own, such as a Next.js `frontend` beside the Python code, are a second program:

```yaml
serve:
  command: uvicorn server:app --host 127.0.0.1 --port {port}
  pages:
    folder: frontend
    build: [npm ci, npm run build]              # again when the files or the values changed
    command: npx --no-install next start -H 127.0.0.1 -p {port}
    api: [/api]                                 # these addresses go to the first program
    env: [NEXT_PUBLIC_SUPABASE_URL]             # the pages need them, the agent does not
    values: {NEXT_PUBLIC_API_URL: /-api/api}    # addresses on the site itself
```

Both are one site. What is asked for under `/-api` always goes to the first program, without `/-api`. The pages get the variables in their `env` and `values`, not the keys of the agent. This needs
Node.js, and does not work in a fence. agent-dock writes this part when the pages come along from a Git address.

Pages that are only files need no command. This shows `ui/index.html`:

```yaml
serve:
  folder: ui
```

Who can open it, its address and its links: [Web apps of agents](web-apps.md).

## Packages

Packages go in a `pyproject.toml` beside `agent.yaml`:

```toml
[project]
name = "invoice-checker"
version = "0.1.0"
requires-python = ">=3.12,<3.15"
dependencies = [
  "langgraph==1.3.5",
  "langgraph-checkpoint-sqlite==3.2.0",
]

[tool.uv]
package = false
```

A LangGraph agent needs `langgraph` and `langgraph-checkpoint-sqlite`. A crew needs `crewai`. A Google ADK agent needs `google-adk`, a Pydantic AI agent `pydantic-ai-slim`, one of the OpenAI Agents SDK `openai-agents`.
A Python function needs only what it imports.
agent-dock installs them into the agent's own folder on first use. Without a `pyproject.toml`, the
agent uses the packages of agent-dock itself.

Each agent has its own Python too. uv takes one that is on the computer and that `requires-python` lets in, or gets one. agent-dock is tested with 3.12 and 3.14. To choose one, write it in a file
`.python-version` beside `agent.yaml`, such as `3.14`.
