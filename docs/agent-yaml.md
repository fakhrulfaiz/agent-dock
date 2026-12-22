# agent.yaml

Every agent folder has an `agent.yaml`. Only `entry` is required, and not for a [coding agent](coding-agents.md) or a [program](any-language.md).

```yaml
name: Invoice checker
description: Reads an invoice and says whether to approve it
framework: langgraph
entry: graph:builder
input: request
output: answer
model: deepseek-chat
models: [deepseek-chat, deepseek-reasoner]
env: [DEEPSEEK_API_KEY]
```

| Field | Default | Meaning |
|---|---|---|
| `name` | the folder name | The name people see |
| `description` | empty | One line about what the agent does. Other programs use it to decide when to call the agent |
| `framework` | `langgraph` | `langgraph`, `crewai`, `adk`, `pydantic-ai`, `python`, `program` or `acp` |
| `entry` | none | Where the code is, as `file:variable`. `graph:builder` is `builder` in `graph.py`. For a file in a subfolder, write `folder.file:variable` |
| `input` | found by itself | The field, or for a crew the placeholder, that receives the message. Not for a Python function |
| `output` | found by itself | The field shown as the reply. LangGraph only |
| `model` | none | The model used when the caller does not choose one |
| `models` | none | The models a caller may choose. A [coding agent](coding-agents.md#models) without it offers all its program has |
| `env` | none | Environment variables the agent may see. `NAME=OTHER` gives it the [key](keys.md#different-keys-for-different-agents) `OTHER` as `NAME` |
| `connection` | none | `deepseek`, `openai` or `gemini`: agent-dock [keeps the key and asks the model](keys.md#keep-a-key-away-from-the-agent) for the agent. `deepseek=OTHER` uses the key `OTHER`. Not for a coding agent |
| `limits` | none | [Limits](limits.md): `{minutes: 10, tokens: 200000}` for one message and one day |
| `runs_in` | this computer | `sandbox` or `desktop`: the agent runs in a [sandbox](sandbox.md) and cannot reach your files |
| `mcp` | none | [MCP servers](mcp-servers.md) whose tools the agent may use |
| `command` | none | Only for a [program in any language](any-language.md#agentyaml), and required there: what starts it |
| `build` | none | The same: what builds it, when its code changes |
| `program` | none | Coding agent only, and required there: `opencode`, `codex`, `claude`, `gemini` or `pi` |
| `folder` | `work` in the agent's folder | Coding agent only. [Where it works](coding-agents.md#the-folder) |
| `account` | your usual one | Coding agent only. [Which of your accounts](coding-agents.md#several-accounts) of Claude or Codex it uses, such as `work` |
| `asks` | before each change and command | Coding agent only. [`commands`](coding-agents.md#fewer-questions): it changes files in its folder without asking. Pi needs [`never`](coding-agents.md#pi-does-not-ask) |

## Models

agent-dock does not choose models itself. It hands the chosen name to your code, so the names can
be anything your code understands. See how to read it in
[LangGraph](langgraph-agents.md#choosing-a-model), [CrewAI](crewai-agents.md#the-entry) and
[Python functions](python-agents.md#what-else-is-in-context).

A caller who asks for a name that is not listed gets an error with the choices.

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

Every variable you list must have a value. Until then, the page shows **Needs a key** and the agent
does not run. Names that start with `DOCK_` are not allowed. `.env` files are not read.

## Packages

Packages go in a `pyproject.toml` beside `agent.yaml`:

```toml
[project]
name = "invoice-checker"
version = "0.1.0"
requires-python = ">=3.12,<3.13"
dependencies = [
  "langgraph==1.3.5",
  "langgraph-checkpoint-sqlite==3.2.0",
]

[tool.uv]
package = false
```

A LangGraph agent needs `langgraph` and `langgraph-checkpoint-sqlite`. A crew needs `crewai`. A Google ADK agent needs `google-adk`, a Pydantic AI agent `pydantic-ai-slim`.
A Python function needs only what it imports.
agent-dock installs them into the agent's own folder on first use. Without a `pyproject.toml`, the
agent uses the packages of agent-dock itself.
