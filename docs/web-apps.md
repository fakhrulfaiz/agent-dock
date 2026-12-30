# Web apps of agents

An agent answers through agent-dock: a chat, plain JSON, AG-UI and A2A. Many projects also bring pages or an API of their own. agent-dock can show those too:

```
http://127.0.0.1:8791/<agent>/app/         its pages
http://127.0.0.1:8791/<agent>/app/api/     its API, wherever the code has it
```

Settings lists the pages and the addresses found in the code of Django, FastAPI, Flask, Express, Fastify, Hono and Next.js, each with a link to its line. Nothing runs for that, so an
address that the code puts together while it runs is missing there; it works all the same.

agent-dock also knows how to start Streamlit. The web app gets the same variables as the agent, and its model through the same connection, with the same limits.

When its pages are in another folder of the same repository, such as `frontend` beside `backend`, they come along when you add the agent, and **Bring them** adds them later. They are built at the first start, which takes a few minutes. When their own `Dockerfile` starts them with `dev`, agent-dock does too. Two such apps cannot be open in one browser at the same time.

It is off until you press **Start** under **Settings**, **Web app**. When it is only an API, the card says so and opens the page where the API describes itself, such as `/docs`. **Check it with a coding agent**, below the log, gives the log to your [coding agent](admin-page.md#ask-a-coding-agent), also when the app runs: it says what is wrong and what is harmless, and repairs its copy. How agent-dock starts it: [A web app](agent-yaml.md#a-web-app) in `agent.yaml`.

## Who can open it

- **You**, from the page of agent-dock: the **App** tab, or **Open**. This lasts 12 hours, or until agent-dock stops.
- **An app** with a [token](use-from-your-app.md) for this agent: `Authorization: Bearer dock_app_…`. When the web app uses `Authorization` itself, send `X-Dock-Token` instead.
- **People with a password, or everybody**, when you [share](share.md) its own page.

A sign-in of the web app itself stays as it is, and comes after this one.

## Links and cookies

Relative links work, and so do those that begin with `/`, for pages, files and `fetch`. The app gets the prefix in `X-Forwarded-Prefix`. A WebSocket at a fixed address
such as `/ws` does not work: it has to be relative.

Cookies of the app are kept apart from those of other apps. One that a script sets in the page is not sent to the app.

The app sees requests to `127.0.0.1`, so it needs no change in settings such as `ALLOWED_HOSTS` of Django.

## A page without a server

Ask the coding agent for a page, or write one: `ui/index.html`, with `serve: {folder: ui}` in `agent.yaml`. It talks with its agent at `.dock/invoke` and `.dock/ag-ui`, relative
to the page and without a token. They take the same as [`/invoke` and `/ag-ui`](use-from-your-app.md). It cannot load anything from other sites. Each visitor has their own conversations.

## From other devices

Put a web server with HTTPS in front of the port, at an address of its own, and set `DOCK_WEB_URL` to it. With Tailscale:

```sh
tailscale serve --bg --https=8445 http://127.0.0.1:8791
DOCK_WEB_URL=https://<your computer>.<your network>.ts.net:8445
```
