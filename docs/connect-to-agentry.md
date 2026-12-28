# Connect to Agentry

Agentry is a chat app for AI agents. A small plugin lets it use the agents in agent-dock, each as if
it were a model. agent-dock works fine without Agentry.

An agent in Agentry can also build and repair agents here. For that, add agent-dock to Agentry as an
[MCP server](connect-a-coding-agent.md).

## What works today

- **Chats.** Replies stream. Steps show as thinking, with the parts inside a step and how long each took; with `shows: reasoning`, also
  what the agent thinks. Stop stops the agent, and a question from the agent
  is answered with your next message.
- **Bots** that answer with your agent.
- **Schedules** that send your agent a message at set times.
- **Agents page.** Each agent with its graph or crew, its prompts, tools and code.
- **Delegation.** Another agent in Agentry can hand a task to yours.

You choose these agents under **Brain** in Agentry's own screens, or set them up with a request to
Agentry's API, as shown below.

**Pictures** you add in Agentry reach an agent that [takes pictures](files.md#what-an-agent-takes). Pictures the agent gives back show in the chat. Other files the agent gives
are named under its reply, with a link to agent-dock where you can download them. Other files you add in Agentry do not reach the agent: Agentry gives a plugin only
their names.

Your agents also do not get Agentry's tools, files or connected apps. They use what is in their own code.

## Set it up

You need a running Agentry server you can change, Node 24 and pnpm.

**1. Build the plugin**, in the agent-dock folder:

```sh
cd plugin
pnpm install --ignore-workspace
pnpm build
```

**2. Add it to Agentry's profile.** Agentry's API runs on DeepSeek Harness, whose command is `dsh`. If
you run the harness from its source folder, go there and write `pnpm dsh` instead. Use the name of
the profile your Agentry runs, here `agents`, and the full path of the plugin folder:

```sh
dsh plugin --profile agents add /path/to/agent-dock/plugin
```

**3. Give Agentry's API the address and the token**, in the environment it starts with:

```sh
AGENT_DOCK_URL=http://127.0.0.1:8790
AGENT_DOCK_TOKEN=the-value-of-DOCK_TOKEN
```

Without both of these the plugin does nothing.

Agentry's Agents page lists your agents and shows the graph or crew of each. Its **Edit in Agent dock**
button opens this service's page. On one computer that works by itself. When people reach the page at
another address, for example through a reverse proxy, set that too:

```sh
AGENT_DOCK_PAGE_URL=https://dock.example.com
```

**4. Restart Agentry's API.** It reads the list of agents at once and looks for new ones every 30
seconds.

## Steps in workflows

Agentry's workflows can run your agents as steps, without the plugin. In Agentry open **Plugins**, **Add-ons**, **Add an add-on**, and give the
address of agent-dock and a key:

- A [token for an app](use-from-your-app.md#a-token-for-your-app) opens only the agents you made it for. Each is a step. This is the key to choose for workflows.
- `DOCK_TOKEN` opens all agents, and gives Agentry's agents the tools that build and repair them.

A step has a field for the message, or one for each thing the agent [takes](agent-yaml.md#json-in-and-out), and one for a file when the agent takes files. It leaves
by one of two ways: **Answered**, or **Asks something** when the agent wants to know something first. Then **Answer an agent** sends the answer, with the `conversation`
that the first step gave. Files an agent gives back come with their name and address, which needs the key.

When you stop the workflow in Agentry, or a step takes longer than its time limit, the agent stops too. What it already did stays done.

An agent is not in the list when it cannot be loaded, or when something it takes has a name with other characters than letters, digits, `_` and `-`.

## Names

In Agentry an agent is `dock/<id>`, and goes in `runs_on`. `model` is then one of the models the agent
offers, for example `"runs_on": "dock/chat", "model": "deepseek-v4-pro"`. Leave `model` out for the
agent's own default. `GET /v1/agents/harnesses` lists your agents, their models and, when one cannot
answer now, why.

## Try it

Set `AGENTRY` to the address of Agentry's API and `AGENTRY_KEY` to your key for it. This starts a chat:

```sh
curl $AGENTRY/v1/agents/sessions \
  -H "Authorization: Bearer $AGENTRY_KEY" \
  -H "OpenAI-Beta: agents=v1" \
  -H "Content-Type: application/json" \
  -d '{"agent": {"name": "Expenses", "runs_on": "dock/approve-expense"}, "input": "Taxi 30 USD"}'
```

Open the chat in Agentry to see the question, and answer it there.

A saved agent, which you can also use in schedules and for delegation. The answer has its `id`:

```sh
curl $AGENTRY/v1/agents \
  -H "Authorization: Bearer $AGENTRY_KEY" \
  -H "OpenAI-Beta: agents=v1" \
  -H "Content-Type: application/json" \
  -d '{"name": "Expenses", "description": "Asks before an expense is approved", "runs_on": "dock/approve-expense"}'
```

A bot, made from that saved agent:

```sh
curl $AGENTRY/v1/bots \
  -H "Authorization: Bearer $AGENTRY_KEY" \
  -H "Content-Type: application/json" \
  -d '{"name": "Expenses bot", "source_agent_id": "THE-AGENT-ID"}'
```

## Good to know

- Everyone who can sign in to that Agentry can use every agent in your agent-dock.
- The agent receives only what people write, not Agentry's own instructions.
- A chat stays with the agent it started with. Start a new chat to use another.
- A scheduled message arrives with a few extra lines around it, in which Agentry says that it comes from a
  schedule. An agent with a model copes with that. One that expects an exact text may not.
- When agent-dock is down, the chat shows "Agent dock is not reachable". No other model answers instead.
- Token counts reach Agentry if your agent reports them.
