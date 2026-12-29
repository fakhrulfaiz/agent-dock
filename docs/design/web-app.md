# Web apps of agents

For people who use it: [web-apps.md](../web-apps.md). Code: `front.py` (the port, who comes in, what is passed on), `serving.py` (the process), `web.py` (`serve` in `agent.yaml`).

## Approaches

| Way | Why or why not |
|---|---|
| **A port beside the service, `/<agent>/app/`** | Picked. Another origin than the page of agent-dock, one address for all apps, one more port to open |
| Under the address of agent-dock | Refused. The page keeps its token in the browser, so a script of any app could read it and change agents, which is running code |
| A port for each app | Links always work, but every app needs its own HTTPS address. Kept in the backlog for apps that cannot live under a prefix |

All apps share one origin, so a script of one can ask another that is open in the same browser. The code of agents already runs as the same user, so this gives it
nothing new; the [fence](fence.md) is what separates them, and a fenced agent's app is better opened in a browser profile of its own.

## Rules

- Choices (on, open to all) are in the state folder, not in `agent.yaml`: code from elsewhere must not open itself.
- A ticket opens one app, once, within a minute, and becomes a cookie of that path. Both are random and only their hash is kept, in memory. The log of requests leaves tickets out.
- Browsers send the cookies of a host name to all its ports. So a cookie of an app is stored as `dock.<agent>.<name>` under its path, and only those are passed on, by their own name. One that scripts may
  read exists a second time under its own name, which is never passed on (Django reads `csrftoken` this way).
- The app sees itself at `127.0.0.1:<port>`: `Host`, and `Origin` and `Referer` when they were ours. Those of another site stay, so its own check of forged requests works.
- The page of a service an agent needs is at `/<agent>.<service>.<port>/app/`, with a ticket and a cookie of its own, and never open to all. Neo4j's page also connects to the database from the
  browser, at the root of an address: a second cookie (`dock_direct`, `SameSite=Strict`) says which database that is, and only a page of this port may use it.
- Headers that speak for the whole host name do not leave: HSTS, `Clear-Site-Data`, `Alt-Svc`, `Service-Worker-Allowed`.
- A link such as `/login/` arrives outside the prefix. The `Referer` says which app it came from, and it is sent there with 307, which keeps method and body. Pages are not rewritten: that would be a guess.
- `.dock/` under an app is the same list as for the token of an app (`ASKED`), for this agent only. A write needs the `Origin` of the port. Conversations belong to the cookie.
- Pages that are a program of their own (`frontend.py`) are at the root of the port, as Next.js and others write their own addresses. A cookie (`dock_root`) says which app that is in this browser, so one
  at a time: opening another takes its place. Refused: a prefix, as each tool needs its own change for it, and a port for each app, as every one needs its own HTTPS address.
- At the root the names of cookies carry the agent too. A line at the top of the page (`COOKIES`) does this for cookies that scripts write. Service workers are refused, and nothing is kept by the browser
  unasked, as another app may be at the same address in a minute.
