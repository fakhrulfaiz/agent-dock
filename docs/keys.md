# Keys

An agent that asks a model, or uses an [MCP server](mcp-servers.md), needs a key. `agent.yaml` only has its name, such as
`DEEPSEEK_API_KEY`. The key itself is set in one of two places.

## On the page

Open the agent, then **Settings**. Fill in the value under **Environment variables**, for this agent. **Keys and accounts** has the keys of all agents. It works from the next message on, without a restart.

**Keys and accounts**, below the list of agents, has the keys for all agents, and below them one line for each agent, those that miss a key first. Open a line to
see and change its keys. Search finds agents and names of keys; **Missing** shows only the agents that need one.


- **Add key** saves a key before an agent needs it. Choose DeepSeek, OpenAI, Anthropic, Gemini, Firecrawl or something else, and paste the key. When you
  already have one for that provider, give the new one a word at the end, such as `DEEPSEEK_API_KEY_WORK`.
- **Check** asks the provider whether it accepts the key. It only asks for the list of models (Firecrawl: for your credits), so it costs nothing. It is there for keys whose
  name starts like the usual one of these five providers.
- **Coding agents** shows which [coding agents](coding-agents.md) are installed and signed in. Open one to install it or to sign in.

Good to know:

- A key belongs to its name. Every agent that lists the name gets it, unless it uses [another key](#different-keys-for-different-agents).
- **Replace** and **Remove** work the same way. Messages that are being answered finish with the key they started with.
- A key set here is used before one with the same name from the terminal.
- It needs [`DOCK_EDIT=1`](settings.md). Without it the page shows the names only.

## A value for one agent

In **Settings** of an agent, **Environment variables** sets the value of each name in `env`, for that agent only: another agent that lists the same name does not get it. It counts before a shared value
of the same name. It goes when the agent is deleted. Values for one agent do not reach its MCP servers, connection or judge.

## The same key for several agents

The key button beside a variable shows the keys that are saved already: those with the same name first, then those of all agents and of each agent. The one you choose stays connected: when you
change it, every agent that uses it gets the new one. Type a value to give the agent its own again. When the agent it came from is deleted, the others keep it.

A variable that is written into pages, such as `NEXT_PUBLIC_SUPABASE_URL`, can only use a key of the same name, as everybody who opens the pages can read it.

## Different keys for different agents

What you type under an agent is for that agent only, also the key of a provider such as OpenAI. **Add key** on the page **Keys and accounts** saves one for all agents. An agent uses its own first.

A connection, an MCP server or a judge takes shared keys only. In **Settings**, **Keys**, choose **Another key…** and give it a name such as `Work`. Other agents can then choose it from the same
list. **Shared key** goes back to the key that all agents get. For a [coding agent](coding-agents.md) you can choose this when you make it.

In `agent.yaml` it is the variable, `=`, and the name of the key it gets:

```yaml
env: [ANTHROPIC_API_KEY=ANTHROPIC_API_KEY_WORK]
```

The agent still finds it as `ANTHROPIC_API_KEY`, so its code stays as it is. For an [MCP server](mcp-servers.md), write the name of the
other key in `token`.

## Keep a key away from the agent

With a **connection** the agent never gets the key. It asks agent-dock, and agent-dock adds the key and passes the request on:

```
agent  ->  agent-dock on this computer  ->  DeepSeek, OpenAI or Gemini
```

In **Settings**, choose the provider under **Connection**, then **Save**. In `agent.yaml` it stands in the place of the key in `env`:

```yaml
connection: deepseek
```

| Connection | Key | Another address |
|---|---|---|
| `deepseek` | `DEEPSEEK_API_KEY` | `DOCK_DEEPSEEK_URL` |
| `openai` | `OPENAI_API_KEY` | `DOCK_OPENAI_URL`, also for other services that speak the same protocol |
| `gemini` | `GOOGLE_API_KEY` | `DOCK_GEMINI_URL` |

- The code usually stays as it is: agent-dock sets the variables in which LangChain, CrewAI, Pydantic AI, Google ADK and the `openai` package look
  for the address. Code that names the address itself has to read it from `DEEPSEEK_BASE_URL`, `OPENAI_BASE_URL` or `GOOGLE_GEMINI_BASE_URL`.
- The tokens of a [Python function](python-agents.md) or a [program](any-language.md) are counted. When a request does not tell its tokens, the
  message shows none. LangGraph, CrewAI, Google ADK and Pydantic AI count their own, as before.
- Requests go through agent-dock to the provider, and nowhere else. What the agent asks and what the model answers is not saved.
- An agent has one connection. For a second provider, list its key in `env`.
- [Coding agents](coding-agents.md) cannot have one. They use their own sign-in, or a key in `env`.
- This keeps a key from getting out by mistake. It is no protection from code that is out to do harm, see [Security](security.md#keys).

## Use another model

An agent whose code asks Gemini can be answered by DeepSeek, without a change of its code. When a key is missing, press **Use another model** beside it, or choose one in
**Settings** under **Model that answers**. In `agent.yaml`:

```yaml
swap: deepseek/deepseek-chat                    # answers for every model in the code
models: [deepseek/deepseek-reasoner, openai/gpt-5.6-luna]   # what a chat may choose besides
```

or one for each model that the code names; the others stay as they are, unless `"*"` says what answers for the rest:

```yaml
swap:
  gemini-2.5-pro: openai/gpt-5.6-luna
  gemini-2.5-flash: deepseek/deepseek-chat
```

**Settings** shows a line for each model that the agent has asked, once there are two. The agent never gets a key. **Default model** under **Keys and accounts** is what is
offered first; agent-dock never changes a model by itself.

| Provider | Key | Another address |
|---|---|---|
| `deepseek`, `openai`, `gemini` | as above | as above |
| `anthropic` | `ANTHROPIC_API_KEY` | `DOCK_ANTHROPIC_URL` |
| `groq` | `GROQ_API_KEY` | `DOCK_GROQ_URL` |
| `openrouter` | `OPENROUTER_API_KEY` | `DOCK_OPENROUTER_URL` |
| `ollama` | none | `DOCK_OLLAMA_URL`, usually `http://127.0.0.1:11434/v1` |

- **LiteLLM.** Gemini, Anthropic and the newer API of OpenAI are asked in forms of their own. When the other provider does not know that form, LiteLLM translates. It is installed when an
  agent needs it first (about 300 MB), runs beside agent-dock, never has a key, and ends after 15 minutes without a question.
- **Tools of one provider**, such as Google Search, are left out, and the chat says so. The agent's own tools work.
- **Embeddings** are not replaced. An agent that searches in documents still needs the key for those, and the chat says which.
- **An address in the code itself** goes past agent-dock. The chat says so, and the code has to be changed.
- Another model may answer worse, or not keep to a structured output. [Tests](tests.md) show whether it does.

## Where you start agent-dock

As an environment variable, see [Settings](settings.md#keys-for-your-agents). This suits servers that get their keys from another
system. A change needs a restart.

## How they are kept

- Keys from the page are in `.keys.json` in the [state folder](settings.md), encrypted with a key made from `DOCK_TOKEN`. The file alone is of no use.
- With another `DOCK_TOKEN` they cannot be read. The page says so. Set them again, or start with the old token.
- The page, the log and connected programs never get a key back, only whether it is set.
- An agent gets the keys it lists in `env`, and its code can do with them what it wants. Whoever can edit agents can therefore get at them.
- On a server, use `https://`, as the key travels from your browser to agent-dock. See [Security](security.md#on-a-server).

`dock run` and `dock check` in a terminal use these keys when `DOCK_TOKEN` is set there.
