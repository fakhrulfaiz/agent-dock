# The check of each answer

For people who build agent-dock. How to use it is in [Check each answer](../check-answers.md).

## What it is

A loop around the agent: answer, look, answer again. `dock.checks` has it, `dock.executor` runs it. An agent of any kind has it, as it only needs a message to go in and a reply to come out.

## Decisions

- **The fields of a test.** `check` is a `Case` without its message, so words, steps, fields and the judge are looked at by the same code as in tests, and there is one thing to learn.
- **The judge comes last.** The other fields cost nothing. It is asked only when they are all right.
- **The whole story each time.** The next round gets the message, the last answer and what is wrong, because not every kind of agent remembers. So it also works for one that keeps nothing.
- **`uses` counts over all rounds**, `avoids` for the answer itself: what was looked up stays known.
- **An answer is not shown before it is checked.** A person who reads an answer that is taken back has already used it. A step **Check** shows that something goes on.
- **It never fails quietly.** Without a right answer the last one comes with what is wrong below it, and `check` in the result says so to a program.
- **It ends.** After `rounds`, when the same answer comes twice, at a limit, or when a request to the model fails.
- **Each round is a request of its own** for tokens, money and time, and all of them belong to one run.
- **A weaker check is shown.** An agent that has to pass its check can be helped by a better agent or by a weaker check. `Helper.check_changed` tells the page when a coding agent did the second.

## Comparing

`trials.Side` has `unchecked` (the same agent without its check) and `agent` (another agent gets this one's tests). `side_by_side` makes a side for each agent, at most ten.
The table has what passed, requests to the model, tokens, cost and time. That is how the [architectures](templates.md) are compared: one set of tests, the same model, and the price beside the result.

## Not here

What is left out is in the [backlog](../backlog.md).
