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

## In the process

`worker/dock_tools.py` has the calls, and `mcp_tools` for code that names its tools itself. The adapters give the tools to the others.
A coding agent starts `_dock_mcp_bridge.py`, a small MCP server that talks to the adapter over a port of this computer, with a secret for each conversation.

The service checks each call against `agent.yaml` again. What the process says is never enough to use a tool.
