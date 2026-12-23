# The core of agent-dock

Status: agreed on 2026-12-22 as the direction. Part 1 is built. The later parts each need a short design of their own first.
For people who build agent-dock. How it works today is in [architecture.md](../architecture.md), and open work is in [backlog.md](../backlog.md).

## The idea

**Any agent, in any language, with one way to talk to it, and you see and control what it does.**
agent-dock works alone, or behind Agentry.

An agent is three separate choices:

| Choice | Question | Examples |
|---|---|---|
| **Kind** | What runs it? | LangGraph, CrewAI, a Python function, a coding agent, your own program, an address |
| **Agent** | What is it? | Name, code or instructions, packages, model, the keys it needs |
| **Place** | Where does it run? | Its own folder, or a [sandbox](sandbox.md) |

Changing the place must not mean changing the agent. A new kind must not mean changing the service.

## Goals

- A new kind is one adapter with its tests. Code outside the adapter never asks which kind it is.
- A kind says what it can do. The page and other clients show only that, and nothing is faked.
- What works today keeps working: agent folders, `agent.yaml`, the HTTP and A2A answers, stored conversations.
- Everything works on Linux and Windows.

## Not goals

- A framework of our own, Kubernetes, companies and org charts.
- A task board or a scheduler. Agentry has both, and other programs can call the service.

## The contract

It is written down in [contract.md](contract.md). The tables here are the reasons for it.

The service starts one process per agent and exchanges one JSON object per line with it: commands on standard input,
events on standard output. This exists today (`process.py` and `worker/_dock_worker.py`). Part 1 writes it down, gives it a
version, and moves everything that depends on the kind behind it.

### What every kind must do

| Command | Answer |
|---|---|
| `load` | `loaded` with `ok`, and `problem` and `where` when it failed |
| `run` | events for this `run`, ending in exactly one of `done`, `interrupt` or `error` |
| `cancel` | `cancelled` with `clean`: whether everything the run started has ended |

When its input closes, the process ends itself. The service also ends the whole process group or job.

### Events of a run

| Event | Fields today |
|---|---|
| `step` | `node`, `id`, `path`, `state: running`. A step a person sees |
| `node` | `id`, `state`, and for an inner step also `node` and `path` |
| `token` | `text`, the next piece of the reply |
| `interrupt` | `question`, `usage` |
| `done` | `reply`, `streamed`, `usage` |
| `error` | `message`, `where` |

### Abilities

`loaded` also carries `abilities`, a list. A missing ability means no.

| Ability | Meaning |
|---|---|
| `stream` | The reply comes in pieces |
| `steps` | It reports steps |
| `ask` | It can stop with a question and continue from that very point |
| `models` | The caller's model has an effect |
| `keeps` | It saves its conversations itself, and they continue after its process has ended |
| `history` | It saves nothing, so the service keeps the conversation and passes it on |
| `shared` | One process serves several runs at once. Without it, each running message has its own process |
| `picture` | It answers `describe` with a graph or a crew |
| `usage` | It reports tokens |

`files`, `approvals` and `branch` come with the parts that need them. Do not add them before.

Whether a kind can be edited on the page, and what a new one starts with, is known without starting a process. That belongs
to the kind's entry in the service, not to `abilities`.

### In the service

One registry replaces the checks on the framework's name that are now in `agents.py`, `process.py`, `starters.py`, the
worker and the page. An entry says: its name for people, how to check its part of `agent.yaml`, the command that starts its
process, extra environment variables, its starters, and a **ready check** that says in one sentence what is missing, such as a
program that is not installed or a sign-in.

`framework:` in `agent.yaml` keeps its name and its values. New kinds are new values.

## The kinds

| Kind | `framework` | Reaches | Picture | Edit |
|---|---|---|---|---|
| LangGraph | `langgraph` | Python | yes | yes |
| CrewAI | `crewai` | Python | yes | yes |
| Google ADK | `adk` | Python | yes | yes |
| Pydantic AI | `pydantic-ai` | Python | yes | yes |
| OpenAI Agents SDK | `openai-agents` | Python | yes | yes |
| Python function | `python` | any Python library | no | yes |
| Coding agent | `acp` | Claude Code, Codex, Gemini CLI, OpenCode, Pi and others that speak the Agent Client Protocol | no | instructions, folder |
| Own program | `program` | any language | when it sends one | yes |
| Agent at an address | `a2a` | anything that runs elsewhere | no | no |

