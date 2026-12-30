# Harness

A harness is the loop of a model and its tools with what long work needs around it: files, commands, skills, memory, subagents and approvals. It runs on
[Deep Agents](https://docs.langchain.com/oss/python/deepagents.md). Make one with **+**, **Deep Agents**: a prompt, a model, tools, and the folder it works in.

```yaml
name: Helper
framework: deepagents
entry: harness:agent
model: deepseek-flash
env: [DEEPSEEK_API_KEY]
folder: /home/me/papers   # leave it out for the folder work beside its files
```

## Its parts are files

| File | |
|---|---|
| `instructions.md` | The system prompt |
| `memory/MEMORY.md` | What it remembers in every conversation. It can write there |
| `skills/<name>/SKILL.md` | How to do one kind of work. The model sees the name and `description`, and reads the rest when it needs it |
| `subagents/<name>.md` | A helper with a clean conversation of its own. Between the lines of `---`: `description`, and when wanted `tools` (a list of names of `tools.py`) and `model` |
| `tools.py` | Tools in Python, each a function with `@tool` |
| `harness.yaml` | What is on, and what asks first |
| `harness.py` | Puts the parts together. Yours to change |

The tab **Harness** begins with a picture: the model, what it knows on the left and what it can do on the right. The parts light up while it works, and a press on one leads to it
in the list. There is no **Graph**, as the model finds its way itself. Below, the tab shows each part with a switch, its text, and about how many tokens it adds to every message. A new one with nothing in it sends about 4,000.
Switches wait for **Save**, so that a few of them are one [version](admin-page.md#versions), which you can go back to. The agent works with what is saved.
MCP servers from **Settings** work too; their tools are not counted there.

An agent of yours that calls `create_deep_agent` itself runs as a [LangGraph agent](langgraph-agents.md), without this page.

## What it may do

```yaml
may:
  read: allow
  change: ask
  commands: "off"
tools:
  calculator: ask
without: [memory, skills/invoice, subagents/general-purpose]
```

Each takes `allow`, `ask` or `off`. What is off is not sent to the model either.

- Its file tools reach the folder it works in, its memory, and its skills to read. They cannot change its skills, instructions or settings.
- **Commands can reach all that you can.** So without a [fence](fence.md) or a [sandbox](sandbox.md) they ask each time, also when `harness.yaml` says `allow`. Windows has no fence yet.
- Commands get none of the keys in `env`, and no variable that is named like a key, token, secret or password.
- Behind a fence, commands can write in the folder it works in and in `memory` only, so an agent cannot give itself more.
- A subagent asks for the same things as the agent.

What it writes in `work` and `memory` is no part of its [versions](admin-page.md#versions).
