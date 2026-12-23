# Getting started

This page takes you from nothing to your own agent answering in the browser.

## 1. Install

You need Linux or Windows, git and [uv](https://docs.astral.sh/uv/getting-started/installation/). uv
downloads the right Python if you do not have it.

```sh
git clone https://github.com/fakhrulfaiz/agent-dock.git
cd agent-dock
uv sync
```

Run the commands on this page from the `agent-dock` folder. On Windows use PowerShell. Where its command
differs, it follows in a second block. Windows support is new, so please report problems.

## 2. Try an agent in the terminal

```sh
uv run dock run approve-expense "Taxi 30 USD"
```

The first time, this installs the agent's packages. Then you see:

```
[read]
[ask]
Approve this expense? Taxi 30 USD (yes or no)
>
```

The names in brackets are the agent's steps. Type `yes`, and it answers
`Approved: Taxi 30 USD`. No model and no key were involved.

`dock run` starts a fresh conversation every time and saves nothing. It is made for trying things.

## 3. Start the service

```sh
uv run start.py
```

It prints a token. The page and your apps need it. It is made the first time and kept in your user folder, so it is the same next time.

[Settings](settings.md) and keys can be kept too: write them as `NAME=value`, one on each line, into `~/.config/agent-dock/env`, or
`%APPDATA%\agent-dock\env` on Windows. Only `start.py` reads this file. What is set in the terminal comes first.

On this page you can also make and change agents, which means running code. `uv run start.py --no-edit` switches that off.

You can also start the service yourself, for example on a server. Then you choose the token, and changing agents is off unless you set
[`DOCK_EDIT=1`](settings.md):

```sh
export DOCK_TOKEN=$(openssl rand -hex 32)
echo $DOCK_TOKEN
uv run dock serve
```

```powershell
$env:DOCK_TOKEN = uv run python -c "import secrets; print(secrets.token_hex(32))"
echo $env:DOCK_TOKEN
uv run dock serve
```

Open <http://127.0.0.1:8790> and sign in. You can [read more about the page](admin-page.md).

## 4. Use a model

The examples `chat` and `research-crew` need a DeepSeek key:

```sh
export DEEPSEEK_API_KEY=your-key
```

```powershell
$env:DEEPSEEK_API_KEY = "your-key"
```

Then:

```sh
uv run dock check chat
uv run dock run chat "Tell me a short joke"
uv run dock run chat --model deepseek-v4-pro "Which is larger, 9.9 or 9.11?"
uv run dock run research-crew "Why is the sky blue?"
```

`dock check` loads an agent without sending it anything. It shows which field your message goes
into, where the reply comes from, and any problem. It ends with `OK` when all is well.

You can also set it [on the page](keys.md), without a restart. If you set it here and the service was already running, stop it with Ctrl+C and start it again, so that it sees the key.

## 5. Make your own

Each agent is a folder in `agents/`. The folder name is the agent's id: lower case letters,
digits and `-`.

```
agents/greeter/
  agent.yaml        what it is called and where the code is
  graph.py          your code
  pyproject.toml    the packages it needs
```

The [README](../README.md#make-your-own-agent) has a complete small example without a
`pyproject.toml`. Such an agent uses the packages agent-dock itself has, which include LangGraph
but no model packages. Add a `pyproject.toml` as soon as you need others. The easiest way is to
copy the one from the example closest to yours, then change the name and the packages.

To add a package later, to an agent that has a `pyproject.toml`:

```sh
uv add --project agents/chat requests
```

New folders appear on the page at once, and the next message uses your changed code.

You can also [make agents on the page](admin-page.md#new-agent), without writing code.

## Next

- [LangGraph agents](langgraph-agents.md)
- [CrewAI agents](crewai-agents.md)
- [Google ADK agents](adk-agents.md)
- [Pydantic AI agents](pydantic-ai-agents.md)
- [OpenAI Agents SDK](openai-agents.md)
- [Python functions](python-agents.md)
- [Coding agents](coding-agents.md)
- [Use it from your app](use-from-your-app.md)
