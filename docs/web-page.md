# A chat on your web page

[AG-UI](https://docs.ag-ui.com) is an open protocol between a web page and an agent. Every agent speaks it, so you can use a ready-made chat that knows AG-UI,
or write your own.

## Try the sample

A small page is in `examples/web-page`. It needs only Python, and shows the reply as it is written, the steps, questions and a **Stop** button.

With agent-dock running, make a [token](use-from-your-app.md#a-token-for-your-app) for it and start it in the agent-dock folder:

```sh
uv run dock app add "Sample page" approve-expense
export DOCK_APP_TOKEN=the-token
uv run python examples/web-page/server.py
```

In PowerShell the second line is `$env:DOCK_APP_TOKEN = "the-token"`.

Open <http://127.0.0.1:8000> and write `Taxi 30 USD`. Load the page again while the agent asks: the question is still there.

| Variable | Default | |
|---|---|---|
| `DOCK_APP_TOKEN` | none | The token |
| `AGENT` | `approve-expense` | The id of the agent |
| `DOCK_URL` | `http://127.0.0.1:8790` | Where agent-dock is |
| `PORT` | `8000` | The port of the page |

It has two halves. `server.py` keeps the token and passes requests on. `app.js` draws the chat. Before you give such a page to others, make your server check
who the person is and let them use only their own conversations. The sample has no sign-in and listens on this computer only.

## The address

`POST /agents/<id>/ag-ui`, with the token as `Authorization: Bearer`. The body is AG-UI's `RunAgentInput`:

```json
{"threadId": "talk-1", "runId": "run-1", "messages": [{"id": "m1", "role": "user", "content": "Taxi 30 USD"}], "state": {}, "tools": [], "context": [], "forwardedProps": {}}
```

- `threadId` is the conversation. The agent remembers it, so only the last message of the person is used. When the conversation is new here, the messages before
  it are given to the agent as text.
- The `id` of a message works like the [`id`](use-from-your-app.md#try-again-safely) of plain JSON: the same one never runs twice.
- `forwardedProps.model` chooses one of the agent's `models`.
- `tools`, `context` and `state` of the page are not used.

The answer is a stream of events:

| Event | Meaning |
|---|---|
| `RUN_STARTED` | The first one |
| `STEP_STARTED`, `STEP_FINISHED` | A step, with its name |
| `TEXT_MESSAGE_START`, `TEXT_MESSAGE_CONTENT`, `TEXT_MESSAGE_END` | The reply, in pieces |
| `MESSAGES_SNAPSHOT` | All messages, with the final reply. It replaces the pieces |
| `RUN_FINISHED` | The end. `outcome.type` is `success`, `interrupt` (a question) or `cancelled`. `result` has the object of an agent that `returns` one |
| `RUN_ERROR` | It went wrong, with one sentence |

## Questions

A question ends the run with `outcome.interrupts`. Each has an `id`, the question as `message`, and the choices in `responseSchema.enum`, when there are some. Send the answer in
a new run:

```json
{"threadId": "talk-1", "runId": "run-2", "messages": [], "resume": [{"interruptId": "the id", "status": "resolved", "payload": "yes"}], "state": {}, "tools": [], "context": []}
```

`"status": "cancelled"` closes the question without an answer.

## When the page is closed

The agent goes on. When the page is back, ask for the [result](use-from-your-app.md#long-work) of the conversation. A question that is open has its `question_id` there, which is
the `interruptId` of the answer. Closing the connection does not stop the agent: use [`/stop`](use-from-your-app.md#long-work) for that.

## What the page can see

The reply, the names of steps, questions, problems and the number of tokens. Not what steps did, the state of a graph, prompts or keys. The question of a
[tool that asks first](mcp-servers.md#when-it-asks) shows what the tool is about to do, as the person has to decide about that.
