# Limits

An agent that nobody watches should not run for ever, or use up your money in a loop. Three limits stop that, and two more keep a busy agent in order. There are none until you set them.

Set them on the page, under **Settings**, or in `agent.yaml`:

```yaml
limits: {minutes: 10, tokens: 200000, money: 5, at_once: 2, waiting: 20}
```

| Limit | Meaning |
|---|---|
| `minutes` | How long the agent may work on one message. Then it is stopped and the message fails. The time it waits for your answer does not count |
| `tokens` | How many tokens it may use in one day, questions and answers together. A day begins at midnight, on the clock of the computer agent-dock runs on |
| `money` | How many US dollars it may use in one calendar month. This needs the [price of its model](#prices) |
| `at_once` | How many messages it works on at the same time. More messages wait, first come, first served. Good for a provider that allows few requests at once |
| `waiting` | How many messages may wait for their turn. More are refused at once, so that an app can say so instead of waiting. `0` means none may wait |

Without `at_once`, a LangGraph, Google ADK, Pydantic AI or OpenAI Agents SDK agent takes every message at once. A CrewAI agent, Python function or program takes
[`DOCK_CREW_PROCESSES`](settings.md), and each message has a process of its own, which takes memory. A coding agent always takes one after the other.
While such an agent waits for your answer to a question, its place is taken. The time a message waits for its turn does not count as `minutes`.

To give a limit to every agent that has none of its own, set `DOCK_RUN_MINUTES`, `DOCK_DAY_TOKENS` and `DOCK_MONTH_MONEY` [where you start agent-dock](settings.md).
In `agent.yaml`, `0` means no limit, also when there is a usual one.

From 80% of its tokens or its money on, the page of the agent says so.

## Prices

agent-dock ships with prices for usual models (as of 2026-12-31; DeepSeek is at peak, off-peak is half). Prices change, and a price you set always counts first. Set or change prices under **Keys and accounts**, **Prices**: US dollars for
a million tokens of input, of output, and of input the provider knew already (cached). Models that were used and have no price are listed there.
[Runs](admin-page.md#runs) then shows what each message cost, and what [all of them](admin-page.md#totals) or those of a day did. Messages from before a model had a price have no cost.

One price is enough for all names of a model: `deepseek-flash` is also used for `deepseek/deepseek-flash` and for `deepseek-flash-2026-08-01`.

You can also set them where you start agent-dock, as input/output/cached. A price set on the page comes first:

```sh
DOCK_PRICES="deepseek-flash=0.3/0.5/0.03, my-model=1/2" uv run start.py
```

These are examples, not real prices.

- With a connection and a limit in money, a request to a model without a price is refused. Otherwise the limit could not hold.
- Without a connection, such a model is not counted, and the page of the agent says that the limit has no effect.
- A coding agent that says what a message cost is counted with that, also when you use your own account and pay by the month.

## When tokens and money are checked

It depends on who asks the model. **Settings** says which one it is, and how much was used today.

| The agent | What happens |
|---|---|
| has a [connection](keys.md#keep-a-key-away-from-the-agent) | Every request to its model is checked. An agent in a loop is refused at its next request |
| asks its model with its own key: LangGraph, CrewAI, Google ADK, Pydantic AI, OpenAI Agents SDK, and coding agents | Its tokens are known when it has answered. So a message that runs is not stopped, but the next one is refused. A message that fails is not counted |
| runs [somewhere else](agents-elsewhere.md) | The same, when the other side tells what it used. Another agent-dock does |
| is a Python function, or a program that does not say how many tokens it used, without a connection | They cannot be counted, so `tokens` and `money` have no effect. `minutes` works |

For an agent that nobody watches, use a connection and all three limits.

Three things to know:

- A request that has begun may finish, so an agent can go a little over its limit.
- When a provider does not say how many tokens an answer took, agent-dock counts a guess from its length.
- The money is what agent-dock counted, not the bill. Writing to a cache, pictures and searches can cost extra. Set a limit at your provider too.

A [try and a test](tests.md) count too, and so does the model that judges replies.

With a [check of each answer](check-answers.md) every round counts. At a limit no other round begins, and you get the last answer with what is not right about it.

What a coding agent uses for **Ask** is counted apart from the agent it changes.

## When agent-dock itself stops

If the computer or agent-dock stops suddenly, the runs it was working on are marked **Failed** in **Runs** and **Activity**: "agent-dock stopped while
this was running". None starts again by itself, because some of its work may already be done. Look at what it did, then press **Run again** if you want it. Many agents can also [go on from the step where they ended](run-again.md).
