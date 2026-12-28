# Check each answer before you get it

A model often says that something is done when it is not. With `check`, agent-dock looks at each answer first. An answer that is not right goes back to the agent with the reason, and it tries again.

It works for every kind of agent, because it is around the agent and not in it.

```yaml
check:
  judge: It names a source for each number
  rounds: 3
```

On the page it is under **Settings**, **Check each answer**.

## What it can look at

The fields are those of a [test](tests.md#more-checks), and one of them is enough:

| Field | The answer is right when |
|---|---|
| `has`, `lacks` | it has these words, or none of them |
| `uses`, `avoids` | these steps or tools ran, or did not |
| `returns` | its fields have these values, for an agent that [returns an object](agent-yaml.md#json-in-and-out) |
| `judge` | [a model says](tests.md#let-a-model-judge) that this sentence is true. It is asked only when all else is right, because it costs money |
| `rounds` | the most answers to one message, 2 to 5. Without it 3 |

## What happens

1. The agent answers. You do not see this answer yet, only a step **Check 1**.
2. When it is right, you get it.
3. When not, the agent gets the message again with its answer and what is wrong with it. That is the next round.
4. It ends when an answer is right, after `rounds` answers, when the same wrong answer comes twice, or at a [limit](limits.md) of the agent.

When no answer was right, you get the last one, and below it what is not right. It is never shown as a good one. The answers before it are in the run, at each step **Check**.

An answer that cannot be checked, for example because the judge does not reply, comes with a line that says so.

## Before you turn it on

- **It costs more.** Each round is a whole answer, and with `judge` one more request each time. All of it counts for the [limits](limits.md).
- **Tools can run again.** The agent is told not to do again what is done, such as sending a mail, but a model can forget that. Let such a tool [ask you first](mcp-servers.md).
- **Files are not taken back.** What the agent gave with an answer that was not right still reaches you.
- **An agent with memory remembers** the answers that were not right too.
- **You wait longer**, as no words come before the check is done.
- It does not work for an agent that [takes fields](agent-yaml.md#json-in-and-out).

## Does it help?

Find out with your [tests](tests.md). **Compare** them on the agent and on the agent **without the check of its answers**, or in a terminal:

```sh
uv run dock test my-agent --compare now-unchecked
```

Do not copy your tests into `check`. Say there what is true for every good answer, and let the tests ask for one message each.
When a coding agent changes the check while you **Ask** or **Improve**, the page says so: a weaker check also makes tests pass.

## Check or Reflection?

The [architecture](admin-page.md#architectures) **Reflection** has a critic inside the agent, which you see and change in its code.
`check` is outside, the agent cannot skip it, and it knows more than words: which tools ran, and the fields of the answer.
