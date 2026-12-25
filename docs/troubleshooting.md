# Troubleshooting

Start with `uv run dock check <id>`. It loads the agent and names the problem. The full error is in the
terminal where the service runs.

## Reporting a problem

[Open an issue](https://github.com/fakhrulfaiz/agent-dock/issues) with what you did, the message you saw, and the last
lines from the terminal where the service runs. They name the step that failed. Remove keys and private text. On
Windows, add the output of `uv --version` and `winver`.

## Starting the service

**DOCK_TOKEN must be set and at least 32 characters long**
Set one: `export DOCK_TOKEN=$(openssl rand -hex 32)`. In PowerShell:
`$env:DOCK_TOKEN = uv run python -c "import secrets; print(secrets.token_hex(32))"`.

**address already in use**, on Windows **only one usage of each socket address is normally permitted**
Another program uses port 8790, perhaps an agent-dock you started earlier. Stop it, or choose another
port with `DOCK_PORT`.
On Windows, an agent-dock that runs in WSL counts too.

**DOCK_PORT must be a number, not 'x'**
Correct the value. The same goes for `DOCK_IDLE_MINUTES`, `DOCK_ANSWER_MINUTES` and `DOCK_CREW_PROCESSES`.

**No agent 'x' in /some/folder**, or an empty list on the page
agent-dock looks in the `agents` folder of the folder you started it from. Go there, or set
`DOCK_AGENTS_DIR`. The folder needs an `agent.yaml`.

**That token was not accepted**
The page wants the value `DOCK_TOKEN` had when the service started. If you made a new one since, restart
the service.

## Loading an agent

**go is not installed, or agent-dock cannot find it**
The command of a [program](any-language.md) starts with something that is not on the `PATH` agent-dock was started with. Install it and start agent-dock from a new terminal.

**X did not say that it is ready**
A [program](any-language.md#the-messages) has to answer the first message within a minute, and send each line at once.

**github could not be reached**, **github refused the token in GITHUB_TOKEN**, **github did not answer in time**
An [MCP server](mcp-servers.md) of the agent has a problem. Correct it under **Settings**, or remove the server there.

**uv is not installed**
The service cannot find `uv`. Install it, or start the service from a terminal where `uv --version`
works.

**Could not install the packages of X; see the service log**
Look at the error in the terminal. Most often a package name or version in the agent's `pyproject.toml`
is wrong, or there is no network.

**X could not be started**, or **uv could not be started**
The terminal shows the step and the reason. On Windows a virus scanner may have blocked the program.

**The packages of X changed while it is working**
Windows cannot replace packages in use. Wait for the running work to end, or stop it, then send the message again.

**The provider refuses the key of an agent with a connection**

The provider gets the token of agent-dock, which starts with `dock-`, instead of the key. The code names the address of the provider itself. Let it read the
address [from the environment](keys.md#keep-a-key-away-from-the-agent), or take `connection` out and list the key in `env`.

**X needs DEEPSEEK_API_KEY**
The variable is in the agent's `env` list but has no value. [Set it](keys.md) under **Settings** on the page, or where you start the service, and restart it then.

**x is not installed. Install it with: ...**
A [coding agent](coding-agents.md#the-programs) needs this program. If you have it, the service cannot find it: start the service from
a terminal where the program works.

**Sign in to X first**
Sign in to the program in a terminal, or set its key and list it in `env`, then send the message again.

**X could not be set to ask before it acts, so agent-dock does not use it**
The installed version has no mode that asks, or another name for it. Update the program, or agent-dock.

**X cannot continue this conversation. Start a new one**
The program no longer has the conversation, or `folder` was changed.

**Nobody answered**
A coding agent asked for permission and got no answer in time. What it asked for did not happen. Send the message again.

**No module named 'x'**
The package is missing from the agent's `pyproject.toml`. Add it with
`uv add --project agents/<id> <package>`. If the agent has no `pyproject.toml`, copy one from another
agent first. Otherwise the package is added to agent-dock itself.

**entry in agent.yaml must look like module:object**
Write the file name without `.py`, a colon, and the variable: `graph:builder`.

**entry 'graph:builder' must be a StateGraph, or a function that gives one**
Point `entry` at the variable with the graph, or at a function without arguments that returns it.

**The graph waits at a step with interrupt_before or interrupt_after, …**
Remove it from `.compile(…)`. In the node, ask with `interrupt("Send it?")`, which shows the question in the chat.

**The graph's input needs 'messages' or one text field, but it has …**
Set `input` in `agent.yaml` to the field your message should go into.

**Cannot tell which field is the reply. Set output in agent.yaml**
Set `output` to the field that holds the answer.

**The crew has no {placeholder} for the message**
Write one in a task, such as `Explain this topic: {topic}`.

**The crew has several placeholders: …**
Set `input` in `agent.yaml` to the one your message fills.

**A task has human_input=True, which waits for a terminal. Remove it**
Crews cannot ask questions here. Use a [LangGraph agent](langgraph-agents.md#asking-a-question) for that.

**The function '…' must take two arguments: message and context**
Write it as `def run(message, context):`, also when it does not use one of them.

**The function returned nothing**, or **The reply must be text, not …**
Every message needs a reply: `return` or `yield` a string. Turn other values into text, for example with `str` or `json.dumps`.

**agent-dock was updated while it ran. Restart it**
The service still runs the version from before the update. Stop it and start it again.

## Agents with a fence

| What you see | What to do |
|---|---|
| `A fence needs bubblewrap, which is not installed` | Install it, then start agent-dock again |
| `A fence needs namespaces of its own, which this system refuses` | On Ubuntu 24.04 and later an AppArmor setting can refuse them: add a profile for `bwrap`, or ask who looks after the computer. In a container the container has to allow it |
| `The fence blocked ...` | Add the site in **Settings** if the agent should reach it |
| A file or program is not found, but it is there | It is outside [what the agent sees](fence.md#files). Put it in the agent's folder |
| A request fails without a question | The program does not use `HTTPS_PROXY`, or the address is on this computer and its port is not listed |

## Sending messages

**This conversation is busy with an earlier message**
One conversation does one thing at a time. Wait, stop the earlier run, or use another conversation.

**The earlier message was already received and its run did not finish**
The same message id was sent before, and that run failed or was stopped. Send the text with a new id.

**X does not offer the model 'y'**
Use one of the choices in the message, or add the name to `models` in `agent.yaml`.

**X cannot take photo.png**
The message says which [files](files.md#what-an-agent-takes) it takes. Pictures and PDF files are off for agents with a model until you turn them on in **Settings**, under **Files**.

**This agent takes text only**
An app sent an object. Send a text, or say in `agent.yaml` what the agent [`takes`](agent-yaml.md#json-in-and-out).

**The agent's process stopped**
The agent crashed, ran out of memory, or was ended because another run in it would not stop. Send the
message again. If it happens every time, look at the error in the terminal.

**A2A version '…' is not supported by this handler**
Add the header `A2A-Version: 1.0`.

## Files, on Windows

**Another program is using this file, or it is read-only**, or **is using the agent's folder**
Close it in the other program and try again. A terminal that is open in the folder counts too. Nothing was changed.

**Windows does not allow a folder with the name 'x'**
Names such as `con`, `nul` and `com1` belong to Windows. Choose another id.

**Is anything still running?** After the service has stopped, this PowerShell command shows agent processes that are
left. It should print nothing:

```powershell
Get-CimInstance Win32_Process | Where-Object CommandLine -like '*_dock_worker.py*' | Where-Object Name -notlike 'powershell*' | Select-Object ProcessId, Name, CommandLine
```

## Other surprises

**My code change has no effect.** A run that had already started finishes with the old code. The next message
uses the new one. Changes to files other than `.py`, `.yaml` and `.toml`, such as a prompt in a text file that is read
at the start, need a restart of the service.

**There is no New button, or "Editing is off".** Start the service with `DOCK_EDIT=1`. See
[Editing](admin-page.md#editing).

**A node shows no prompt.** The prompt is put together while the agent runs. Look in the Code tab.

**The reply does not stream.** Only some graphs can. See
[Streaming the reply](langgraph-agents.md#streaming-the-reply). Crews never stream.

**Stop takes 5 seconds and ends other conversations.** A node is blocking. See
[Stopping](langgraph-agents.md#stopping).

**The crew forgets what I said.** Each message is a new run. See
[CrewAI agents](crewai-agents.md#what-is-not-supported).

## In Agentry

**Agent dock is not reachable**
agent-dock is not running, or `AGENT_DOCK_URL` is wrong as seen from Agentry's API.

**Agent dock refused the token**
`AGENT_DOCK_TOKEN` differs from `DOCK_TOKEN`. Restart Agentry's API after you correct it.

**Agent dock no longer has this agent**
The agent's folder was removed or renamed.
