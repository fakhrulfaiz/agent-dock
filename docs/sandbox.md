# Run an agent in a sandbox

An agent normally runs as you and can do whatever you can. In a sandbox it has a small computer of its own: it sees its own files
and the keys you list for it, and nothing else of yours. Use it for an agent you did not write, or one that lets a model run commands.

The sandboxes come from **Agentry Sandbox**, a separate service. It can run on this computer or on another one.

## Set it up once

1. Start Agentry Sandbox. In its folder:

   ```sh
   pnpm install
   pnpm standalone
   ```

   It needs Node.js 24, pnpm and Docker.
2. Its key is `key` in `~/.agentry-sandbox/keys.json`. Set it as `AGENTRY_SANDBOX_KEY` under **Keys** on the page of agent-dock.
3. If the service is not at `http://127.0.0.1:3090`, start agent-dock with its address:

   ```sh
   export DOCK_SANDBOX_URL=https://sandbox.example.com
   ```

## Put an agent there

Under **Settings**, choose **A sandbox** for **Runs in**. In `agent.yaml` that is:

```yaml
runs_in: sandbox
```

| `runs_in` | The agent runs |
|---|---|
| left out | on this computer, as you |
| `sandbox` | in a sandbox with Python, Node.js and Git |
| `desktop` | in a sandbox that also has a screen and a browser. You can watch it on the page of Agentry Sandbox, and take control |

The first message makes the sandbox and installs the agent's packages, which takes from half a minute to a few minutes. After that it is about as
quick as on this computer. Each agent has one sandbox and keeps it.

## What goes there and what stays

| | |
|---|---|
| **The agent's files** | are copied there, and again when they change. Links, `.env` files and installed packages are left out. The originals are never changed |
| **What the agent writes** | stays in the sandbox. See it under **Files** on the page of Agentry Sandbox, in `agent-dock/agent` |
| **Its conversations** | LangGraph agents and coding agents keep them in the sandbox. Deleting the sandbox deletes them |
| **Keys in `env`** | go to the sandbox, as the agent needs them |
| **The key of a [connection](keys.md#keep-a-key-away-from-the-agent)** | stays here. The agent asks its model through agent-dock |
| **[MCP servers](mcp-servers.md)** | agent-dock connects to them itself, as always. A server that is a command still runs on this computer, as you |

The agent can use the internet, but it cannot reach this computer or your own network.

## Coding agents

agent-dock installs the program in the sandbox. Your sign-in and your settings do not go there, so give it a key, or sign in once inside:
the message on the page has the command for its **Terminal** on the page of Agentry Sandbox.

It works in its own folder, `agent-dock/work`. `folder` and `account` are not used. To work on a project, let it clone the repository.

## When the agent is deleted

The sandbox stays, as a deleted agent can come back from the trash. Delete it on the page of Agentry Sandbox. Sandboxes that nobody uses are stopped
by themselves, and start again with the next message.

## Problems

| Message | What to do |
|---|---|
| **needs AGENTRY_SANDBOX_KEY** | Set it under **Keys** |
| **The sandbox service at … does not answer** | Start Agentry Sandbox, or correct `DOCK_SANDBOX_URL` |
| **The sandbox service does not accept AGENTRY_SANDBOX_KEY** | It is the key of another service, or an old one |
| **You already have 5 running sandboxes** | Stop one, or raise the limit on `/admin` of Agentry Sandbox |
| **… is not installed in the sandbox** | The sandbox has Python, Node.js and Git. A program in Go or Rust needs its tools, which are not there |
