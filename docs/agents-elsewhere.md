# Agents that run somewhere else

An agent can already run on another computer: in another agent-dock, on a server of your company, or with another program. When it speaks
[A2A](https://a2a-protocol.org), agent-dock only needs its address. You then use it like your own agents: in the chat, from your apps, and from other agents.

## Add one

1. Choose **New**, then **Somewhere else**.
2. Write its address, and its token if it needs one. Press **Look at it** to see what the agent says about itself.
3. Press **Create**.

For an agent in another agent-dock, the address is that of the service with `/agents/` and the name of the folder: `https://dock.example.com/agents/writer`.
The token can be that service's `DOCK_TOKEN`. Better is a [token for one app](use-from-your-app.md#a-token-for-your-app), which only opens the agents you choose.

In `agent.yaml` it looks like this. `token` is the name of a [key](keys.md), not the token itself:

```yaml
name: Writer
description: Writes poems and letters
framework: a2a
url: https://dock.example.com/agents/writer
token: WRITER_TOKEN
```

## Let other agents ask it

List it like any [other agent](other-agents.md): `agents: [writer]`. So a graph here can ask an agent on another computer.

## What works

| Thing | How it is |
|---|---|
| Replies in pieces, questions, **Stop**, files both ways | Yes. A question can also be answered after a restart |
| Conversations | The other side keeps them. agent-dock knows which one belongs to which |
| Steps, tokens and cost | From another agent-dock. Other programs may only say in words what they do, and those words are shown as steps |
| [Limits](limits.md) | `minutes` always. `tokens` and `money` when the other side tells what it used |
| Code, graph, model, tools, tests and versions | They are on the other side, so there is nothing to show or change here |

## What to know

- What you send goes to that address, with the files.
- The token is sent only to the address you wrote, and only over `https`. On your own computer `http` works too. When the agent's description names
  another address for messages, agent-dock refuses to use the token.
- When the agent gives a file that is at another address, you get the link. agent-dock does not open it.
- It needs A2A 1.0 or 0.3, over JSON-RPC or HTTP+JSON. gRPC does not work.
- Two services that ask each other in a circle do not notice it. Give at least one of them [limits](limits.md).
