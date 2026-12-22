# Use an agent from your app

Every agent has an address that speaks [A2A 1.0](https://a2a-protocol.org): JSON over HTTP, with
live updates as server-sent events. Any A2A client can use it. This page shows how to do it with
plain HTTP.

The examples use `approve-expense`, which needs no key, and expect the service on port 8790 and
the token in `DOCK_TOKEN`. Every request needs two headers:

```
Authorization: Bearer <your token>
A2A-Version: 1.0
```

You choose two ids:

- `contextId` is the conversation. Use the same one to continue, a new one to start over.
- `messageId` is the message. Make a new one for each message, and keep it until you have the reply.

## curl

These commands are for a Linux shell, or Git Bash on Windows.

Send a message and wait for the result:

```sh
curl http://127.0.0.1:8790/agents/approve-expense/a2a \
  -H "Authorization: Bearer $DOCK_TOKEN" \
  -H "A2A-Version: 1.0" \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0", "id": 1, "method": "SendMessage",
    "params": {"message": {
      "role": "ROLE_USER", "messageId": "m1", "contextId": "trip-1",
      "parts": [{"text": "Taxi 30 USD"}]
    }}
  }'
```

The result has a task with the state `TASK_STATE_INPUT_REQUIRED`: the agent asked a question, which
is in `result.task.status.message`. Answer it with another message in the same conversation:

```sh
curl http://127.0.0.1:8790/agents/approve-expense/a2a \
  -H "Authorization: Bearer $DOCK_TOKEN" \
  -H "A2A-Version: 1.0" \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0", "id": 2, "method": "SendMessage",
    "params": {"message": {
      "role": "ROLE_USER", "messageId": "m2", "contextId": "trip-1",
      "parts": [{"text": "yes"}]
    }}
  }'
```

Now the state is `TASK_STATE_COMPLETED` and the reply is in `result.task.artifacts`.

## How a message can end

| State | Meaning |
|---|---|
| `TASK_STATE_COMPLETED` | Done. The reply is in the artifact |
| `TASK_STATE_INPUT_REQUIRED` | The agent asks something. Your next message is the answer |
| `TASK_STATE_FAILED` | It went wrong. The reason is in the status message |
| `TASK_STATE_REJECTED` | The conversation is still busy with an earlier message |
| `TASK_STATE_CANCELED` | It was stopped |

## Python

Save this as `client.py`. It needs `httpx`. Run it with `uv run --with httpx python client.py`.

```python
import json
import os
import uuid

import httpx

URL = "http://127.0.0.1:8790/agents/approve-expense/a2a"
HEADERS = {"Authorization": f"Bearer {os.environ['DOCK_TOKEN']}", "A2A-Version": "1.0"}


def text_of(holder):
    return "".join(part.get("text", "") for part in (holder or {}).get("parts", []))


def send(conversation, text, message_id):
    """Sends a message, shows what happens, and returns (state, reply or question)."""
    message = {
        "role": "ROLE_USER", "messageId": message_id, "contextId": conversation,
        "parts": [{"text": text}],
    }
    request = {"jsonrpc": "2.0", "id": 1, "method": "SendStreamingMessage", "params": {"message": message}}
    reply = ""
    with httpx.stream("POST", URL, headers=HEADERS, json=request, timeout=None) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:])
            if "error" in event:
                raise RuntimeError(event["error"]["message"])
            result = event["result"]
            if "artifactUpdate" in result:
                update = result["artifactUpdate"]
                piece = text_of(update["artifact"])
                reply = reply + piece if update.get("append") else piece
            elif "statusUpdate" in result:
                update = result["statusUpdate"]
                state = update["status"]["state"]
                if state == "TASK_STATE_WORKING":
                    print("step:", update.get("metadata", {}).get("step"))
                else:
                    return state, reply or text_of(update["status"].get("message"))
    raise ConnectionError("The connection was lost")


conversation = str(uuid.uuid4())
print(send(conversation, "Taxi 30 USD", str(uuid.uuid4())))
print(send(conversation, "yes", str(uuid.uuid4())))
```

It prints the steps, the question, and then `Approved: Taxi 30 USD`.

## JavaScript

Save this as `client.mjs` and run it with `node client.mjs` (Node 20 or newer). Keep it on your
server: a token in a web page can be read by everyone who opens the page.

```js
const url = 'http://127.0.0.1:8790/agents/approve-expense/a2a'
const textOf = (holder) => (holder?.parts ?? []).map((part) => part.text ?? '').join('')

async function call(method, params) {
  const response = await fetch(url, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${process.env.DOCK_TOKEN}`,
      'A2A-Version': '1.0',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }),
  })
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return response
}

