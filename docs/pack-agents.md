# Agents in an image

`dock build` makes one Docker image with agent-dock, the agents you choose, and all their packages. It starts anywhere that runs a container, and downloads nothing when it
starts. To run agent-dock on a server of your own and go on changing agents there, use [Docker Compose](docker.md) instead.

You need [Docker](https://docs.docker.com/engine/install/), and agent-dock from its Git repository.

## Make it

**Publish**, under **⋯** on [the page](admin-page.md#publish) shows these commands for one agent, ready to copy.

First see that each agent loads: `uv run dock check my-agent`. Then:

```sh
uv run dock build my-agent another-agent --tag my-agents
```

The first time takes some minutes. Agents that these [ask](other-agents.md) come along by themselves.

| Option | Meaning |
|---|---|
| `--tag` | The name of the image, such as `my-agents` or `registry.example.com/me/my-agents:1` |
| `--platform linux/amd64` | For a server with another processor than your computer, such as from a Mac with an M chip |
| `--base my-base` | Begin with an image of your own, for tools that an agent needs, such as Go. It has to start with `FROM agent-dock` |

Agents that use Node, and [coding agents](coding-agents.md), get an image with Node, and the coding agent is installed in it. That adds up to 1 GB. Read the licence of a coding
agent before you give such an image to others.

## What is not in it

- **Keys and tokens.** Files such as `.env`, `*.key` and `credentials.json` stay out, and so do files and folders that begin with a dot. The command lists what it left out. A key that is written in the code of an agent
  does go in: put it into `env` in [`agent.yaml`](agent-yaml.md) instead.
- **Conversations and runs** of this computer.
- **The sign-in of a coding agent**, such as your own Claude Code account. Give the agent a key instead.
- An agent that works in a folder of this computer, or that [runs in a sandbox](sandbox.md), is refused.

## Start it

The command prints a line for this, with the names of the keys your agents need:

```sh
export DOCK_TOKEN=$(openssl rand -hex 32)
docker run -d -p 127.0.0.1:8790:8790 -v my-agents:/data -e DOCK_TOKEN -e DEEPSEEK_API_KEY my-agents
```

Conversations are kept in `/data`. The page is at <http://127.0.0.1:8790>, and [your app](use-from-your-app.md) sends messages there. Agents cannot be changed in the image:
change them on your computer, and build it again. Every agent in it speaks [AG-UI](web-page.md), [A2A](use-from-your-app.md#a2a) and [plain JSON](use-from-your-app.md), with nothing to add to its code. All [settings](settings.md) work with `-e`.

## On a service that runs containers

This works with services that take an image, such as Cloud Run, Azure Container Apps, Fly.io or Amazon ECS. Push the image to their registry, and then:

- Give `DOCK_TOKEN` and the keys as secrets of the service, and use HTTPS, which most of them add by themselves.
- The port is the one in `PORT`, when the service sets that, or else 8790. The address for a health check is `/healthz`.
- Run exactly **one** container, not zero and not several. Each has conversations of its own, and a container that is switched off when no request is open stops the work of agents.
- Put a disk at `/data`. Without one, conversations are lost with each new container. It must be a real disk: the databases in it do not work on storage such as S3 or a network folder. Services without such a disk,
  Cloud Run among them, suit agents whose conversations may be forgotten.

For Cloud Run:

```sh
gcloud run deploy my-agents --image REGION-docker.pkg.dev/PROJECT/REPOSITORY/my-agents \
  --min-instances 1 --max-instances 1 --no-cpu-throttling --memory 2Gi --timeout 3600 \
  --set-secrets DOCK_TOKEN=dock-token:latest,DEEPSEEK_API_KEY=deepseek-key:latest
```

Read [Security](security.md#on-a-server) before others can reach it.

## A LangGraph agent on another server

You are not tied to agent-dock. This writes a LangGraph agent into a new folder, for [LangGraph's own server](https://docs.langchain.com/langsmith/local-server) or
[Aegra](https://github.com/aegra/aegra):

```sh
uv run dock export my-agent ~/my-agent
```

The folder has the code, `langgraph.json`, and `.env` with the names of the keys, for you to fill in. The command says what does not work there: `dock_tools`, connections, `takes` and `returns` belong to
agent-dock. So do its addresses: whether the agent speaks AG-UI or A2A there depends on that server. To try it with LangGraph's server, in that folder:

```sh
uvx --python 3.12 --from "langgraph-cli[inmem]" --with-requirements pyproject.toml langgraph dev
```
