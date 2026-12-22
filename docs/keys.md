# Keys

An agent that asks a model, or uses an [MCP server](mcp-servers.md), needs a key. `agent.yaml` only has its name, such as
`DEEPSEEK_API_KEY`. The key itself is set in one of two places.

## On the page

Open the agent, then **Settings**, **Keys**, **Set**. It works from the next message on, without a restart. The key symbol at the bottom
of the list shows all keys and which agents use them.

- A key belongs to its name. Every agent that lists the name gets it, unless it uses [another key](#different-keys-for-different-agents).
- **Replace** and **Remove** work the same way. Messages that are being answered finish with the key they started with.
- A key set here is used before one with the same name from the terminal.
- It needs [`DOCK_EDIT=1`](settings.md). Without it the page shows the names only.

## Different keys for different agents

One agent can use the key of your work account and another your own. In **Settings**, **Keys**, choose **Another key…** next to the
key, give it a name such as `Work`, and paste it. Other agents can then choose it from the same list. **Shared key** goes back to the
key that all agents get. For a [coding agent](coding-agents.md) you can choose this when you make it.

In `agent.yaml` it is the variable, `=`, and the name of the key it gets:

```yaml
env: [ANTHROPIC_API_KEY=ANTHROPIC_API_KEY_WORK]
```

The agent still finds it as `ANTHROPIC_API_KEY`, so its code stays as it is. For an [MCP server](mcp-servers.md), write the name of the
other key in `token`.

## Where you start agent-dock

As an environment variable, see [Settings](settings.md#keys-for-your-agents). This suits servers that get their keys from another
system. A change needs a restart.

## How they are kept

- Keys from the page are in `.keys.json` in the [state folder](settings.md), encrypted with a key made from `DOCK_TOKEN`. The file alone is of no use.
- With another `DOCK_TOKEN` they cannot be read. The page says so. Set them again, or start with the old token.
- The page, the log and connected programs never get a key back, only whether it is set.
- An agent gets the keys it lists, and its code can do with them what it wants. Whoever can edit agents can therefore get at them.
- On a server, use `https://`, as the key travels from your browser to agent-dock. See [Security](security.md#on-a-server).

`dock run` and `dock check` in a terminal use these keys when `DOCK_TOKEN` is set there.
