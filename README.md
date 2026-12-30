<img src="docs/images/logo.svg" width="72" alt="">

# agent-dock

A workbench for your AI agents. See an agent as a picture, change it there or in its code, watch every step while it works, repair it with a coding agent, and use it from your apps.

It works with LangGraph, Deep Agents, CrewAI, Google ADK, Pydantic AI, the OpenAI Agents SDK, plain Python and other languages, and with coding agents such as Claude and OpenCode.
Your agents stay ordinary code in ordinary folders. Each has its own packages, so two agents that need different versions do not break each other.

![An agent at work on the agent-dock page: its graph in the middle, the chat on the right](docs/images/graph.png)

## What you can do

### Build on the picture

Add nodes, crew members, tools and agents, choose where each one comes from and goes to, and drag what earlier steps found into a prompt. In LangGraph, a model can answer
with [structured output](docs/admin-page.md#change-the-picture) that fills several fields. You see the code before it is saved, and you can always write it yourself.

![The dialog of a node: the fields it can use on the left, its prompt in the middle](docs/images/edit-node.png)

Or start from one of [seven architectures](docs/admin-page.md#architectures), a folder, a notebook, or [a Git address](docs/public-agents.md).

### See what it did

Every run keeps its steps with the calls of models and tools in them, what went in and out, times, tokens and cost.
[Run again from a step](docs/run-again.md), change the state first, pause at a node, or try one node alone.

![A run as a tree of steps, with what went in and out of the chosen one](docs/images/run.png)

### Repair and test it

Press **Ask**, and Claude, Codex, OpenCode or Gemini CLI [changes a copy of the agent](docs/admin-page.md#ask-a-coding-agent). You look at the changes, try the same message
with them, and save them or not. [Tests](docs/tests.md) tell you when something breaks, **Improve** works until they pass, practice runs cost nothing, and every version can be brought back.

### Use it

- Conversations that survive a restart, agents that ask you and wait for the answer, [files and pictures](docs/files.md) both ways
- [One JSON request](docs/use-from-your-app.md) from your app, [a chat for your web page](docs/web-page.md), A2A, and a token for each app that opens only the agents you choose
- [Share](docs/share.md) a chat with one agent, behind a password or open to anyone, at your own domain
- The [pages and the API](docs/web-apps.md) that a project brings, and the [database](docs/needs.md) it needs, started for you
- [Tools of MCP servers](docs/mcp-servers.md), each off, allowed, or asking you first, and [agents that ask other agents](docs/other-agents.md)

### Keep it in hand

- [Keys](docs/keys.md) by agent, which can stay out of the agent's own process
- [Limits](docs/limits.md) on time, tokens and money
- A [fence](docs/fence.md) or a [sandbox](docs/sandbox.md) around an agent you do not trust yet

What works for which framework, and what is still missing, is in the [backlog](docs/backlog.md#not-the-same-everywhere-yet).

## How it works

```mermaid
flowchart LR
  apps[Your apps] --> dock
  terminal[Your terminal] --> dock
  page[The web page] --> dock
  agentry[Agentry] --> dock
  dock[agent-dock] --> a["LangGraph agent<br/>with its own packages"]
  dock --> b["CrewAI agent<br/>with its own packages"]
  dock --> c["Python function<br/>with its own packages"]
```

Apps talk to agent-dock with plain JSON, or with [A2A](https://a2a-protocol.org) and [AG-UI](https://docs.ag-ui.com), open protocols for agents.
[Agentry](docs/connect-to-agentry.md), a chat app for agents, is one such app. You do not need it.

## Quick start

There is an [app for Windows](docs/desktop.md) that you build yourself for now. Otherwise you need Linux or Windows, git, and [uv](https://docs.astral.sh/uv/getting-started/installation/), which fetches
Python. The commands are the same on both, unless there is a second block for PowerShell on Windows.

```sh
git clone https://github.com/fakhrulfaiz/agent-dock.git
cd agent-dock
uv sync
uv run dock run approve-expense "Taxi 30 USD"
```

This example needs no API key. It asks whether to approve the expense. Type `yes`.

Now start the service:

```sh
uv run start.py
```

It prints an address and a token, which works like a password. The token stays the same next time. Ctrl+C stops the service.

Open <http://127.0.0.1:8790>, sign in with the token, and open **Approve expense**.

A bigger example, **Trip planner**, also needs no key. It looks into several things at the same time, tries again when something
fails, and asks you before it is done:

```sh
uv run dock run trip-planner "Paris, 3 days of food and music, under 500"
```

### With a model

Two more examples use a [DeepSeek](https://platform.deepseek.com) key: a plain chat made with
LangGraph, and a CrewAI crew of a researcher and a writer.

```sh
export DEEPSEEK_API_KEY=your-key
uv run dock run chat "Tell me a short joke"
uv run dock run research-crew "Why is the sky blue?"
```

In PowerShell the first line is `$env:DEEPSEEK_API_KEY = "your-key"`.

The first run of each takes longer, because it installs packages. To use them on the page, restart
the service with the key set.

## Make your own agent

Make a folder `agents/greeter` with two files, `agent.yaml` and `graph.py`:

```yaml
name: Greeter
description: Says hello
entry: graph:builder
```

```python
from typing import TypedDict
from langgraph.graph import END, START, StateGraph

class State(TypedDict):
    text: str

def greet(state: State):
    return {"text": f"Hello, {state['text']}!"}

builder = StateGraph(State)
builder.add_node("greet", greet)
builder.add_edge(START, "greet")
builder.add_edge("greet", END)
```

Now `uv run dock run greeter "Ada"` prints `Hello, Ada!`, and the agent is on the page too.

Or make one on the page without writing code. Press **New**.
Read [what that allows](docs/security.md#editing-on-the-page) first.

## Documentation

| | |
|---|---|
| [Getting started](docs/getting-started.md) | From nothing to a running agent |
| [LangGraph agents](docs/langgraph-agents.md) | Input, reply, questions, streaming, stopping |
| [CrewAI agents](docs/crewai-agents.md) | Placeholders, models, steps, limits |
| [Google ADK agents](docs/adk-agents.md) | Hand-overs, flows, questions, models |
| [Pydantic AI agents](docs/pydantic-ai-agents.md) | Tools that need a yes, history, models |
| [OpenAI Agents SDK](docs/openai-agents.md) | Hand-overs, tools that need a yes, other models |
| [Harness](docs/harness.md) | An agent for long work with files, commands, skills, memory and subagents |
| [Python functions](docs/python-agents.md) | An agent without a framework: history, steps, streaming |
| [Agents in any language](docs/any-language.md) | JavaScript, Go, Rust, Java and others |
| [Coding agents](docs/coding-agents.md) | OpenCode, Codex, Claude, Gemini CLI and Pi in a folder of yours |
| [Agents somewhere else](docs/agents-elsewhere.md) | An agent on another computer, by its address (A2A) |
| [Connect a coding agent](docs/connect-a-coding-agent.md) | Claude Code, OpenCode or Agentry builds your agents: MCP, skills, commands |
| [Agents that ask other agents](docs/other-agents.md) | One agent uses another as a tool or as a node of its graph |
| [Files and pictures](docs/files.md) | What each kind of agent takes, and how to give a file back |
| [Share an agent](docs/share.md) | A chat with one agent for other people: password or anyone, limits, your own domain |
| [Web apps](docs/web-apps.md) | The pages and the API that an agent's code brings, and who may open them |
| [What an agent answers from](docs/data.md) | Which texts it searches, where they come from, and how to load them |
| [What an agent needs](docs/needs.md) | A database beside an agent, here and where you publish it |
| [MCP servers](docs/mcp-servers.md) | Tools of other programs for your agents, and which ask you first |
| [Run with a fence](docs/fence.md) | An agent on this computer that sees only its own folder and the sites you allow (Linux) |
| [Run in a sandbox](docs/sandbox.md) | An agent that cannot reach your files, on this computer or another one |
| [Keys](docs/keys.md) | Set them on the page or in the terminal, and how they are kept |
| [agent.yaml](docs/agent-yaml.md) | Every field |
| [The web page](docs/admin-page.md) | Graph, code, runs, and making agents without code |
| [Use it from your app](docs/use-from-your-app.md) | One JSON request, tokens for apps, and A2A |
| [A chat on your web page](docs/web-page.md) | AG-UI, with a sample page |
| [Connect to Agentry](docs/connect-to-agentry.md) | Use your agents in Agentry |
| [On a server with Docker](docs/docker.md) | Start, update, backup, and a message each morning |
| [Backup and move](docs/backup.md) | Everything in one file, and back again on this or another computer |
| [Agents in an image](docs/pack-agents.md) | `dock build`, for a service that runs containers, and taking a graph elsewhere |
| [Traces](docs/traces.md) | Runs in Jaeger, Grafana, Langfuse and others, off until you want it |
| [Settings](docs/settings.md) | Every environment variable |
| [Run again from a step](docs/run-again.md) | Begin with the step that failed instead of the whole message |
| [Check each answer](docs/check-answers.md) | An answer that is not right goes back to the agent before you get it |
| [Repair and test an agent](docs/tests.md) | From a failed run to a change that works, and going back |
| [Ten agents from GitHub](docs/public-agents.md) | What happened when agents of other people were taken in |
| [Limits](docs/limits.md) | How long an agent may work, and how many tokens and how much money it may use |
| [Security](docs/security.md) | Read this before you put it on a server |
| [Architecture](docs/architecture.md) | How it works inside |
| [Troubleshooting](docs/troubleshooting.md) | Messages and what to do |
| [Backlog](docs/backlog.md) | What may come next, and known limits |

## Status

Early, and things may still change. LangGraph, CrewAI, Google ADK, Pydantic AI, the OpenAI Agents SDK, Python functions and coding agents, tested on Linux.

Windows: new, please [report problems](https://github.com/fakhrulfaiz/agent-dock/issues). See
[what to send](docs/troubleshooting.md#reporting-a-problem).

## Licence

[MIT](LICENSE)
