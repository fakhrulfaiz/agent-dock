# Backlog

What agent-dock could do next, most useful first. Nothing here is promised, and the order can change.
Size: **S** is a day or less, **M** a few days, **L** a week or more.

The order of the core, and what each part means, is in [design/core.md](design/core.md).

## Now

| Item | Size | Done when |
|---|---|---|
| **Windows, on a real computer** | S | Tried on 2026-12-30: install, run, questions, sharing, linked folders, a crash, and the app. Left: a coding agent, agents with a model, and a person using it for a while |
| **A harness of your own** | L | A new one with its parts as files and cards is there. Next: comparing two of them, then improving one. See [design/harness.md](design/harness.md) |
| **A harness as a program, further** | M | Done: install it, type its name, full screen, `@file` & pictures, per-folder always-allow commands, background commands (`/jobs`), custom look, opt-in chats & cost under **Runs**, `hooks:` (`after_edit`, `after_turn`, `before_tool`), `/rewind`, startup update notice, and command-change undo (`/undo` reverts workspace files changed by shell commands). Left: `update` on a real Windows computer. Not tried: macOS, a real Windows terminal, a real model with commands/skills/subagents |
| **Python 3.14 everywhere** | S each | Agents, CLIs, the service, `Dockerfile` (`python:3.14-slim-trixie`), and `desktop/build.sh` (`cpython-3.14.7`) now use 3.14 (Docker and desktop builds not yet rebuilt/tried on Windows). A project from elsewhere that names no Python stays with 3.12, as older packages (`numpy` 1, `langchain` 0.2, `pydantic` 2.8) have nothing ready for 3.14. 3.15: the frameworks install, not tried |
| **A harness in a host, further** | S each | `<name> acp` is there with host-provided `mcpServers` forwarding and `image` attachments, and Agentry already supports custom ACP brains (`custom-agents.ts`). Not tried live in Agentry or Zed yet |
| **Improve a harness, further** | S each | Done: command-running tests (`allow_commands`) in an isolated copy of a chosen `folder`, multi-round auto-improve (`rounds` 1–5 with held-out regression & budget guards), MCP `improve_agent` tool, and `dock improve` CLI. Not tried yet with a real coding agent and real model |
| **Repairs without a coding agent, further** | M | Done: packages, extras, versions that clash, values the code asks for, the field of the message or the reply, [another model](keys.md#use-another-model), handoff to a coding agent told what free repairs already tried, Google Cloud `google.cloud.*` package mapping, relaxing unresolvable old `pip freeze` lists, and zero-LLM `dock_entry.py` wrappers for class/zero-arg factory entries |
| **Another model, further** | S each | Done: tried with real DeepSeek on 2026-12-31; fixed provider URLs, embeddings swaps, custom OpenAI-compatible providers on the page, env-var model substitution across all five frameworks, answering model label on the Graph, and Gemini 3 `thought_signature` preservation across tool-call round-trips. Left: live checks with real Gemini 3, DeepSeek thinking, OpenAI, and Anthropic |
| **Import, further** | S each | Done: Python 3.11-or-older pinning, 500+ file repo candidate subfolder discovery & UI picker, `BaseSettings` key detection, 48-char secret stand-ins, and folders with spaces. Left: a list of packages at an address of its own which the fence blocks, and live check with `game-builder-crew` |
| **Webhooks for a harness** | M | An external event (such as a GitHub pull request) starts a harness unattended. Design in [design/webhooks.md](design/webhooks.md). Chat gateways (Telegram, WhatsApp) are backlogged for now, as Agentry already provides them via Chat SDK |
| **Add-on for the Agentry desktop app** | L | Docker-based add-on is wired in `agentry-web/desktop/addon-setup.mjs`; Docker-free native supervisor & UI are planned in [docs/superpowers/plans/2026-12-31-backlog-1-to-8.md](superpowers/plans/2026-12-31-backlog-1-to-8.md) (Tasks 11–12) |
| **A finished image to download** | S | `docker compose up` fetches it from a registry instead of building it. It needs a decision where, and a release for each version |

## Not the same everywhere yet

Things that work for one and not yet for the others. A line goes away when it works for all, or when the last column says why it never will.

| What | Works for | Still to do | Size |
|---|---|---|---|
| **Code that stays in its folder** | Python agents and programs, on this computer | Choosing another folder when it was moved. A fence, a sandbox and an image for such an agent, which has to be copied first | M |
| **A harness** | On this computer and behind a fence, with a stand-in for the model; MCP tool tokens, Work files browser, past-run picture highlighting, standalone `cli/` scaffold + Harness UI, runtime CLI skills, `/compact`, `/plan`, startup message queuing, and skill scripts (`skills/<name>/scripts/`) are in place | A real model. A sandbox, where commands could change the copy of its settings. `allow` for commands on Windows, which has no fence | M |
| **Get as CLI (standalone program)** | Python harnesses (`deepagents`), via `uv tool` | TypeScript/JavaScript harnesses and programs (e.g. Bun single-file binary or `bun`/`npm` global install), and other languages (`program` agents) | L |
| **The app** | Windows, built on Linux | A signature, updates by themselves, a release on GitHub, Linux and macOS. Moving agents from another computer into it, which `dock restore` can do | M |
| **An agent from a notebook** | Python notebooks, from a folder or a Git address: one file, made without a model | A notebook in a subfolder that imports the files beside it. A file of `%%writefile` is taken as it is, also when it runs the agent at its top. Packages that no `pip` line names are found by **Set up** only. Lines that call a model in another way than running the agent, such as making embeddings, stay. Tried with notebooks written for the tests, not yet with many public ones | S each |
| **Commands, effort, plans, questions and subagents in the chat with a coding agent** | Claude and OpenCode, tried with the real programs on Linux and a stand-in for the model. The rest with a stand-in program, on Windows too | The real programs on Windows. Codex (its subagents are off in Ask), Antigravity CLI and Pi: nobody could try what they send. OpenCode asks its questions in the reply, as its question tool is off. Choices of `/` in chats of apps | M |
| **More of a chat with a coding agent** | Queue, Send now, stop, earlier conversations | Speaking to it while it works without stopping it, going back to an earlier message, a branch of a conversation. Claude has all three, so begin there. Naming and deleting one conversation | M |
| **Ask decides itself** | Claude, Codex and Antigravity CLI with their own judge; OpenCode with agent-dock's rules | OpenCode works behind a fence on Linux and asks nothing (tried with the real program and a stand-in for the model). Without a fence it still asks for a script or a test run. Windows: no sandbox of Claude. None of this was tried with a real program | M |
| **Ask behind agent-dock's own fence** | An agent of the person with `runs_in: fence` | The programs as they are: first try sign-in renewal inside it with each | M |
| **The web server of an agent** | Agents with code on this computer and in a fence | Agents in a sandbox. Starting a database from a compose file. It is not in the plugin, MCP or the terminal, as only a person starts it | M |
| **The web server, tried on Windows** | Linux | Windows: the job object ends it, and `netstat` finds one that listens for others | S |
| **A value for one agent only** | Set under **Settings** of the agent | Not in the terminal. MCP servers, connections, judges and sandboxes take shared values only. `dock export` and `dock build` do not carry values | S |
| **An agent that checks its answer** (New agent) | LangGraph, Pydantic AI, CrewAI | OpenAI Agents SDK: its guardrails can only stop an answer, so it needs a loop of our own. Google ADK: its loop agent is being replaced by graph workflows, so it waits for those. Adding it to an agent that is already there, from the picture. A check by code instead of a model | S each |
| **A result that is checked, on the picture** | CrewAI (**Check** on a task) | Pydantic AI: an `output_validator` that asks a model. OpenAI Agents SDK: its guardrails stop a run and do not try again, so only good for what must never leave. Google ADK: a callback after the agent | S each |
| **An agent inside a node** | LangGraph: the graphs that the function of a node makes or holds, also several, read from the code | Names made in a loop. Which of two graphs ran, when both have a node of that name. Changing the inner graph on the picture. MCP servers whose settings are worked out while it runs, or that `load_mcp_tools` reaches. Other frameworks | S each |
| **Connections** | LangGraph, for nodes and routers made here, and conditions with a list such as `{"long": "slow"}`. Google ADK: agents in agents and flows. OpenAI Agents SDK: who hands over to whom. CrewAI: the results a task gets | LangGraph: lines that wait for several nodes. ADK: the nodes of a `Workflow`. OpenAI: two agents that hand over to each other, which cannot be written in one plain call each. Pydantic AI has one agent | S |
| **The state beside a prompt** | LangGraph and Google ADK (`output_key`). CrewAI: the words it fills in | OpenAI Agents SDK and Pydantic AI have no such words: their instructions are plain text | S |
| **Structured output** | LangGraph, with `with_structured_output`. Tried with a stand-in for a model only: a real one has to allow a tool that must be called | ADK `output_schema`, OpenAI `output_type`, CrewAI `output_pydantic`. A router whose model answers that way | S each |
| **An agent as a tool, on the picture** | Google ADK, OpenAI Agents SDK, only to add one | Changing and removing it there. Pydantic AI, CrewAI | S each |
| **Retries and time** | LangGraph | CrewAI has `max_retry_limit` and `max_execution_time` on a member, Pydantic AI `retries`. Google ADK and the OpenAI Agents SDK have it for the requests to the model | S each |
| **A fence** (`runs_in: fence`) | Linux | Windows: `sandbox-runtime` is alpha there and needs an administrator. macOS has no bubblewrap | L |
| **A fence, on the page** | **Settings** of an agent | The forms for a new agent. A button to keep an allowed site on the list, from the question. Telling from the Agentry plugin whether a person is in that chat, so that it can be asked there | S each |
| **A fence, tried** | All frameworks, a Python function and a JSON program; a coding agent and an MCP server with stand-ins | The real Claude Code, Codex, OpenCode, Antigravity CLI and Pi: sign-in, renewal of the sign-in (the file is mounted alone, so saving it may fail) and their own sandboxes. Go, Rust, Java. An Ubuntu that refuses namespaces | M |
| **A fence says what it refused** | Sites asked through the proxy | Refused files, and a program that does not use the proxy, look like any other failure | M |
| **A fence and protocols** | HTTP and HTTPS, and listed ports of this computer | SSH (git over SSH) and databases elsewhere. A proxy of the company (`HTTPS_PROXY` of agent-dock) | M |
| **Old conversations are deleted whole** (`DOCK_KEEP_DAYS`) | Agents on this computer | Agents in a sandbox keep what their framework saved inside the sandbox. The page does not show how large the trash is or empty it: it has no place for settings of the service | S |
| **Sign in with a button** | Claude, Codex | OpenCode, Antigravity CLI, Pi. First find out whether each can do it without a terminal screen (`agy login` may) | M |
| **Several accounts** | Claude, Codex | OpenCode, Antigravity CLI, Pi. First find out whether each can keep its sign-in in another folder | S each |
| **An API key in the form** | Claude, Antigravity CLI | Codex, OpenCode, Pi. OpenCode and Pi use many providers, so the form has to ask which one | S each |
| **Ask without the person's own setup, tried with a model** | Claude, OpenCode | Codex and Antigravity CLI start this way, but nobody was signed in to them. Measure the tokens before and after. Antigravity CLI disables default customizations only; check whether user skills and rules still load | S |
| **Commands without asking, in a sandbox** | Codex | Claude has a sandbox of its own that could be turned on (Linux). OpenCode can run [in a sandbox](sandbox.md), but still asks there. Antigravity CLI has no npm package so it is not installed inside a sandbox yet. Find out what Codex does on Windows | M |
| **Seeing that a sign-in no longer works** | Claude, Codex, after a message or a load fails | Before the first message: **Signed in** only means that the file is there. The other programs show their command | S |
| **Tried with the real program, up to a finished sign-in** | None | Claude and Codex: a first and a second account. So far only their sign-in page was opened | S |
| **A connection, so that the key stays in agent-dock** | All frameworks, Python functions and programs, with DeepSeek, OpenAI and Gemini | Anthropic and others. Coding agents that use an API key (Claude, Antigravity CLI): first find out whether each takes another address. A choice in the form for a new agent | S each |
| **A connection, tried** | All four frameworks with the real DeepSeek. A function and JavaScript with a stand-in | OpenAI and Gemini for real. ADK with Gemini. Go | S |
| **Connect other apps** | Claude Code, Codex, OpenCode, Antigravity CLI, Agentry | Pi has no MCP of its own. The copied lines are for bash; PowerShell needs `$env:DOCK_TOKEN` | S |
| **Connect other apps, tried** | Codex takes the line and saves it | Use agent-dock from a signed-in Codex and Antigravity CLI | S |
| **A limit of tokens for each day** | Checked at each request with a connection; otherwise after each message | Python functions, and programs that do not tell their tokens, only with a connection. A failed message without a connection is not counted | S |
| **In the container** | All frameworks, Python functions, JavaScript. OpenCode is installed and loads | Go: an image with it. A coding agent that does real work there; Codex, Claude, Antigravity CLI and Pi. Agents that run in a sandbox: the address of Agentry Sandbox from inside | S each |
| **`dock build`, tried** | LangGraph, JavaScript and OpenCode in Docker on Linux, without network | Cloud Run and other services. From Windows, where scripts lose the mark that they can be started | S each |
| **`dock export`** | LangGraph, tried with LangGraph's own server and Aegra | ADK (Agent Engine) and CrewAI (its own platform) | S each |
| **Traces, tried** | Jaeger | Langfuse, Phoenix, Grafana. Each request to a model as a step of its own | S |
| **A message from a timer, tried** | `dock send` on Linux and in the container | Windows Task Scheduler on a real computer | S |
| **Repair, tests and versions** | All frameworks, Python functions, programs | Coding agents have no code to repair, but a test for one (a task in a copy of a folder) would be useful. Agents in a sandbox: written, a try was not run there. Files that are not text are not in a version | M |
| **What a test can check** | Steps and tools: all frameworks. Fields: every agent with `returns`. Seconds: all | Python functions and programs have to tell their steps and tools; a tool of its own that a function does not tell passes `avoids` unseen. Tokens and dollars of functions, and of programs that do not tell them, only with a connection. Coding agents have no tests | S each |
| **A model that judges** | DeepSeek, OpenAI and Gemini, for every agent with tests | A field for it in **Settings**, today only `agent.yaml` and HTTP. It sees no files and not what was said before. Anthropic, when it is a connection | S each |
| **A model that judges, tried** | Stand-ins for DeepSeek and Gemini | A real model, of any provider | S |
| **Compare versions and models** | All frameworks, functions and programs, on the page, in the terminal, over HTTP and MCP. Tried with a function | Another model for a kind that cannot choose one is refused at each message, not before. In a sandbox: not tried. Results are gone after the next try | S |
| **Check of each answer** | Every kind, on the page, in `agent.yaml`, in a run and in tests. Tried with stand-ins | An agent that `takes` fields. A command as a check (`uv run pytest`) for coding agents. Holding back files of an answer that was not right | S each |
| **Check of each answer, tried** | A stand-in for the model | A real model, and one long run | S |
| **Which architecture is best** | The table, on the page, in the terminal and over MCP | Real numbers for the seven templates with one model and one set of tests. It costs money, so a person starts it | S |
| **Repair, tried** | A stand-in for the coding agent, with a Python function | A real coding agent and a real model | S |
| **Antigravity CLI, installed and tried** | `agy acp` handshake (models, modes, thinking level) on Linux; stand-ins in tests | Installing from the page (no npm package), installing inside a sandbox, Windows, real prompt and tool approval with `agy acp` | S |
| **Check a key** | DeepSeek, OpenAI, Anthropic, Gemini, Firecrawl, with a stand-in for DeepSeek | With real keys. Tokens of other MCP servers and keys of other services have no **Check** | S |
| **State on the page** | LangGraph | CrewAI, Google ADK, Pydantic AI and the OpenAI Agents SDK have no list of fields like it. ADK shares values with `output_key`, which could be shown. The state of a graph inside the graph. Seeing it with editing off | S each |
| **Memory store and Data → Memory** | All frameworks (LangGraph `AsyncSqliteStore`, ADK `SqliteMemoryService`, Pydantic AI & OpenAI Agents SDK `remember`/`recall`/`forget` tools, CrewAI SQLite storage, plain Python `context.memory`, Deep Agents `MEMORY.md`, and optional `memory: memdock` auto-wiring Memdock `/mcp` + Data → Memory HTTP CRUD across all normal and harness kinds), with search, Add/Edit, delete, Clear all, and `memory` backend selector in Settings | Live end-to-end test with a real model on ADK, CrewAI, Pydantic AI, OpenAI Agents SDK, and Memdock (unit-tested with mock Memdock HTTP server, LangGraph, Python `context.memory`, CrewAI SQLite, and Deep Agents harness) | S |
| **Runs in a sandbox, on the page** | **Settings** of every agent | The forms for a new agent and for one from a folder | S |
| **What a sandbox can reach** | `none` and a list, with a stand-in for the service | Tried with the real Agentry Sandbox. While a new version is installed, an older one that still works has the internet too | S |
| **Pictures in Agentry, tried** | The plugin with a stand-in for the store of the harness | In Agentry itself | S |
| **Runs in a sandbox, tried** | All frameworks, Python functions and a program with a stand-in for the model. The five coding agents install and start; Claude and OpenCode show their models | A finished sign-in inside a sandbox (Claude, Codex, Gemini CLI, Pi). Go. agent-dock on Windows. A service on another computer. MCP tools from a sandbox | S |
| **Using a screen with Cua Driver, tried** | Linux: the desktop of a sandbox | A real screen, macOS and Windows. A model that uses it | S |
| **Pictures from tools** | All kinds, and the helpers for JavaScript and Go | Pi has no MCP, so it gets no tools at all. A LangGraph graph that calls a model without LangChain. CrewAI with `planning`, and with models it does not know can see. Mistral, which takes no message of a person right after a tool. Pictures of tools in the chat and under Runs | S each |
| **Pictures and the screen, tried** | A real desktop with OpenCode and a model that sees. What LangChain, CrewAI, Pydantic AI, Google ADK and the OpenAI Agents SDK send, with a stand-in for the provider or the model | Claude, Codex and Gemini CLI, also that they do not ask about our tools as well. The frameworks with a real model. Windows | S |
| **Objects in and out (`takes`, `returns`)** | LangGraph, CrewAI, functions and programs get the fields. Google ADK, Pydantic AI and the OpenAI Agents SDK get JSON as text | Their own ways for it (`output_schema`, `output_type`), so that the model has to keep to it. Coding agents: a task with fields. | S each |
| **Objects in and out, tried** | LangGraph, CrewAI, a function, JavaScript and Go | Google ADK, Pydantic AI and the OpenAI Agents SDK with a real model | S |
| **What goes in and out of steps** | All frameworks. Functions and programs say it themselves | A tool of an MCP server that a function or a program uses is no step yet. A nested graph that is called inside a node. The keys of programs in other languages are not taken out. | S each |
| **Models and tools in a run** | All frameworks, and Python functions with the packages of OpenAI and Anthropic | Functions that ask a model in another way (LiteLLM, `google-genai`), and programs in other languages. The tools of the OpenAI Agents SDK that OpenAI runs. Model calls in [traces](traces.md) for other tools. Two runs side by side | S each |
| **State of a run** | LangGraph and Google ADK, after each step and at the end | Python functions, flows of CrewAI and graphs of Pydantic AI. The state in **Repair** | S each |
| **Practice runs** | All frameworks and Python functions, on a run, on tests, in **Improve**, on a change that is not saved, and with `dock test --practice` | A tool that waited for a yes. What a tool changes in the state of the agent. Models asked over gRPC or at Bedrock. CrewAI tools inside a Python function. Coding agents and programs in other languages | S each |
| **Files to an agent** | All kinds, on the page, in **Ask**, in tests and tries, with `dock run` and `dock send`, over JSON, A2A and AG-UI | `send_message` of our MCP server, which takes text only. The plugin for Agentry sends pictures only, as Agentry gives a plugin nothing but the names of other files | S each |
| **Files from an agent** | All kinds, also in tests and tries. Claude, Codex, OpenCode and Gemini CLI with a tool | Pi, which uses no MCP servers: only pictures in its reply. In Agentry, files that are no pictures are links. A test checks only words, not files. The code of an agent cannot read a file that another agent gave it | S each |
| **Files in a sandbox** | Copied there and back | They stay there until the sandbox goes, also when the run is removed here | S |
| **Files with real programs and models, tried** | Pictures: the four frameworks, also after a restart, and OpenCode, with the real `deepseek-flash`. PDF: the formats of OpenAI, Anthropic, Gemini and Bedrock, only compared with their descriptions | PDF with a real model. Pictures with Anthropic, OpenAI and Gemini. Claude, Codex, Gemini CLI and Pi with a file, and giving one | S |
| **What a web page gets over AG-UI** | Reply, steps, questions, tokens, chosen fields of the state, also those that the page changes, chosen tools, what the model thinks | Several tools of the page at once. A change of the state without a message. An OpenAPI description. What a model thinks was tried with fake models only, and not with the OpenAI Agents SDK. CrewAI, Pydantic AI and the OpenAI Agents SDK have no fields to show. What a coding agent did, apart from tools of MCP servers | S each |
| **Tools of a web page** | All kinds, one after the other | Several at once in one request. An agent that is asked by another one cannot use the page of the first | S each |
| **Asking other agents** | All kinds, and the helpers for JavaScript and Go | The node on the picture only offers agents that take a text. The chat does not show the steps of the agent that was asked, only its run does | S each |
| **OpenAI Agents SDK** | Hand-overs, tools, questions, pictures, connections, and changing it on the picture | What an agent used as a tool does inside. A tool that failed shows as done, as the SDK only tells the model. Its own MCP servers, tools that run at OpenAI, its sandbox and voice, and a real model: not tried. The version for JavaScript runs as a [program](any-language.md) | S each |
| **Run again from a step** | The five frameworks, on the page and over A2A | Changing the state first and pausing at a step, for others than LangGraph (Google ADK can change its state). Pausing for apps, and inside a graph in a graph. All the runs that came from one, side by side. A step inside a graph, flow or Workflow that is itself a step: all of that one runs again. Tools inside a Workflow of Google ADK. After a sudden stop of the computer: Pydantic AI and the OpenAI Agents SDK, which keep their steps at the end of a run. Python functions, programs and coding agents save no steps. The JSON and AG-UI ways in, app tokens, `dock send`, MCP. With a real model: not tried | M |
| **Examples to begin with** | On the page: prompts for four frameworks, and crews | `dock new` and our MCP server, which begin with a little code, apart from the templates. Coding agents and programs | S |
| **Architectures to choose from** | LangGraph: ReAct (the chat agent), Reflection, Router, Plan-and-execute, Parallel workers, Supervisor and Hand-off | For CrewAI, Google ADK, Pydantic AI and the OpenAI Agents SDK: each needs its own folder and `templates` on its kind, and their chat forms are not listed as ReAct. **Made with** is chosen before the architecture. `dock new` and MCP take the values of the code, not the form's fields. The chat form's **What must be right** and Reflection are much the same | S to M each |
| **Architectures, tried** | With Claude Sonnet as a stand-in, one or two messages each | A real DeepSeek or OpenAI model, on Windows, the same tests on all of them for correct, cost and time. A question to the person inside a step or worker, MCP tools and other agents as tools. The picture offers no tools or model change for their nodes, as the model comes from `chat_model`; Parallel workers shows no tools and has no **New tool**. Hand-off's graph is hard to read, and a wide one is cut off at the edge of the pane |
| **Backup and move** | `dock backup` and `dock restore` | A button on the page. The commands inside the container, where [other steps](docker.md#backup) do it today. From Windows to Linux and back: not tried | S each |
| **Newer code of an agent from elsewhere** | From a Git address: on the page, over HTTP and MCP | An agent from a folder: remember the folder, and compare with it. `dock bring` in the terminal. Files that are not text | S each |
| **What code from elsewhere is, by itself** | LangGraph (also `langgraph.json`), CrewAI, Google ADK, Pydantic AI, OpenAI Agents SDK, functions, JavaScript, Go, Rust. Tried by looking at public repositories, without installing them | Flows of CrewAI. An agent that only exists inside a function with arguments. Packages of Pipenv and conda. Several packages in one repository that need each other | S each |
| **Agents somewhere else (A2A)** | Text, files, questions, Stop, steps, tokens and cost, both versions of A2A | Objects in and out (`takes`, `returns`) as real data. Choosing its model from here. Tools of a web page. gRPC. Sign-in with OAuth. Signed descriptions are not checked. The plugin for Agentry sees it as any other agent, not tried | S each |
| **Asking other agents, tried** | The four frameworks and OpenCode with a real model that decides when to ask, also with a file. A function and JavaScript | Claude, Codex and Gemini CLI. Go was only compiled and tried by hand | S |
| **Unsaved typing on the page** | Files, settings, tests, MCP servers, other agents | The form for a new MCP server while it is filled in | S |
| **AG-UI, tried** | The official client, the sample page and CopilotKit | Other ready-made chats, such as assistant-ui | S |
| **Ways in for apps, on Windows** | Linux | `dock app` and the sample page in PowerShell, on a real computer | S |
| **Steps in Agentry's workflows** | Every kind of agent that loads | Choosing the model of a step, more than one file, choices of a question as a list, questions a web page has to answer. On Windows and with a real model: not tried | S |
| **Tried on a real Windows computer** | None | Sign in (the program opens the browser itself there), **Choose…** with several drives, the width of the chat, installing a coding agent. Part of **Windows, on a real computer** | S |

## Next

### 0. Agents that get better, and more to build with

| Item | Size | Notes |
|---|---|---|
| **Set up that repairs, further** | S | Keep the job over a restart. A Stop while it first installs. More [public agents](public-agents.md), also with a framework that is not known here |
| **Big downloads, further** | S | Show how much is there while they install, and the size of a model from Hugging Face. Agents in a sandbox still install everything at once. Set up fails where a stand-in cannot do what the code asks of it while it loads |
| **Suggest tests, further** | S | Also from past runs, when the person allows that they are read. More than 8. Another limit than $0.25 |
| **Improve, further** | S each | Go on when the page is closed. A limit in tokens and money, not only in rounds. Refuse a round when a test that always passed fails now, even when more pass in all. Hear what goes in and out of the steps, not only the reply. First check with a real Claude, Codex, OpenCode and Gemini CLI how well it goes |
| **Try one node alone, further** | S to M each | LangGraph has it. The other frameworks. A node inside a graph in a graph. A node that is sent values with `Send` and does not say in its code which: begin from a run, or give its state a type. Keeping filled-in values as a test of that node. Tool calls in a message that is typed by hand |
| **More on the picture** | S each | Rename and Duplicate for the other frameworks. LangGraph: a router renamed; parallel work with `Send`; removing a node that a condition written by hand leads to; the question of a router changed in the form and not in its code. A condition whose code returns the names of nodes, without a list of ways |
| **More from the code editor** | S to M each | Suggestions from the installed packages, with a language server such as `ty`, run by the service only while **Code** is open. Comparing with an earlier version. How long a step took, beside its name. Firefox and Safari were not tried |
| **OpenAPI description** | S | Of the routes for apps, checked by a test, with a page on which ready client to use. No SDK of our own until somebody misses it |

### 1. More kinds of agents

| Item | Size | Notes |
|---|---|---|
| **Helper files for more languages** | S each | Rust, Java and C#. They can speak the messages already, see [any-language.md](any-language.md) |
| **Harnesses & Get as CLI in TypeScript (Bun) and other languages** | L | First-class TypeScript/JavaScript harnesses (files, commands, skills, memory, subagents, approvals) packaged as a standalone CLI via Bun (`bun build --compile` or global package) instead of Python/`uv tool` only |
| **More coding agents** | S each | GitHub Copilot, Grok, Kimi, Devin, Cursor, Qwen Code, Goose. Each only after a try that it asks before it acts |

### 2. Run in a sandbox

It is there for every kind of agent, see [sandbox.md](sandbox.md). What is left:

- Stand-ins for the keys in `env`: the real key is added on the way out, only for the addresses it belongs to. A connection has this already. Size **M**.
- Limits for memory and processor for each agent, and an image of one's own, such as one with Go. Size **S**.
- The project of a coding agent: a folder of this computer that is copied there and back. Size **M**.
- The screen of a `desktop` agent, its files and its terminal on our page. Today they are on the page of Agentry Sandbox. Size **M**.

### 3. Tools and connections

| Item | Size | Notes |
|---|---|---|
| **Sign in to MCP servers** | M | For servers that want a sign-in through the browser instead of a token |
| **Agentry's tools and apps** | L | An agent opts in to chosen tools. Agentry keeps the sign-ins and asks for approval as usual |
| **Amazon Bedrock with a key** | S | As a connection. Its address differs for each region, and **Check** needs another request than for the others |
| **More for model connections** | S each | A list of the provider's models, short names such as `fast`, another model when one fails. The base is there, see [model-connections.md](design/model-connections.md) |

## Later

### Easier to build with

| Item | Size | Notes |
|---|---|---|
| **A question with a form** | M | An agent asks for several things at once, such as a date, an amount and a yes, and the chat shows a field for each. Today a question has buttons or a free text, and only the first message of an agent that `takes` an object has a form. The fields are written as in `takes`; AG-UI carries them in `responseSchema`, A2A and JSON need a field for them |
| **[Share](share.md), further** | S each | A QR code. A form for agents that `take` fields. Starting the tunnel from the page. Try a real Cloudflare Tunnel, and Share from a published image. The agent's look: a picture, a greeting, questions to begin with. Closing a page that is open to anyone when its limit is taken away, as the chat does |
| **Packages view** | M | Each agent's packages, their size, updates, and a clean-up of what no agent uses |
| **Restart on change** | S | For people who edit in their own editor |

### Easier to trust

| Item | Size | Notes |
|---|---|---|
| **Totals of all agents** | M | [Runs](admin-page.md#totals) has them for one agent. **Activity** still shows the last 50 messages: each agent has a database of its own, so search, older pages and totals over all need a way to join them |
| **More about runs** | S each | Search in the message of a run after the last 200: it is deleted today, so first decide whether to keep a short part. A click on a bar that shows this day. Dates of your own. The runs as a file for a spreadsheet. A cost for runs from before the price was set |
| **Much more than 100,000 runs** | S | Search reads every reply, about a second for 100,000. SQLite has an index for words, which would need more space |

### Running it for more people

| Item | Size | Notes |
|---|---|---|
| **Several docks** | M | One page connected to this computer and a server |
| **Tokens with more rights** | M | Apps have [tokens](use-from-your-app.md#a-token-for-your-app) for chosen agents. Missing: tokens for people that may read or edit, an end date, a limit of tokens for each app |
| **More limits per agent** | S | Tokens for one message: frameworks that work on several messages in one process do not say which message a request belongs to, so it could only hold for the others. How long it may take to start: today only programs have a limit there |
| **PostgreSQL** | L | Only when one computer is no longer enough |

## Known limits to fix

| Limit | Size | Idea |
|---|---|---|
| A LangGraph node that blocks takes 5 seconds to stop, and ends that agent's other runs | M | Optional process per run, as crews have |
| After Agentry is ended by force, an agent may answer "busy" until its old run is done | S | The plugin waits, or stops the old run, instead of failing |
| When several LangGraph nodes ask at the same time, only the first question is shown. The others come one by one after each answer | S | Show them together. AG-UI wants one answer for each open question |
| Python functions report tokens only with a connection | S | A call in `context`, when somebody needs it |
| Crew replies arrive in one piece | M | Stream the last task when the crew allows it |
| Only a crew made by a function can use the chosen model | S | Say so on the page, or set the model on the members |
| A crew with `memory=True` shares its memory between all conversations | M | A memory folder per conversation |
| Scheduled messages from Agentry arrive with extra text around them | S | The plugin sends only what the person wrote |
| Runs are not counted in Agentry's usage | M | Needs a change in Agentry too |
| On Windows, new packages for an agent wait for its running work, and the message fails after a minute | M | A second environment beside the old one |
| A web app that opens a WebSocket at a fixed address (`/ws`) cannot reach it under `/<agent>/app/` | M | A port of its own for that app |
| A web app of an agent in a sandbox cannot be started | M | Start it in the sandbox and pass on through Agentry Sandbox |
| A cookie that a script of a web app sets itself does not reach its server | S | Pass on cookies that only the browser made, without those of other programs on the host |
| **Needs** does not work for an agent with a fence or in a sandbox | M | Let the fence reach that one port. In a sandbox, start it there |
| All web apps and pages share one address, so they are not kept apart from each other, and a browser can use one Neo4j page at a time | M | As a choice, a name for each: `shop.localhost:8790`, or `*.apps.example.com` on a server. Then one port is enough |
| A local model asks huggingface.co each time an agent starts, so a slow network holds up the first answer | S | `HF_HUB_OFFLINE` once all its models are here |
| OpenCode 2 keeps its sign-ins in `opencode.db`, not in `auth.json`, so behind the fence it has only its free models | S | Until then: an OpenCode agent with `env: [DEEPSEEK_API_KEY]` and `model: deepseek/deepseek-flash`. When its sign-ins go along, it must keep the model that the person chose |
| Data that was loaded does not go along when an agent is published | M | Run `load` on the server, or take the store along |
| How much is in a store is shown for Neo4j and Postgres only | S | Ask Qdrant, Chroma and Milvus too |
| Services under `needs` cannot reach each other, so a page such as Attu cannot see a Milvus beside it | M | One network for each agent, and `{host}` of another service |
| A published agent does not bring its web app | M | Its port in the compose file, and a way to turn it on without the page |
| A web app that only runs inside its own Dockerfile cannot be started | L | Build it and pass on to its port |
| Agents cannot take Kanban cards in Agentry | L | Needs a change in Agentry too |

## Not planned

- **A framework of our own.** agent-dock runs agents made with others.
- **Code from LangGraph's own server** (`langgraph-api`). Its licence does not allow this use.
- **Running unknown code without asking.** Importing never starts an agent by itself.

## Projects with several agents, and files that code writes

Tried on 2026-12-29 with samples of our own: a repository with three graphs in `langgraph.json`, and a notebook with two.

- Pages beside the server (`src/dock/frontend.py`): in a fence; newer code of the pages from Git; tools other than Next.js, Vite and Create React App; two such apps open in one browser. Size **M**.
- A repair gets an overview of the project (`src/dock/overview.py`): agents, web app, connected files, data that is not there. Left: other languages than Python in the list of connected files, one real repair with it measured (cost, right agent). Size **S**.
- The agent that leads the others is found, and another one can be chosen (`src/dock/parts.py`). Left: a team that is led by a class, by code under `if __name__ == "__main__"` or by the last cells of a notebook; steps and a picture for a team that plain Python leads. Size **M**.
- Files that code writes are kept with the run (`src/dock/wrote.py`). Left: those of an agent in a sandbox, those in `/tmp`, and a switch that gives them to everybody. Size **S** each.
- The money limit of a repair is checked while a try runs, but Claude Code says its cost only at the end: a try with a limit of $0.10 cost $0.38. Size **S**.
