# Connect a coding agent

Claude Code, Codex, OpenCode, Gemini CLI, Agentry and every other program that speaks MCP can use agent-dock. They can look at your agents, build and
repair them, and send them messages.

The page has these lines ready to copy: **Connect other apps**, below the list of agents. Choose your app there.

## Set it up

The address is `http://127.0.0.1:8790/mcp`, over HTTP, with the header `Authorization: Bearer` and the value of `DOCK_TOKEN`.

**Claude Code**, in a terminal where `DOCK_TOKEN` is set:

```sh
claude mcp add --transport http agent-dock http://127.0.0.1:8790/mcp --header "Authorization: Bearer $DOCK_TOKEN"
```

**Codex**. `DOCK_TOKEN` has to be set each time you start Codex:

```sh
codex mcp add agent-dock --url http://127.0.0.1:8790/mcp --bearer-token-env-var DOCK_TOKEN
```

**OpenCode**:

```sh
opencode mcp add agent-dock --global --url http://127.0.0.1:8790/mcp --header "Authorization=Bearer $DOCK_TOKEN"
```

**Gemini CLI**:

```sh
gemini mcp add --scope user --transport http agent-dock http://127.0.0.1:8790/mcp --header "Authorization: Bearer $DOCK_TOKEN"
```

In PowerShell, write `$env:DOCK_TOKEN` in the place of `$DOCK_TOKEN`.

**Agentry**: add an MCP server with that address and header where it lets you connect apps. This lets agents in Agentry build and use
agents here. To chat with your agents in Agentry you need the [plugin](connect-to-agentry.md) instead.

To let these programs change agents, start the service with `DOCK_EDIT=1`. Without it they can only look and send messages. Read
[Security](security.md#other-programs) first.

## What it can do

| Tools | What for |
|---|---|
| `list_agents`, `look_at_agent`, `list_files`, `read_file`, `recent_problems` | Looking |
| `list_versions`, `compare_version` | Earlier [versions](tests.md#versions) of an agent's code |
| `check_agent` | Loads an agent and says why it does not work |
| `send_message`, `get_reply`, `stop` | Talking. A reply that takes over 50 seconds is fetched with `get_reply`. Files the agent gave are named with their address, which needs the token |
| `list_guides`, `how_agents_are_made` | Lists built-in features, frameworks, and topic guides, and returns any skill or topic guide as text |
| `list_docs`, `search_docs`, `read_docs`, `ask_context7` | [Documentation](#documentation) |
| `create_agent`, `bring_folder` | A new agent (also one of the [architectures](admin-page.md#architectures)), or one from code that is already there |
| `look_at_repository`, `read_from_repository`, `bring_repository` | An agent from a Git address. It is told to ask you before the last one |
| `look_for_newer_code`, `take_newer_code` | [Newer code](tests.md#newer-code-from-a-git-address) of such an agent. It is told to ask you before the last one |
| `write_file`, `delete_file` | Files of an agent |
| `go_back` | Makes an agent as it was in an earlier version |
| `compare_agents` | The same tests on [several agents](tests.md#compare-several-agents) |
| `keep_test`, `run_tests`, `compare_tests`, `test_results` | Messages kept as [tests](tests.md#tests), on one version or [two next to each other](tests.md#compare-two-versions-or-models), and how they went |
| `what_can_change`, `change_picture` | Nodes, routers, the state, members, tasks and tools, as [on the page](admin-page.md#change-the-picture) |

The last six rows need `DOCK_EDIT=1`. Deleting a whole agent is only possible on the page.

## Skills

Skills teach a coding agent how agents are made here. There is a general one, and one each for LangGraph, CrewAI, Google ADK, Pydantic AI
and Python functions. Copy them to where your coding agent looks for skills:

```sh
uv run dock skills --list                       # see all skills and topic guides
uv run dock skills ~/.claude/skills             # Claude Code and OpenCode
uv run dock skills ~/.agents/skills             # Codex
uv run dock skills ~/.gemini/config/skills      # Antigravity CLI
```

The core `agent-dock` skill includes a short "Already built into Agent dock" map and copies on-demand topic guides into `agent-dock/references/`. Do it again after an update of agent-dock. Only its own skills are replaced.

## Documentation

`search_docs` finds pages in the official documentation of LangGraph, CrewAI, Google ADK and Pydantic AI, and `read_docs` reads one. In a terminal:

```sh
uv run dock docs langgraph interrupt
uv run dock docs langgraph https://docs.langchain.com/oss/python/langgraph/interrupts.md
```

Your words are compared on your computer. The site only sees which pages are read.

**Other documentation.** Any site with a list of its pages in an `llms.txt` can be added, with a name you choose:

```sh
export DOCK_DOCS="shop=https://shop.example.com/llms.txt,ours=https://docs.example.com/llms.txt"
```

**Context7.** [Context7](https://context7.com) has the documentation of thousands of libraries. It receives the question itself, so it is off
until you start agent-dock with `DOCK_CONTEXT7=1`. It works without a key; with one in `CONTEXT7_API_KEY` its limits are higher.

```sh
DOCK_CONTEXT7=1 uv run dock docs --context7 httpx "how to set a timeout"
```

## In a terminal

These need no running service:

| Command | What it does |
|---|---|
| `dock new langgraph my-agent` | Makes a small working agent to build on. With `plan-execute-langgraph` or another [architecture](admin-page.md#architectures), one that works that way |
| `dock bring ~/code/my-graph my-graph` | [Copies code that is already there](admin-page.md#code-you-already-have) |
| `dock bring https://github.com/someone/agents talk --folder agents/talk` | The same from a Git address. It shows what is in it and asks first |
| `dock check my-agent` | Loads it and says what is wrong |
| `dock run my-agent "Hello"` | Sends one message |
| `dock app add <name> <agents>` | Makes a [token for an app](use-from-your-app.md#a-token-for-your-app) |
| `dock skills [--list \| <folder>]` | Lists or copies the skills and topic guides |
| `dock docs <framework> <words>` | Looks something up |

A coding agent that works in the agent-dock folder can also change `agents/<id>` directly. The next message uses the new files.

## Without MCP

Everything is also there as plain HTTP with the same token. For an app that only sends messages, make a [token of its own](use-from-your-app.md#a-token-for-your-app).
The page uses these, and a program can too:

| Request | What it does |
|---|---|
| `GET /agents` | All agents |
| `GET /agents/<id>/inside` | What is in one; `?fresh=1` loads it again |
| `GET`, `PUT`, `DELETE /agents/<id>/files/<path>` | One file |
| `GET`, `POST /agents/<id>/edits` | What can be changed on the picture, and changing it |
| `POST /agents`, `POST /bring` | A new agent, and one from a folder |
| `POST /bring/look` | What is at a Git address. `POST /bring` with its `looked` then makes the agent |
| `POST /agents/<id>/newer`, `POST /agents/<id>/newer/take` | What changed at the Git address an agent came from, and taking files of it |
