# MCP servers

An agent can use tools of other programs, such as GitHub, a database or your notes, when they offer them over the
[Model Context Protocol](https://modelcontextprotocol.io) (MCP). This works for every kind of agent.

agent-dock connects to the server, not the agent. So the agent needs no extra package and never gets the token, and you
decide for each tool whether it may be used.

This page is about tools **for** your agents. To let Claude Code, OpenCode or Agentry build your agents, see
[Connect a coding agent](connect-a-coding-agent.md).

## Add a server

On the page, open an agent, then **Settings**, **MCP servers**, **Add server**:

- **At an address**: the address, and the name of the environment variable with the token, if it needs one.
- **A program on this computer**: the command that starts it. It runs as you, so only use programs you trust.
- **Firecrawl**: for searching and reading the web, see [below](#search-and-read-the-web).

agent-dock connects and shows the tools. Each starts as **Off**. Choose **Ask first** or **Allow**, then **Save**.

| | |
|---|---|
| **Off** | The agent does not know the tool |
| **Ask first** | The agent stops and shows you what it wants to do. It goes on after your answer |
| **Allow** | The agent uses it without asking |

"Only reads, says the server" is what the server claims. agent-dock cannot check it.

## In agent.yaml

```yaml
mcp:
  github:
    url: https://api.githubcopilot.com/mcp/
    token: GITHUB_TOKEN              # the name of the variable, never the token
    tools: [search_issues]           # may be used at once
    ask: [create_issue]              # asks you first
  notes:
    command: npx -y @modelcontextprotocol/server-filesystem /home/me/notes
    tools: [read_text_file]
  shop:
    command: [python, shop_server.py]
    env: [SHOP_KEY]                  # variables the program gets
    ask: [order]
```

Set the variables on the page or where you start agent-dock, like [other keys](keys.md). Until they have a value, the page shows
**Needs a key**. Tools that are in neither list are off, also those the server adds later.

A tool is known to the agent by both names together: `github_search_issues`.

## How each kind of agent uses them

| | |
|---|---|
| CrewAI | Every member gets the tools. A task that lists tools of its own keeps to those |
| Google ADK | Every agent with a model gets them |
| Pydantic AI | The agent gets them |
| OpenAI Agents SDK | The agent and all it can hand over to get them |
| Coding agents | The program gets them as an MCP server called `agent-dock`. It may ask you as well, by its own rules |
| Your own program | See [Agents in any language](any-language.md#what-run-can-do) |
| LangGraph | A model gets them where your graph says so, see below |
| Python function | `context.use("github_search_issues", query="login")` returns the answer as text. `context.tools` lists what there is |

In a LangGraph agent, choose **Add** and **Node**, then **Tools for a model**, and tick the server. In code:

```python
from dock_tools import mcp_tools

TOOLS = [my_tool, *mcp_tools("github")]     # mcp_tools() without a name: of all servers
```

`dock_tools` is part of agent-dock and is there when the agent runs in it. It is not a package to install.

## Search and read the web

[Firecrawl](https://www.firecrawl.dev) searches the web and turns pages and documents into text that a model can read. It works for every kind of agent.

Choose **Firecrawl** in **Add server**, connect, and set the tools you want to **Allow**. In `agent.yaml`:

```yaml
mcp:
  firecrawl:
    url: https://mcp.firecrawl.dev/v2/mcp
    tools: [firecrawl_search, firecrawl_scrape]
```

- **Without a key** it is free, with a daily limit, and has three tools: search, read a page, and read a document.
- **With a key** there are more tools and higher limits. Add it under **Keys and accounts**, **Add key**, **Firecrawl**, and write `token: FIRECRAWL_API_KEY`.
  Then connect again and choose the new tools. They use the credits of your account, so keep the large ones on **Ask first**.
- The searches and addresses of your agent go to Firecrawl. It opens the pages from its own computers, so it cannot reach pages in your network.

## Use the screen of this computer

[Cua Driver](https://github.com/trycua/cua/tree/main/libs/cua-driver) is a free program that lets an agent see and use the windows of a real computer: Linux, macOS or
Windows. It is an MCP server, so nothing else is needed:

1. Install it as its page says.
2. Add it under **A program on this computer** with the command `cua-driver mcp`, or in `agent.yaml`:

   ```yaml
   mcp:
     screen:
       command: cua-driver mcp
       tools: [apps]
       ask: [computer, browser]
   ```

**It uses your own screen, with your own programs and sign-ins.** Keep `computer` and `browser` on **Ask first**. For an agent that should work alone, use a
[sandbox with a screen](sandbox.md) instead: there it can only touch what is inside.

- An agent gets the text of a window, which is the buttons and fields that the program describes for screen readers, and a [picture](#pictures) of it.
- Cua Driver reports to its makers how it is used, unless told not to. agent-dock turns that off for the copy it starts.

## Pictures

When a tool answers with a picture, such as a screenshot, the model of the agent sees it. You set up nothing, but the model must be one that can see.

- A model gets the latest 8 pictures with each request. Pictures are not saved with the conversation: after a restart only the words are left.
- PNG, JPEG, GIF and WebP, up to 8 in one answer and about 3.7 MB each.
- A model that is known not to see, such as `deepseek-v4-pro`, is told that there was a picture. For CrewAI, that is every model CrewAI does not list as
  one that can see. If a provider refuses the request because of a picture, choose another model or turn that tool off.
- A Python function and a program get the pictures with `look`, see [Python](python-agents.md) and [any language](any-language.md).

## When it asks

The question shows the tool and exactly what it would get. Answer with a button, or from another app with `Allow once`, `Allow in this
conversation`, `Do not allow`, or plain `yes` and `no`. Anything else brings the question again, and nothing happens until then.

- **Allow in this conversation** lasts until agent-dock restarts.
- After [30 minutes](settings.md) without an answer, or on Stop, the tool is not used and the message fails.
- If agent-dock restarts while a question is open, that message fails too. Send it again.
- After "Do not allow" the agent is told so, and goes on without it.

## Limits

- No sign-in through a browser. A server needs a token, or nothing.
- Only the current way to connect over an address ("Streamable HTTP"), not the older one ("SSE").
- Tools only. What a server offers as "resources" or "prompts" is not used. Sound and other files in an answer are left out.
- A tool gets 5 minutes. It is never tried again by itself, as it may have done its work.
- A token is only sent to an `https://` address, or to this computer.
- What a tool returns can come from strangers and try to talk the agent into something. Keep **Ask first** for tools that send, change or delete.
