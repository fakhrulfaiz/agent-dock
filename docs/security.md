# Security

## Agents are your own code

agent-dock runs agents as you. It does **not** put them in a sandbox. An agent can read your files, use
the network and run programs, just like any Python script you start yourself.

Only add agents you wrote or have read, and be careful with agents that let a model run commands or
code: what people write to the agent then decides what runs.

## Keys

An agent gets only the environment variables its `agent.yaml` lists, plus basic ones such as `PATH` and
`HOME`. It never gets the token of agent-dock. This prevents mistakes, such as a key ending up in the
wrong agent. It does not stop code that is out to do harm, which could read the same files you can.

## The token

Everyone with the token can use every agent, see what is running, stop it and continue any
conversation whose id they know. There are no separate users.

- Make it long and random: `openssl rand -hex 32`.
- Do not put it in a web page or an app you give to others. Let your own server make the calls.
- To change it, restart the service with a new one.

Two addresses work without it: the sign-in page `/`, which contains no data, and `/healthz`.

## This computer only, by default

agent-dock listens on `127.0.0.1`, so other computers cannot reach it.

## On a server

agent-dock speaks plain HTTP. If you open it to a network, the token and all messages can be read on
the way. Leave `DOCK_HOST` as it is and put a web server with HTTPS in front, on the same machine. With
[Caddy](https://caddyserver.com), this is the whole configuration:

```
agents.example.com {
	reverse_proxy 127.0.0.1:8790
}
```

With another web server, switch off buffering for this site, or replies arrive in one piece, and pass on
the `Host` and `X-Forwarded-Proto` headers. Run agent-dock as a user of its own that has no access to
anything else on the server.

## What is sent where

- agent-dock itself sends nothing anywhere. It has no usage tracking.
- Your messages go to the model and the services your agent's code calls.
- The first run of an agent downloads its packages from PyPI, unless its `pyproject.toml` names another
  place.
- CrewAI's own telemetry and tracing are switched off. With a crew that uses `memory=True`, CrewAI sends
  text to OpenAI by default. See [CrewAI agents](crewai-agents.md#a-warning-about-memory).

Conversations are saved unencrypted in the `state` folder, which only your user can open. Delete the
folder while the service is stopped to erase them all.
