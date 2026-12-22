# Settings

agent-dock is set up with environment variables. Only `DOCK_TOKEN` is required, and only for
`dock serve`.

| Variable | Default | Meaning |
|---|---|---|
| `DOCK_TOKEN` | none | The password for the page and your apps. At least 32 characters |
| `DOCK_HOST` | `127.0.0.1` | The network address to listen on. The default accepts this computer only |
| `DOCK_PORT` | `8790` | The port |
| `DOCK_AGENTS_DIR` | `./agents` | The folder with your agents |
| `DOCK_STATE_DIR` | `./state` | Where conversations are saved |
| `DOCK_EDIT` | off | `1` lets the page make, change and delete agents. Read [Security](security.md#editing-on-the-page) first |
| `DOCK_IDLE_MINUTES` | `15` | How long an unused agent keeps its process before it is closed. The next message starts it again |
| `DOCK_CREW_PROCESSES` | `4` | How many crews one CrewAI agent runs at once. More messages wait. Each takes memory |

`./agents` and `./state` are in the folder you start agent-dock from.

To keep your agents outside the agent-dock folder:

```sh
export DOCK_AGENTS_DIR=~/my-agents
uv run dock serve
```

## Keys for your agents

Keys such as `DEEPSEEK_API_KEY` are set in the same way, before you start the service. An agent sees
one only if its [`agent.yaml`](agent-yaml.md#environment-variables) lists it. `.env` files are not
read. To load one yourself:

```sh
set -a; source .env; set +a
uv run dock serve
```

Settings are read at the start, so restart the service after a change.

## For Agentry

These two go in the environment of Agentry's API, not of agent-dock. See
[Connect to Agentry](connect-to-agentry.md).

| Variable | Meaning |
|---|---|
| `AGENT_DOCK_URL` | The address of agent-dock, such as `http://127.0.0.1:8790` |
| `AGENT_DOCK_TOKEN` | The value of `DOCK_TOKEN` |