async function send(contextId, text, messageId = crypto.randomUUID()) {
  const message = { role: 'ROLE_USER', messageId, contextId, parts: [{ text }] }
  const response = await call('SendStreamingMessage', { message })
  let buffer = ''
  let reply = ''
  for await (const chunk of response.body.pipeThrough(new TextDecoderStream())) {
    buffer += chunk
    const lines = buffer.split('\n')
    buffer = lines.pop()
    for (const line of lines) {
      if (!line.startsWith('data:')) continue
      const { result, error } = JSON.parse(line.slice(5))
      if (error) throw new Error(error.message)
      const { artifactUpdate, statusUpdate } = result
      if (artifactUpdate) {
        const piece = textOf(artifactUpdate.artifact)
        reply = artifactUpdate.append ? reply + piece : piece
      } else if (statusUpdate) {
        const { state, message } = statusUpdate.status
        if (state === 'TASK_STATE_WORKING') console.log('step:', statusUpdate.metadata?.step)
        else return { state, text: reply || textOf(message) }
      }
    }
  }
  throw new Error('The connection was lost')
}

const conversation = crypto.randomUUID()
console.log(await send(conversation, 'Taxi 30 USD'))
console.log(await send(conversation, 'yes'))
```

## Reading the stream

`SendStreamingMessage` sends these events, each on a line that starts with `data:`.

- `task` comes first. Its `id` is what you need to stop the work.
- `statusUpdate` with `TASK_STATE_WORKING` is a step. Its name is in `metadata.step`.
  Updates with `metadata.node` instead carry more detail, such as when a step ended. You can skip them.
- `artifactUpdate` is a piece of the reply. With `append` true, add it to what you have. Otherwise it
  replaces what you have.
- When a [coding agent](coding-agents.md) or a [tool](mcp-servers.md#when-it-asks) asks for permission, `metadata.ask` has the question as `text` and a list of `choices`. Send the
  `name` of one as your next message.
- `statusUpdate` with any other state is the end. `metadata.usage` holds `input_tokens`,
  `output_tokens` and `cached_tokens` when the agent reports them. From a coding agent there can also be `metadata.spent`, with `cost` (`amount` and
  `currency` of this message) and `context` (`used` and `size`, in tokens). Each can be null.

## Stop

Send the id of the task:

```sh
curl http://127.0.0.1:8790/agents/approve-expense/a2a \
  -H "Authorization: Bearer $DOCK_TOKEN" \
  -H "A2A-Version: 1.0" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc": "2.0", "id": 3, "method": "CancelTask", "params": {"id": "THE-TASK-ID"}}'
```

Closing the connection does **not** stop the agent. It keeps working, and you can fetch the result
later with `GetTask` and the same `params`.

You can send the next message right after a stop. It waits until the earlier work has ended.

## Retry safely

If the connection drops and you do not know what happened, send the same message again with the
same `messageId` and `contextId`. The agent never does the work twice:

- If it had finished, you get the same reply again.
- If it is still working, you get `TASK_STATE_REJECTED` and the text "This conversation is busy with an
  earlier message". Wait a moment and send it again.
- If the message never arrived, it runs now.
- If the run had failed or was stopped, you get `TASK_STATE_FAILED`. To really try again, send the text
  with a new `messageId`.

## Choose a model

Add `metadata` to the message, with one of the names in the agent's `models`:

```json
{
  "role": "ROLE_USER", "messageId": "m1", "contextId": "talk-1",
  "parts": [{"text": "Hello"}],
  "metadata": {"model": "deepseek-reasoner"}
}
```

Two more things can go in `metadata`:

- `messages`: several messages at once, oldest first, as `[{"id": "...", "text": "..."}]`. They replace
  the text in `parts`, and each one runs only once.
- `history`: an earlier conversation as plain text, for a LangGraph agent with a `messages` field or a
  Python function. It is used only for the first message of a conversation.

## Other addresses

| Address | What it gives |
|---|---|
| `GET /agents` | All agents, with state, problem and models. `kinds` and `starters` are for the web page |
| `GET /agents/<id>/.well-known/agent-card.json` | The A2A description of one agent |
| `GET /agents/<id>/runs` | The last 200 runs |
| `GET /agents/<id>/runs/<run>` | One run with its steps and reply |
| `GET /agents/<id>/contexts/<contextId>` | `known`: the agent has seen this conversation. `waiting`: it is waiting for an answer |
| `GET /runs` | What is running now |
| `GET /errors` | The last 50 errors |
| `GET /healthz` | `{"ok": true}`. Needs no token |
