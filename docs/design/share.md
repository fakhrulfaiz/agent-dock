# Share an agent

For people who use it: [share.md](../share.md). Code: `share.py` (who, passwords, counting), `chat` in `front.py` (the requests), `web/src/shared` (the page).

| Way | Why or why not |
|---|---|
| **`/<agent>/chat/` on the port of the web apps** | Picked. That port is made for strangers and is another origin than the page of agent-dock. Tunnels that people have already work |
| A web app written into the folder of the agent | Refused. Every agent would have a copy to keep up to date, and code from elsewhere could change who comes in |
| The token of an app in a link | Refused. Whoever has it is one app, so visitors would see each other's conversations |

## Rules

- Who may come is in the state folder, never in `agent.yaml`.
- `hindrance` is asked when the chat is shared and again for each request: without its limit, a chat for anyone is closed.
- A visitor is a random secret in a cookie with our signature. Its key is made anew with a new password or another way in, which signs everybody out. Nothing is kept for it, so it holds after a restart.
- What may be asked is a list (`CHAT_ASKS`), shorter than that for a page of the agent (`ASKED`). `guest` in the scope of a request leaves out the model, the reason of a failure, and large bodies.
- Wrong passwords: 10 in a quarter of an hour from one address, 100 from all. The password is kept as scrypt.
- A message is counted before it is sent, also when it then fails: a failure costs tokens too.
- Its own page is kept beside the chat under `<agent>/app`. Its password gives the same door (`dock_door`) as a ticket, so links, WebSockets and pages at the root need nothing new. Open to all is still `public` in `web-apps.json`.
- All chats and apps of the port share one origin, see [web-app.md](web-app.md).
