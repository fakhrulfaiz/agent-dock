# Tools of MCP servers

For people who build agent-dock. What a person sees is in [mcp-servers.md](../mcp-servers.md).

**Goal:** any agent, of any kind and in any language, uses tools of MCP servers, and a person decides about each tool.

## The service connects, not the agent

`servers.py` holds one connection for each agent and server, in a task of its own, and closes it when it was unused for `DOCK_IDLE_MINUTES`.
The list of tools goes to the process in `load`. The process asks for a tool with `call` and gets a `result`, see [contract.md](contract.md).

The other way was to give each framework its own MCP package. Then every agent needs that package and the token, asking works
differently in each, and an agent in another language starts from nothing.

## Asking

`_ask` in `executor.py` ends the message with a question, while the run goes on in its process and waits for the tool. `Work` is that run;
it outlives the `Run` of one message. The answer comes as the next message, and becomes the `result`. So it works for kinds that cannot
stop and continue by themselves, and nothing of a run is done twice.

- `ask.tool` marks such a question. After a restart of the service these are closed as failed, as the process is gone.
- In a process with several conversations, Stop and "nobody answered" end the run, not the process.
- A process says `uncall` when it no longer waits, for example when a coding agent's own time is up. Then a late yes does nothing.
- What a run said and cost before the question is taken off what it reports at the end, so nothing counts twice.

## Other agents

`agents` in `agent.yaml` (`team.py`) puts other agents on the same path: a `Tool` whose server is `TEAM`, called `ask_<id>`. So no adapter knows about it, and an agent in any
language can do it. `Team.ask` sends the message through `Ways.talk`, like that of an app, so waiting, limits and stopping are those of every message.

- A question of the agent that was asked goes into `work.asks`, with its text. The person's answer is a new message to that agent and not the `result`.
- `Work.below` has the conversations a run has started. Everything that ends the run ends them first, and waits for it.
- Who waits for whom travels in the state of the call (`CHAIN`), which no client can set. A circle in `agent.yaml` is refused when a process starts, since two agents
  with a process for each run could otherwise take all processes from each other and wait for ever.
- Each call is a new conversation. One conversation for all calls would make calls side by side impossible ("busy"), and would mix up what they are about.
- In a try, `trials.ask_agent` tries the other agent as well, so nothing of it is counted as a run.

## In the process

`worker/dock_tools.py` has the calls, and `mcp_tools` for code that names its tools itself. The adapters give the tools to the others.
A coding agent starts `_dock_mcp_bridge.py`, a small MCP server that talks to the adapter over a port of this computer, with a secret for each conversation.

## Pictures

`servers.answer_of` takes the pictures out of an answer and leaves `[picture <id>]` in the text. The process keeps them in memory (`dock_tools`), and each adapter adds
the latest 8 to a request to the model, just before it goes out. So no conversation is saved with pictures in it: LangGraph saves the whole state after each step, and a long
task on a screen would soon fill the disk.

| Kind | Where |
|---|---|
| LangGraph | `BaseChatModel._convert_input`, which every chat model of LangChain passes. A graph that calls a model without LangChain gets the text |
| CrewAI | A hook before each request |
| Google ADK | `before_model_callback` of our plugin |
| Pydantic AI | `before_model_request` of a capability |
| Coding agents | The bridge answers with the pictures, and the program does the rest |
| Functions and programs | `look` returns them |

They follow the answers of tools as a message of the person, since most providers take only text as the answer of a tool. Pydantic AI knows for each provider what to do, so there they
stay in the answer.

## The screen of a sandbox

`servers.OWN_SCREEN` is a server that `Agent.servers` adds for `runs_in: desktop`. Its program is part of the image of the sandbox, and `in_sandbox` talks with it over
[envd](sandbox.md). It is an MCP server like any other, so every kind of agent has it. `type_secret` is left out: it is for the Vault of Agentry.

A coding agent asks before it uses a tool of an MCP server. For our own tools that would be a second question, and one for each click. OpenCode gets a rule, Codex reads it
from the tool (`ANNOTATIONS`), and `ours` in `_dock_acp.py` answers the others.

The service checks each call against `agent.yaml` again. What the process says is never enough to use a tool.
