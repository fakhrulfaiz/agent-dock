# Limits

An agent that nobody watches should not run for ever, or use up your money in a loop. Two limits stop that. There are none until you set them.

Set them on the page, under **Settings**, or in `agent.yaml`:

```yaml
limits: {minutes: 10, tokens: 200000}
```

| Limit | Meaning |
|---|---|
| `minutes` | How long the agent may work on one message. Then it is stopped and the message fails. The time it waits for your answer does not count |
| `tokens` | How many tokens it may use in one day, questions and answers together. A day begins at midnight, on the clock of the computer agent-dock runs on |

To give a limit to every agent that has none of its own, set `DOCK_RUN_MINUTES` and `DOCK_DAY_TOKENS` [where you start agent-dock](settings.md).
In `agent.yaml`, `0` means no limit, also when there is a usual one.

## When the tokens are checked

It depends on who asks the model. **Settings** says which one it is, and how much was used today.

| The agent | What happens |
|---|---|
| has a [connection](keys.md#keep-a-key-away-from-the-agent) | Every request to its model is checked. An agent in a loop is refused at its next request |
| asks its model with its own key: LangGraph, CrewAI, Google ADK, Pydantic AI, and coding agents | Its tokens are known when it has answered. So a message that runs is not stopped, but the next one is refused. A message that fails is not counted |
| is a Python function, or a program that does not say how many tokens it used, without a connection | They cannot be counted, so `tokens` has no effect. `minutes` works |

For an agent that nobody watches, use a connection and both limits.

Three things to know:

- A request that has begun may finish, so an agent can go a little over its limit.
- When a provider does not say how many tokens an answer took, agent-dock counts a guess from its length.
- Tokens are not money. Models have different prices, and a cached token often costs less. Set a limit at your provider too.

What a coding agent uses for **Ask** is counted apart from the agent it changes.

## When agent-dock itself stops

If the computer or agent-dock stops suddenly, the runs it was working on are marked **Failed** in **Runs** and **Activity**: "agent-dock stopped while
this was running". None starts again by itself, because some of its work may already be done. Look at what it did, then press **Run again** if you want it.