## Parts, in order

### 1. The contract and the Python function (built)

1. Write the contract down in `docs/design/contract.md`, with `"protocol": 1` in `load` and `loaded`.
2. Add `abilities`, and the registry. Move LangGraph and CrewAI onto it with no change a client can see.
   `own_process` becomes the missing ability `shared`. It is needed before a process starts, so the registry knows it too.
3. Shared tests that every kind must pass: load, a broken agent, reply, two conversations, Stop, a crash, a restart of the
   service. Tests for one ability run only for kinds that have it.
4. The kind `python`. `entry: agent:run`, with
   `def run(message, context)`, also `async`. It returns text, or yields text to stream. `context` has `history`, `model`,
   `conversation_id` and `step(name)`. No new dependency: the function's own packages are in its `pyproject.toml`.
   Every running message has a process of its own, up to 4 for one agent, so that Stop always works. Whether a function
   blocks is only known after loading it, which is too late to decide this.
   The service stores these conversations whole, apart from the list of runs, which keeps 200 and shortens messages. The
   function gets the latest 50 exchanges. Messages that failed or were stopped are left out.
   It cannot stop with a question, and has no picture.
5. A starter for it on the page, one example that needs no key, a page in `docs/`, and `agent.yaml` in the docs.

Done when both old kinds and the new one pass the shared tests on Linux and Windows, the plugin's tests pass unchanged, and
no code outside the registry and the adapters names a framework.
The tests run on Windows on GitHub, after a push.

### 2. Coding agents (`acp`, built)

The design is in [coding-agents.md](coding-agents.md).

One adapter for all of them. The agent's own program runs with the person's own sign-in, and agent-dock never reads or stores
it. Each has a working folder. A request for permission becomes a question that continues the exact action after the answer.
Decide in the design: which folder it may use, what happens to permission requests nobody answers, and how the programs are
found on Windows. There is no sandbox yet, so the page must say that such an agent can change files as you.

### 3. Your own program (`program`)

Built: a `command` instead of an `entry`, an optional `build`, helper files for JavaScript and Go, and each message checked as it comes.
The guide is [any-language.md](../any-language.md), and the contract is public with it.

### 4. An agent at an address (`a2a`)

An address and the name of the variable with its token. Its text is untrusted. Addresses inside the own network need an
explicit yes. The token goes only to that address.

### 5. Place: a sandbox

`runs_in: sandbox` is there, see [sandbox.md](sandbox.md). Still to do:
- The agent gets a stand-in for each key. The real one is added on the way out, only for the addresses it belongs to.
- A list of addresses the agent may reach.

### 6. Budgets and run records

- A limit per agent and month: a warning at 80%, new runs refused at 100%. Use under a subscription is shown in tokens and
  never as made-up money. A model without a known price is shown as such.
- A record per run: the message, steps, questions and answers, result, time and cost.

### 7. Going back

Continue a conversation from an earlier step, as a new conversation. First LangGraph, which already saves its state per step.

### 8. Several docks

One page, or Agentry, connected to agent-dock on this computer and on a server.

## Together with Agentry

- Claude Code and Codex stay in Agentry's own list. A coding agent made here shows there as an external agent under its own
  name, such as "Repo helper".
- Agentry reads `GET /agents` and `GET /agents/<id>/inside` through `plugin/`. Fields may be added. The ones that exist keep
  their name and meaning. `AGENTS.md` lists what must not change.

## Where the ideas come from

Ideas only, no code was taken.

- [kagent](https://github.com/kagent-dev/kagent): kind, agent and place kept apart, questions that continue the exact action,
  stand-ins for keys, addresses an agent may reach, branching.
- [OpenHands](https://github.com/OpenHands/OpenHands): one protocol for all coding agents, one page for several servers.
- [Paperclip](https://github.com/paperclipai/paperclip): budgets that stop work, honest numbers for subscriptions, a ready
  check per kind.
- [Mission Control](https://github.com/builderz-labs/mission-control): a record that shows what a run really did.
