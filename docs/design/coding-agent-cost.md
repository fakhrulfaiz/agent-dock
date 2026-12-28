# Cost and context of coding agents

Status: built, but not seen in a live run yet. For people who build agent-dock.

**Goal:** a person sees what a run of a coding agent cost, and how full its conversation is. Later, budgets use the same number.

**Not goals** of this step (limits in money and prices came later, see [model-connections.md](model-connections.md)): a price list, costs of other kinds of agents, limits, totals per agent or month.

**It would be a failure if** the page shows an amount the program did not report, or counts the same money twice.

## What a person sees

- Under a reply: `12.3 s · $0.02 · context 34%`, and on a press `1200 tokens in, 300 out`. Each part only when the program reports it.
- **Runs** has a column "Cost" when at least one run has one. A run without one shows `–`.
- Zero is shown as `$0.00`, because it was reported. The guide says that under a subscription it can be zero or an estimate.

## How it works

The Agent Client Protocol has the update `usage_update`: `used` and `size` (tokens in the context) and perhaps `cost` with `amount` and `currency`. The amount is
the total **of the session so far**. OpenCode 2.2.6 sends it at the end of each prompt, in USD. That was read in its program, not seen in a live run.

- A run costs the difference to the last total. The adapter keeps that total beside the session, so it survives a restart.
- A new session starts at zero. For a conversation from before this change the first total only becomes the starting point, and that run shows no cost.
- A total that went down, or another currency, is a new starting point, and that run shows no cost.
- With a question in between, each of the two runs has what was reported during it. OpenCode reports at the end, so the last one has it all.
- Failed and stopped runs keep what was reported.
- Numbers that make no sense are ignored: not a number, negative, not finite, a `size` of zero.

In the contract a new event, `spent`, with `cost` (`amount` and `currency`, for this run so far) and `context` (`used` and `size`), each may be null. Clients get it as
`metadata.spent` at the end of a run, **beside** `metadata.usage` and not in it: the plugin turns every `usage` it gets into token counts, so a cost without tokens would count as zero tokens.
The protocol stays at version 1, as unknown fields are ignored and only our own adapters send it.

## Approaches

| | For | Against |
|---|---|---|
| **Its own event during the run** (chosen) | Failed and stopped runs keep their cost | One more event |
| In `done` and `interrupt` | Nothing new in the contract | Loses the cost of failed and stopped runs |
| A price list and our token counts | Works for every kind | Prices go out of date, and the amount is a guess |
