# A harness of your own

Status: done on 2026-12-30 with Deep Agents 0.7.58, see [harness.md](../harness.md) and [tests.md](../tests.md#improve-a-harness). What is left is in the [backlog](../backlog.md).

A harness is the loop of a model and its tools with what long work needs around it: files, commands, skills, memory, subagents, approvals, and a summary when the conversation gets
long. **New agent** gets one beside the graphs. It is built on [Deep Agents](https://docs.langchain.com/oss/python/deepagents.md) (MIT), which runs on LangGraph.

## What the trial showed

| | |
|---|---|
| Works as it is | Loading, answers, conversations, files, skills, memory, subagents. A path outside its folder is refused. Variables that agent.yaml does not name are empty in its commands |
| Fixed | Its approvals came as JSON and no answer worked. They are **Allow** and **Do not allow** now, also inside a subagent; other words are the reason it hears. True for every LangGraph agent with `HumanInTheLoopMiddleware` |
| Several actions at once | One question for all of them |
| Tokens | About 4,800 go with every message: tools 3,000, the rest instructions with one skill and a short memory. `grep`, `task` and `glob` are the longest tools |
| The picture | Showed the inside of the library (`SkillsMiddleware.before_model`), not what a person made |
| The steps of a run | The same names, between the model and its tools |
| The reply | Came whole at the end, not word by word |
| Size | 115 MB of packages, as it brings those of Anthropic and Google |
| `delete` | Is a tool of its own, and asks only when it is listed |

Of these, the steps, the reply and the picture are solved by an adapter and a page of its own. Not tried: a real model, a sandbox, a summary of a long conversation.

## Its parts are files

    agent.yaml          name, model, keys
    harness.yaml        which parts are on, what asks first, the folder it works in
    harness.py          reads the files and calls create_deep_agent; short, and free to change
    instructions.md     the system prompt
    memory/MEMORY.md    what it remembers
    skills/<name>/SKILL.md
    subagents/<name>.md
    tools.py

- Versions, **Use this folder**, `dock export` and the coding agent work on them as on any agent.
- A kind of its own (`deepagents`) with the adapter of LangGraph. Code from elsewhere that calls `create_deep_agent` keeps running as LangGraph, as its parts are where its author put them.
- It works in a folder `work`, or in one that the person chooses. Its instructions, skills and settings are not in there, and its file tools cannot change them. Memory it may write.

## The page

**Harness** takes the place of **Graph**: a picture of the parts that lights up during a run, and a card for each part, with what it adds to every message in tokens, a switch, and its editor. Add, change and remove skills, subagents and
tools there. The steps of a run show the model, its tools and its subagents, and leave out the rest.

## What it may do

- Writing, editing, deleting and commands ask first. Each can be set to **Allow**, **Ask** or **Off**. Commands are **Off** in a new one.
- File tools stay in its folder. A command does not: it can reach all that the person can. So **Allow** for commands needs a fence or a sandbox; without one it is **Ask** at most.
  Windows has no fence yet.

## Steps

1. The starter, its files, the settings above, and the reply word by word. The model can be chosen for each message.
2. The page.
3. Done 2026-12-30. Compare: two versions on the same tests, with passed, cost and time, or the same version with two models. One conversation at a time proves little, so each test can run several times.
4. Done 2026-12-30 (`improving.py`). Improve as [harness2](https://github.com/google-research/harness2) does: one change to how it works and one to what it knows, each on the same tests, then both together. Each
   change names the moment in a run that it is for, and no change is an answer too. The lesson is kept with the agent. It has a limit in money, and a person saves the result.

From harness2 we take the ideas. Its code is for benchmarks, with its own judge and OpenCode or Codex.
