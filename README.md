# agent-dock

Runs your own agents (LangGraph or CrewAI) and serves them over A2A 1.0, so Agentry or any
other A2A program can talk to them.

## Run it

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run dock check approve-expense                 # load it, print fields and problems
uv run dock run approve-expense "Taxi 30 USD"     # try it, no server needed
DOCK_TOKEN=$(openssl rand -hex 32) uv run dock serve
```

Run these from the repo folder, or set `DOCK_AGENTS_DIR`.

## Add an agent

A folder `agents/<id>/` (`<id>`: lower case letters, digits, `-`) with `agent.yaml`, your code
and a `pyproject.toml`:

```yaml
name: Invoice checker
description: Reads an invoice and says whether to approve it
framework: langgraph        # or crewai
entry: graph:builder        # module:object, an uncompiled StateGraph
input: topic                # optional: the text field the message goes in
output: summary             # optional: the field shown as the reply
model: deepseek-chat        # optional: the default model
models: [deepseek-chat, deepseek-reasoner]   # optional: the choices
env: [DEEPSEEK_API_KEY]     # the only variables passed on to it
```

- Copy a `pyproject.toml` from `agents/`. A LangGraph agent needs `langgraph` and
  `langgraph-checkpoint-sqlite`, a crew needs `crewai`. Each agent gets its own environment.
  Without a `pyproject.toml` it runs in agent-dock's environment.

### LangGraph

- Input: a graph with `messages` gets user messages and keeps its history. Otherwise the text
  goes into the one text field, or the field `input` names.
- Reply: the field `output` names, else the last assistant message, else the only text field.
- The chosen model is `config["configurable"]["model"]`.
- `interrupt("question")` asks the person. Their next message is the answer. As usual in
  LangGraph, the node runs again from its start, so do side effects after the `interrupt`.
- The reply streams only from a node whose one edge goes to `END` (and no node has two plain
  edges out). Otherwise it arrives at the end. Inside that node, tag any model call that is not
  the reply with `nostream`.
- Prefer `async` nodes. Stop can cancel them. Blocking code that will not stop gets the agent's
  process killed after 5 seconds, which also ends that agent's other running conversations.

### CrewAI

See `agents/research-crew`. `entry` is a `Crew`, or a function that returns a new one:

```python
def build(model: str | None) -> Crew: ...   # model: the chosen one; leave it out if not needed
```

- Only a function can use the chosen model. A `Crew` object is copied for each message.
- Input: the message fills the crew's one `{placeholder}`, or the one `input` names.
- Reply: the last task's output, sent when the crew is done. `output` is not used. Each task that
  starts shows as a step with its agent's role.
- A crew has no history. Each message is a new run and does not see earlier ones.
- Each running crew has a process to itself, up to `DOCK_CREW_PROCESSES` per agent; more messages
  wait. Stop kills that process at once, and other conversations go on.
- `human_input=True` is refused, because there is no terminal to answer in.
- CrewAI's telemetry, tracing, version check and `.env` loading are off, also when the code sets
  `tracing=True`. Tools you add can still use the network.
- CrewAI's files go to `<state>/<id>.crewai`. With `memory=True` the crew remembers across all
  conversations, and CrewAI's default for that needs an OpenAI key.

### Starting and stopping

An agent's process starts on its first message and stops after 15 idle minutes. After you change
code, restart the service (or wait for the idle stop).

## Environment variables

| Variable | Default | |
|---|---|---|
| `DOCK_TOKEN` | none | required for `serve`, 32 characters or more |
| `DOCK_HOST` / `DOCK_PORT` | `127.0.0.1` / `8790` | where it listens |
| `DOCK_AGENTS_DIR` | `./agents` | agent folders |
| `DOCK_STATE_DIR` | `./state` | conversations, tasks (SQLite) and CrewAI's files |
| `DOCK_CREW_PROCESSES` | `4` | crews one agent runs at once |
| `DOCK_IDLE_MINUTES` | `15` | idle time before an agent's process stops |

Plus the keys your agents list in `env`, for example `DEEPSEEK_API_KEY`. `.env` files are not read.

## HTTP

Every route except `GET /healthz` and `GET /` needs `Authorization: Bearer <DOCK_TOKEN>`.

- `GET /`: the admin page. Sign in with the token.
- `GET /runs`, `GET /errors`: what runs now, and the last 50 errors since the start.
- `GET /agents`: id, name, description, framework, state (`ready`, `needs_key`, `failed`),
  problem, model, models. A problem in its code shows once the agent has been loaded (by a
  message or `dock check`).
- `POST /agents/<id>/a2a`: A2A 1.0 JSON-RPC (`SendMessage`, `SendStreamingMessage`, `GetTask`,
  `CancelTask`). Send the header `A2A-Version: 1.0`.
- `GET /agents/<id>/.well-known/agent-card.json`
- `GET /agents/<id>/contexts/<contextId>`: `{"known": bool, "waiting": bool}`

You choose the `contextId`. Optional message metadata:

- `model`: one of the agent's `models`.
- `messages`: `[{"id", "text"}]`, oldest first. Ids already accepted are not run again.
- `history`: earlier conversation as text, used only when the context is new (not by crews).

A dropped connection does not stop a run; only `CancelTask` does. One run at a time per
conversation. A message sent while the earlier run is being stopped waits for that.

## Security

- Agents are your own trusted code. They run as your user, with no sandbox. Do not add an agent
  you have not read.
- An agent's process gets only basic variables (PATH, HOME, locale) and those in its `env`,
  never `DOCK_TOKEN`. This avoids accidents; it is not a wall against hostile code.
- Keep it on loopback or a private network. It has no TLS. Anyone with the token can use every
  agent and every conversation.

## Agentry plugin (`plugin/`)

A DeepSeek Harness plugin that makes each agent a model of provider `dock` (`dock/<id>`,
`dock/<id>@<model>`). It does nothing unless `AGENT_DOCK_URL` and `AGENT_DOCK_TOKEN` are set in the
API's environment.

```sh
cd plugin && pnpm install --ignore-workspace && pnpm build
ln -s "$PWD" ~/.dsh/profiles/agents/node_modules/@agentry/agent-dock
```

Then add `"@agentry/agent-dock"` after `"@agentry/api"` in `dsh.profile.bundles` of
`~/.dsh/profiles/agents/package.json` and restart the API.

Agents are shared by every owner of the Agentry server.

## Tests

```sh
uv run pytest
cd plugin && pnpm test    # needs the `uv sync` above
```
