# Share an agent

Give other people a chat with one agent, or the page that its code brings. They see nothing else of agent-dock.

Press **Share** above the agent, choose what and who, and press **Share**. The address is shown at the top.

## What to share

| | Its own page | Chat |
|---|---|---|
| Which agents | Those with a [web app](web-apps.md) that has pages, such as Streamlit | Every agent that takes a text |
| Address | `/my-agent/app/` | `/my-agent/chat/` |
| Has to run | Yes. **Share** starts it | No |
| Messages a day | Cannot be counted | For each visitor and for all |

Both can be shared at the same time, each with its own password.

**On its own page, visitors can do everything that page offers.** Look at it first: some let people choose the model or keep files on your computer, and some have one setting for everybody.

## Who can open it

| | Needs | Good for |
|---|---|---|
| **With a password** | 8 letters or more | People you know. Any agent |
| **Anyone** | A [limit](limits.md) in tokens or money | A page on the internet. Not for coding agents or agents that work in a folder of this computer |

A new password signs everybody out. **Stop sharing** closes it at once; a page goes on running for you. Its password holds for 12 hours, or until agent-dock starts again.

The chat of an agent that `takes` [fields](agent-yaml.md#json-in-and-out) cannot be shared yet, as it has only a text.

The limits hold for a page when the agent has a `connection`. A page that asks its model itself is not stopped by them; **Share** says so.

## How much they may send

20 messages a day for each visitor and 200 for all together, until you change it. This is for the chat. A visitor who deletes the cookies of the page counts as a new one, so the
second number is the one that holds. The limits in tokens and money of the agent count as well, for you too.

## The address

Without more, only this computer can open it. There are three ways out. Each one makes the port of the [web apps](web-apps.md) reachable, never agent-dock's own page:

| Way | Works while your computer is off | You need |
|---|---|---|
| [Tailscale](https://tailscale.com) | no | Your devices in your Tailscale network. Only they can open it |
| [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/) | no | A domain that uses Cloudflare's nameservers. You change them where you bought it, such as at GoDaddy; the domain itself stays there |
| A server with [Docker](docker.md) or not, and Caddy | yes | A domain with an A record that has the address of the server |

**Share** shows the commands for each. Then write the address, such as `https://chat.example.com`, under **Your own address**. It is the same for all agents:
`https://chat.example.com/my-agent/chat/`. `DOCK_WEB_URL` does the same [where you start agent-dock](settings.md), and comes first.

Without a domain, `cloudflared tunnel --url http://127.0.0.1:8791` gives an address for a short try. There the reply comes at the end and not as it is written, and the address
changes each time.

## What visitors can and cannot do in the chat

- They have only their own conversations. You see them all under **Runs**, from "Shared chat".
- They answer the questions of the agent. When it asks before it does something, such as a payment, **the visitor approves it**.
- They cannot choose the model, and do not see steps, the state, code, keys or other agents, nor why a message failed.
- They can write anything. Think about what a stranger could talk the agent into: its tools work for them as they do for you.

Use `https` for people elsewhere. Without it, others on the way can read the password and the messages.
