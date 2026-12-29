# Traces in another tool

agent-dock shows runs and their steps on its own page. To see them in a tool for all your services, such as Jaeger, Grafana, Langfuse or Phoenix, let it send traces there. It uses
OpenTelemetry (OTLP over HTTP, as JSON). It is off until you set an address:

```sh
export DOCK_TRACES_URL=http://localhost:4318/v1/traces
```

Write the whole address, which usually ends with `/v1/traces`. Then start agent-dock again.

| Variable | Meaning |
|---|---|
| `DOCK_TRACES_URL` | Where traces go |
| `DOCK_TRACES_HEADERS` | What the tool needs to let you in: `Authorization=Basic%20abc`, with commas between several. Write a space as `%20` and a comma as `%2C` |
| `DOCK_TRACES_TEXT` | `1` also sends the message, the reply, and [what went in and out of steps](agent-yaml.md#what-goes-in-and-out-of-steps) unless the agent has `record: false` |

## What is sent

Each run is sent when it ends: the names of the agent and of its steps, how long each took and which one failed, the model, the tokens, the id of the conversation, and which agent asked for it. An agent that
[asks another one](other-agents.md) has both in one trace.

What people wrote is **not** sent unless you set `DOCK_TRACES_TEXT=1`. Think about who can read the other tool before you do.

When the tool cannot be reached, those traces are lost, the log says so once, and agents go on working.

## Try it

[Jaeger](https://www.jaegertracing.io) needs no account:

```sh
docker run --rm -p 16686:16686 -p 4318:4318 jaegertracing/jaeger:2.20.0
```

Send a message to an agent, and open <http://localhost:16686>.
