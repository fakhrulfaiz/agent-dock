# Backlog

What agent-dock could do next, most useful first. Nothing here is promised, and the order can change.
Size: **S** is a day or less, **M** a few days, **L** a week or more.

The order of the core, and what each part means, is in [design/core.md](design/core.md).

## Now

| Item | Size | Done when |
|---|---|---|
| **Windows, on a real computer** | M | Install, run, Stop, crash and edit work there, and nothing keeps running after the service closes. The code is written |
| **Add-on for the Agentry desktop app** | L | A switch in the app downloads, starts, watches and stops agent-dock |
| **Container for servers** | M | One image runs beside Agentry, with no public port, and agents and conversations survive an update |

## Not the same everywhere yet

Things that work for one and not yet for the others. A line goes away when it works for all, or when the last column says why it never will.

| What | Works for | Still to do | Size |
|---|---|---|---|
| **Sign in with a button** | Claude, Codex | OpenCode, Gemini CLI, Pi. They sign in inside their own terminal screen, so first find out whether each can do it without one | M |
| **Several accounts** | Claude, Codex | OpenCode, Gemini CLI, Pi. First find out whether each can keep its sign-in in another folder | S each |
| **An API key in the form** | Claude, Gemini CLI | Codex, OpenCode, Pi. OpenCode and Pi use many providers, so the form has to ask which one | S each |
| **Ask without the person's own setup, tried with a model** | Claude, OpenCode | Codex and Gemini CLI start this way, but nobody was signed in to them. Measure the tokens before and after. Gemini CLI still reads its skills and `GEMINI.md` | S |
| **Commands without asking, in a sandbox** | Codex | Claude has a sandbox of its own that could be turned on (Linux). OpenCode and Gemini CLI can run [in a sandbox](sandbox.md), but still ask there. Find out what Codex does on Windows | M |
| **Seeing that a sign-in no longer works** | Claude, Codex, after a message or a load fails | Before the first message: **Signed in** only means that the file is there. The other programs show their command | S |
| **Tried with the real program, up to a finished sign-in** | None | Claude and Codex: a first and a second account. So far only their sign-in page was opened | S |
| **A connection, so that the key stays in agent-dock** | All frameworks, Python functions and programs, with DeepSeek, OpenAI and Gemini | Anthropic and others. Coding agents that use an API key (Claude, Gemini CLI): first find out whether each takes another address. A choice in the form for a new agent | S each |
| **A connection, tried** | LangGraph, CrewAI, Pydantic AI, a function and JavaScript with DeepSeek, Google ADK with Gemini, each with a stand-in for the provider | With a real provider. Libraries with OpenAI. ADK through LiteLLM. Go | S |
| **Connect other apps** | Claude Code, Codex, OpenCode, Gemini CLI, Agentry | Pi has no MCP of its own. The copied lines are for bash; PowerShell needs `$env:DOCK_TOKEN` | S |
| **Connect other apps, tried** | Codex and Gemini CLI take the line and save it | Use agent-dock from a signed-in Codex and Gemini CLI | S |
| **Check a key** | DeepSeek, OpenAI, Anthropic, Gemini, with a stand-in for DeepSeek | With real providers. Tokens of MCP servers and keys of other services have no **Check** | S |
| **State on the page** | LangGraph | CrewAI, Google ADK and Pydantic AI have no list of fields like it. ADK shares values with `output_key`, which could be shown. The state of a graph inside the graph. Seeing it with editing off | S each |
| **Runs in a sandbox, on the page** | **Settings** of every agent | The forms for a new agent and for one from a folder | S |
| **Runs in a sandbox, tried** | All frameworks, Python functions and a program with a stand-in for the model. The five coding agents install and start; Claude and OpenCode show their models | A finished sign-in inside a sandbox (Claude, Codex, Gemini CLI, Pi). Go. agent-dock on Windows. A service on another computer. MCP tools from a sandbox | S |
| **Using a screen with Cua Driver, tried** | Linux: the desktop of a sandbox | A real screen, macOS and Windows. A model that uses it | S |
| **Pictures from tools** | All kinds, and the helpers for JavaScript and Go | Pi has no MCP, so it gets no tools at all. A LangGraph graph that calls a model without LangChain. CrewAI with `planning`, and with models it does not know can see. Mistral, which takes no message of a person right after a tool. Pictures of tools in the chat and under Runs | S each |
| **Pictures and the screen, tried** | A real desktop with OpenCode and a model that sees. What LangChain, CrewAI, Pydantic AI and Google ADK send, with a stand-in for the provider | Claude, Codex and Gemini CLI, also that they do not ask about our tools as well. The frameworks with a real model. Windows | S |
| **Tried on a real Windows computer** | None | Sign in (the program opens the browser itself there), **Choose…** with several drives, the width of the chat, installing a coding agent. Part of **Windows, on a real computer** | S |

## Next

### 1. More kinds of agents

