# Security

## Agents are your own code

agent-dock runs agents as you, unless you give them a [fence](fence.md) or put them in a [sandbox](sandbox.md). Without one, an
agent can read your files, use the network and run programs, just like any Python script you start yourself. With a fence
(Linux) it runs on this computer but writes only its own folder, does not see your home folder, and reaches only the sites you
list or allow. [What it does not protect](fence.md#what-it-does-not-protect).

Only add agents you wrote or have read, and be careful with agents that let a model run commands or
code: what people write to the agent then decides what runs.

[Coding agents](coding-agents.md) do exactly that. They ask before they change files or run commands, except Pi, which never asks.
Everyone who has the token can write to them and answer their questions. A file or web page the agent reads can also try to talk it
into something, so read what it asks.

## Keys

An agent gets only the environment variables its `agent.yaml` lists, plus basic ones such as `PATH` and
`HOME`, and on Windows `USERPROFILE` and `APPDATA`. It never gets the token of agent-dock. This prevents mistakes, such as a key ending up in the
wrong agent. Keys set on the page are [saved encrypted](keys.md#how-they-are-kept). It does not stop code that is out to do harm, which could read the same files you can.

With a [connection](keys.md#keep-a-key-away-from-the-agent) an agent does not even get the key of its model. It gets a token that works only on this computer and
only while its process lives. Its requests then pass through agent-dock, which saves nothing of them but the number of tokens.

## Files

- An agent can give people only files from its own folder and the temporary folder. Links that lead out, `.env` files and names of keys and databases are refused.
- A [file](files.md) is always sent to be saved, never opened by the browser as a page. The page shows pictures only when their content is PNG, JPEG, GIF or WebP.
- Files are in the `state` folder, not encrypted, as long as the run they belong to.
- What is in a file can try to talk a model into something, just like a message can.

## Editing on the page

Without `DOCK_EDIT=1`, the page and its API can read an agent's files but not change them.

With it, everyone who has the token can write code that then runs as you. That is as much power as a
terminal on this computer. Use it on your own computer. On a server, leave it off, unless only you have the
token.

What still holds when it is on:

- With editing on, the page can list the names of the folders of this computer, so that you can choose one. It shows no files outside the agents.
- Only text files inside an agent's own folder can be read or written. Links out of the folder,
  `.env` files, keys and databases are refused.
- On Windows, junctions, drive and network paths, device names such as `NUL`, streams (`a.py:x`), short names
  (`SECRET~1`) and other spellings (`.ENV`, `.env.`) are refused too.
- Another website open in your browser cannot make changes for you.
- Values of environment variables are never shown, only whether they are set.
- A deleted agent or file goes to `trash` in the state folder. Empty it yourself, or set [`DOCK_TRASH_DAYS`](settings.md#old-conversations-and-the-trash).

Opening an agent on the page loads its code, just like `dock check` does.

### What is weaker on Windows

- On Linux each folder is opened from the one above it, so a link never gets a chance. On Windows agent-dock holds
  each folder open so that it cannot be renamed, then compares the real path of what it opened. That refuses the
  same things, but if an empty folder is turned into a link at the very moment of saving, an empty temporary file can
  appear at the other end. No content is written there.
- A hard link to a file elsewhere counts as a file of the agent, on Linux too.
- The `state` folder gives access to you, the system and the administrators of the computer.
- Saving needs a moment in which no other program has the file open. Otherwise it is refused and nothing changes.
- A copy of an agent leaves out links.

## Web apps of agents

The [web app of an agent](web-apps.md) is code like the agent itself. Its pages are on another port, so for a browser they are another site: they cannot read
the page of agent-dock, its token or your agents. You come in from the page of agent-dock; anybody else needs the token of an app. **Anyone with the address can use it** removes that check, and
what they ask can cost money: set [limits](limits.md) first. The app gets only its own cookies, and none of the tokens that let somebody in.

## Databases of agents

What an agent [needs](needs.md) runs in Docker when you press **Start**, never before. `agent.yaml` can name an image and settings for inside it, and cannot ask for a folder of your computer or more rights.
It listens on `127.0.0.1` only. Its password is made up here and kept with your keys, encrypted. The image itself is somebody's program: look at its name before you start it.

## MCP servers

agent-dock connects to the [MCP servers](mcp-servers.md) of an agent and keeps the token to itself. The agent can only use the tools you turned on, and
those under **Ask first** only after your yes. Everyone who has the token of agent-dock can give that yes.

A server given as a command is a program that runs as you, without a sandbox, with the variables you list for it. For a
[fenced](fence.md) agent it runs inside the fence.

## Asking a coding agent

**Ask** gives a coding agent a copy of the agent's files, without keys and `.env`. The program sends what it reads to its own model service, under your
account. It starts in the copy, and only OpenCode gets a fence from agent-dock: a command of the others that runs can do whatever you can, unless the program's own
sandbox holds it.

With **Decides itself**, which is the usual, not every command is asked. Claude and Codex judge actions with a model of their own, which can be wrong.
OpenCode works behind [a fence](fence.md) on Linux with `bwrap`: it runs every command, but can write only the copy, a scratch folder and a home of its own, does not see
your files or the keys of agent-dock, and reaches only the sites of its models, packages, documentation and GitHub. Its own sign-in is in there with it. Without a fence,
and for Gemini CLI, agent-dock allows only reading and a few simple commands in the copy. Choose **Asks me** to see every command, and do so
for code from somebody you do not trust: a file or a web page can try to talk the coding agent into something.

**Repair with …** asks the coding agent, and then loads its copy to see whether that worked. So code that the coding agent wrote runs,
with the keys of the agent and behind a fence only when `agent.yaml` of the copy asks for one, before you have looked at the changes. The agent itself changes only
when you press **Save**. For code that you do not trust, use **Ask** instead, where you read the changes first.

## Other programs

Everything that has the token can use the [MCP address](connect-a-coding-agent.md) `/mcp`. It can do no more than the page. With `DOCK_EDIT=1` that includes
writing code that runs as you, and copying a folder of this computer into an agent. Give the token only to programs you trust, and
remember that a coding agent may read texts from others that try to talk it into something.

## The token

Everyone with the token can use every agent, read its files and past runs, see what is running, stop it and continue any
conversation whose id they know. There are no separate users.

- Make it long and random: `openssl rand -hex 32`, or on both Linux and Windows
  `uv run python -c "import secrets; print(secrets.token_hex(32))"`.
- Do not give it to your apps. Give each one a [token of its own](use-from-your-app.md#a-token-for-your-app).
- Put neither in a web page or an app you give to others. Let your own server make the calls.
- To change it, restart the service with a new one.

These work without it: the page itself (`/` and `/page/`), which contains no data, and `/healthz`.

### Shared chats

A [shared chat](share.md) needs no token. It opens only talking to that agent, and each visitor has only their own conversations. Questions of the agent, also those before it does something,
are answered by the visitor.

### Tokens of apps

A token of an app opens only talking to the agents chosen for it: sending messages, stopping, and results of conversations the app began. It opens no code, runs, keys or settings, and only the files of its own conversations.
agent-dock keeps only a fingerprint of it, so it cannot be shown again. It can be switched off at any time.

- Whoever has it can make these agents work, which can cost money. Give such agents [limits](limits.md).
- An app sees the conversations of all its own people. Your app has to keep them apart.
- The agent still can do whatever its code can do. Think about what a stranger could talk it into before you let strangers write to it.

## This computer only, by default

agent-dock listens on `127.0.0.1`, so other computers cannot reach it.

## On a server

[Docker](docker.md) is the easiest way: agents then cannot reach the rest of the server.

agent-dock speaks plain HTTP. If you open it to a network, the token and all messages can be read on
the way. Leave `DOCK_HOST` as it is and put a web server with HTTPS in front, on the same machine. With
[Caddy](https://caddyserver.com), this is the whole configuration:

```
agents.example.com {
	reverse_proxy 127.0.0.1:8790
}
```

For the [web apps of agents](web-apps.md), give their port an address of its own as well, never a path under this one.

With another web server, switch off buffering for this site, or replies arrive in one piece, and pass on
the `Host` and `X-Forwarded-Proto` headers. Run agent-dock as a user of its own that has no access to
anything else on the server.

## What is sent where

- agent-dock itself sends nothing anywhere by itself. It has no usage tracking.
- When you or a connected program look something up, agent-dock reads pages of the framework's official documentation. The site sees the
  address of the page, not your words. With `DOCK_CONTEXT7=1`, Context7 receives the questions that are asked with it.
- Finished runs go to [another tool for traces](traces.md) only when `DOCK_TRACES_URL` is set, and what people wrote only with `DOCK_TRACES_TEXT=1`.
- An agent that [runs somewhere else](agents-elsewhere.md) gets your messages and files at its address. Its token goes to no other address.
- **A Git address** under **New** is opened when you press **Look at it**, by the Git of this computer with the sign-in it has there. Nothing in it is installed or run before you press
  **Set up** on the page of the new agent. After that the code runs as you, like any other agent.
- **Check** beside a key sends that key to its own provider, to ask whether it is accepted. This happens only when you press it.
- An MCP server gets what the agent passes to its tools. agent-dock connects to it when the agent works or you open its settings.
- A [check of each answer](check-answers.md) with `judge` does the same for every message that people send: the message, the reply and your sentence go to the provider of the judge.
- A test with [`judge`](tests.md#let-a-model-judge) sends its message, the reply and the sentence of the test to the provider of the judge. That is the agent's `connection`, or the one you name in
  `agent.yaml`. Only tests in which somebody wrote `judge` do this. agent-dock keeps nothing of it but the number of tokens, and the answer until the next try.
- [What goes in and out of steps, models and tools](agent-yaml.md#what-goes-in-and-out-of-steps) is kept for 14 days unless you turn it off, and stays on this computer unless you send it with **Repair**.
- When an app asks to be told, its address gets the ids of the message and how it ended, not the text. Only hosts in `DOCK_TELL_HOSTS` are called.
- Your messages go to the model and the services your agent's code calls.
- The first run of an agent downloads its packages from PyPI, unless its `pyproject.toml` names another
  place.
- The OpenAI Agents SDK would send a record of every run to OpenAI. That is switched off.
- CrewAI's own telemetry and tracing are switched off. With a crew that uses `memory=True`, CrewAI sends
  text to OpenAI by default. See [CrewAI agents](crewai-agents.md#a-warning-about-memory).

Conversations and past runs, with the name of the app or agent that sent a message, are saved unencrypted in the `state` folder, which other users of the computer cannot open. Delete the
folder while the service is stopped to erase them all.
