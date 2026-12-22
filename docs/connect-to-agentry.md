# Connect to Agentry

Agentry is a chat app for AI agents. A small plugin lets it use the agents in agent-dock, each as if
it were a model. agent-dock works fine without Agentry.

## What works today

- **Chats.** Replies stream, steps show as thinking, Stop stops the agent, and a question from the agent
  is answered with your next message.
- **Bots** that answer with your agent.
- **Schedules** that send your agent a message at set times.
- **Delegation.** Another agent in Agentry can hand a task to yours.

What is not there yet: choosing one of these agents in Agentry's own screens. For now you set
them up with a request to Agentry's API, as shown below.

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

**4. Restart Agentry's API.** It reads the list of agents at once and looks for new ones every 30
seconds.

## Names

Each agent is a model called `dock/<id>`. To use one of the models the agent offers, write
`dock/<id>@<model>`, for example `dock/chat@deepseek-reasoner`.

## Try it

Set `AGENTRY` to the address of Agentry's API and `AGENTRY_KEY` to your key for it. This starts a chat:

```sh
curl $AGENTRY/v1/agents/sessions \
  -H "Authorization: Bearer $AGENTRY_KEY" \
  -H "OpenAI-Beta: agents=v1" \
  -H "Content-Type: application/json" \
  -d '{"agent": {"name": "Expenses", "model": "dock/approve-expense"}, "input": "Taxi 30 USD"}'
```

Open the chat in Agentry to see the question, and answer it there.

A saved agent, which you can also use in schedules and for delegation. The answer has its `id`:

```sh
curl $AGENTRY/v1/agents \
  -H "Authorization: Bearer $AGENTRY_KEY" \
  -H "OpenAI-Beta: agents=v1" \
  -H "Content-Type: application/json" \
  -d '{"name": "Expenses", "description": "Asks before an expense is approved", "model": "dock/approve-expense"}'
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
- The agent receives only what people write, not Agentry's own instructions. If an existing chat
  switches to your agent, it also gets the earlier conversation as text, up to the last 20,000 characters.
- A scheduled message arrives with a few extra lines around it, in which Agentry says that it comes from a
  schedule. An agent with a model copes with that. One that expects an exact text may not.
- When agent-dock is down, the chat shows "Agent dock is not reachable". No other model answers instead.
- Token counts reach Agentry if your agent reports them.
