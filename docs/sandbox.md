# Run an agent in a sandbox

An agent normally runs as you and can do whatever you can. In a sandbox it has a small computer of its own: it sees its own files
and the keys you list for it, and nothing else of yours. Use it for an agent you did not write, or one that lets a model run commands.

To keep it on this computer, with only its own folder and the sites you allow, see [Run with a fence](fence.md) (Linux).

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

### An agent that uses the screen by itself

With `desktop`, the agent gets tools for its screen: `screen_screenshot`, `screen_click`, `screen_move`, `screen_drag`, `screen_scroll`, `screen_type`,
`screen_key` and `screen_open_app` (`browser`, `terminal`, `files`, `editor`). After each action it gets a new picture of the screen.

- **It needs a model that can see.** See [Pictures](mcp-servers.md#pictures).
- Nobody is asked before these tools, as they only reach the sandbox. But the browser there can use the internet, so do not sign in to an account the agent
  should not use.
- While you have control of the screen on the page of Agentry Sandbox, the tools say so and do nothing.
- The code of a LangGraph agent names its tools: `mcp_tools("screen")`, or choose **screen** under **MCP servers** on the picture. The others get them by themselves.
- An MCP server named `screen` in `agent.yaml` takes their place.

The first message makes the sandbox and installs the agent's packages, which takes from half a minute to a few minutes. After that it is about as
quick as on this computer. Each agent has one sandbox and keeps it.

## What goes there and what stays

| | |
|---|---|
| **The agent's files** | are copied there, and again when they change. Links, `.env` files and installed packages are left out. The originals are never changed |
| **Files of a message** | are copied there. [Files the agent gives](files.md) are copied back |
| **What the agent writes** | stays in the sandbox. See it under **Files** on the page of Agentry Sandbox, in `agent-dock/agent` |
| **Its conversations** | LangGraph agents and coding agents keep them in the sandbox. Deleting the sandbox deletes them |
| **Keys in `env`** | go to the sandbox, as the agent needs them |
| **The key of a [connection](keys.md#keep-a-key-away-from-the-agent)** | stays here. The agent asks its model through agent-dock |
| **[MCP servers](mcp-servers.md)** | agent-dock connects to them itself, as always. A server that is a command still runs on this computer, as you |

## What it can reach

The agent can use the internet, but never this computer or your own network. To allow less, choose it under **Settings**, **It can reach**, or in `agent.yaml`:

```yaml
runs_in: sandbox
network: [api.deepseek.com, "*.github.com"]   # or: none
```

Write only names: `github.com`, `*.github.com` for the names below it, `example.com:8443` for another port than 80 and 443.

- **Its model** has to be in the list, unless the agent has a [connection](keys.md#keep-a-key-away-from-the-agent). With one, even `none` works, as agent-dock asks the model.
- **MCP servers** keep working, as agent-dock connects to them.
- **Its packages** still come from the internet. The sandbox is open while they are installed, and closed before the agent starts. Code that a package runs while it is
  installed can reach the internet, so this does not protect you from a bad package.
- When the sandbox cannot be closed, the agent does not start. A list of addresses needs a sandbox made with Docker; see `docs/places.md` of Agentry Sandbox.
- Without `network`, agent-dock changes nothing, so what you set on the page of Agentry Sandbox stays.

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
| **You already have 5 running sandboxes** | Stop one, or raise the limit under **Limits** on the page of Agentry Sandbox (needs its admin key) |
| **… is not installed in the sandbox** | The sandbox has Python, Node.js and Git. A program in Go or Rust needs its tools, which are not there |