| Item | Size | Notes |
|---|---|---|
| **Helper files for more languages** | S each | Rust, Java and C#. They can speak the messages already, see [any-language.md](any-language.md) |
| **An agent at an address (A2A)** | M | It runs elsewhere, so there is no code, graph or package list to show |
| **More coding agents** | S each | Antigravity, GitHub Copilot, Grok, Kimi, Devin, Cursor, Qwen Code, Goose. Each only after a try that it asks before it acts |
| **OpenAI Agents SDK** | M | Handoffs show as steps |

### 2. Run in a sandbox

It is there for every kind of agent, see [sandbox.md](sandbox.md). What is left:

- Choosing the network for an agent: none, or only a list of addresses. Agentry Sandbox can do it already, so this is a setting and a field. Size **S**.
- Stand-ins for the keys in `env`: the real key is added on the way out, only for the addresses it belongs to. A connection has this already. Size **M**.
- Limits for memory and processor for each agent, and an image of one's own, such as one with Go. Size **S**.
- The project of a coding agent: a folder of this computer that is copied there and back. Size **M**.
- The screen of a `desktop` agent, its files and its terminal on our page. Today they are on the page of Agentry Sandbox. Size **M**.

### 3. Tools and connections

| Item | Size | Notes |
|---|---|---|
| **Sign in to MCP servers** | M | For servers that want a sign-in through the browser instead of a token |
| **Agentry's tools and apps** | L | An agent opts in to chosen tools. Agentry keeps the sign-ins and asks for approval as usual |
| **Agents that call each other** | M | One agent uses another as a tool, or as a node of a graph: choose the agent, the field to send and the field for its reply. With a limit on depth and on loops |
| **The state after each step** | M | In a run, what each node was given and returned. Off until a person turns it on, as it can hold private things |
| **More for model connections** | S each | A list of the provider's models, short names such as `fast`, another model when one fails. The base is there, see [model-connections.md](design/model-connections.md) |

### 4. Files

- Send files and images to an agent, and get files back. Size **L**. The plan is in [files.md](design/files.md).
- `agent.yaml` says what an agent accepts, so an app can refuse the wrong type before sending it.
- Size limits, and files are removed with their conversation.

## Later

### Easier to build with

| Item | Size | Notes |
|---|---|---|
| **Import from Git** | M | A folder can be brought in already. This takes an address, shows the code and packages, and asks, before anything is installed or run |
| **Templates** | S | Research, support desk, document questions, approval flow |
| **Undo for edits** | S | The last versions of each file, with a comparison |
| **Packages view** | M | Each agent's packages, their size, updates, and a clean-up of what no agent uses |
| **Restart on change** | S | For people who edit in their own editor |

### Easier to trust

| Item | Size | Notes |
|---|---|---|
| **Test cases per agent** | M | Saved messages with what the reply must contain, run on the page or with `dock test` |
| **Look inside a step** | M | What went in and out of each step, off by default because it stores more of what people write |
| **Continue from an earlier step** | M | LangGraph keeps the state after each step, so a run can branch from one |
| **Budgets** | M | A price per model and a monthly limit per agent: a warning at 80%, new runs refused at 100% |
| **Run records** | M | Message, steps, questions and answers, result, time and cost of each run |
| **Traces for other tools** | S | OpenTelemetry, off by default |

### Running it for more people

| Item | Size | Notes |
|---|---|---|
| **Several docks** | M | One page connected to this computer and a server |
| **Several tokens** | M | Each with its own agents and rights: use, read, edit |
| **Limits per agent** | S | Runs at once, longest run, waiting line |
| **Backup and move** | S | One command each way for agents and conversations, without keys |
| **PostgreSQL** | L | Only when one computer is no longer enough |

## Known limits to fix

| Limit | Size | Idea |
|---|---|---|
| A LangGraph node that blocks takes 5 seconds to stop, and ends that agent's other runs | M | Optional process per run, as crews have |
| After Agentry is ended by force, an agent may answer "busy" until its old run is done | S | The plugin waits, or stops the old run, instead of failing |
| Python functions report tokens only with a connection | S | A call in `context`, when somebody needs it |
| Crew replies arrive in one piece | M | Stream the last task when the crew allows it |
| Only a crew made by a function can use the chosen model | S | Say so on the page, or set the model on the members |
| A crew with `memory=True` shares its memory between all conversations | M | A memory folder per conversation |
| Scheduled messages from Agentry arrive with extra text around them | S | The plugin sends only what the person wrote |
| Runs are not counted in Agentry's usage | M | Needs a change in Agentry too |
| On Windows, new packages for an agent wait for its running work, and the message fails after a minute | M | A second environment beside the old one |
| Agents cannot take Kanban cards or be a workflow step in Agentry | L | Needs a change in Agentry too |

## Not planned

- **A framework of our own.** agent-dock runs agents made with others.
- **Code from LangGraph's own server** (`langgraph-api`). Its licence does not allow this use.
- **Running unknown code without asking.** Importing never starts an agent by itself.
