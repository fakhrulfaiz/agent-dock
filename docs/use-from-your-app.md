# Use an agent from your app

Your website, a script or a bot can send messages to an agent over HTTP. There are three ways:

| Way | Use it for |
|---|---|
| [Plain JSON](#send-a-message) | Most apps. One request, one answer |
| [AG-UI](web-page.md) | A chat on a web page, with the reply word by word |
| [A2A](#a2a) | Programs that speak this protocol already, and apps that need every detail |

The examples use `approve-expense`, which needs no key, and expect the service on port 8790.

## A token for your app

`DOCK_TOKEN` opens everything, so do not give it to an app. Make a token that only opens chosen agents: on the page under **Connect other apps**, then
**Your own app** (with [editing](admin-page.md#editing) on), or in a terminal in the agent-dock folder:

```sh
uv run dock app add "Shop page" approve-expense
```

It is shown once. Put it in `DOCK_APP_TOKEN` where your app runs. `dock app list` shows the apps, and `dock app remove <id>` switches one off at once. No
restart is needed.

With this token an app can send messages to its agents, stop them and get results. It cannot see their files, past runs, keys or other agents, and it can
only go on with conversations it began itself.

agent-dock does not know the people who use your app. Your app has to make sure that each of them reaches only their own conversations. Keep the token
on your server: everyone who opens a web page can read what is in it.

## Send a message

```sh
curl http://127.0.0.1:8790/agents/approve-expense/invoke \
  -H "Authorization: Bearer $DOCK_APP_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"input": "Taxi 30 USD", "conversation": "trip-1"}'
```

These commands are for a Linux shell, or Git Bash on Windows. The agent asks a question:

```json
{"conversation": "trip-1", "id": "…", "state": "input_required", "question": "Approve this expense? Taxi 30 USD (yes or no)", "choices": []}
```

The next message in the same conversation is the answer. Send `{"input": "yes", "conversation": "trip-1"}`:

```json
{"conversation": "trip-1", "id": "…", "state": "completed", "output": "Approved: Taxi 30 USD"}
```

| Field | |
|---|---|
| `input` | The message: a text, or an object when the agent [takes one](#json-in-and-out) |
| `conversation` | A name you choose, at most 512 characters. Use the same one to go on. Without it a new conversation begins, and its id is in the answer |
| `files` | [Files](#files) that come with it |
| `id` | The id of this message. Send it to be able to [try again safely](#try-again-safely) |
| `model` | One of the agent's `models` |
| `wait` | How many seconds to wait for the reply. Without it, until it is there |
| `tell` | An address to [call when it is done](#be-told-when-it-is-done) |

| `state` | HTTP | Meaning |
|---|---|---|
| `completed` | 200 | Done. The reply is in `output` |
| `input_required` | 200 | The agent asks `question`. With `choices`, answer with one of them |
| `running` | 202 | Still at work after `wait` seconds |
| `cancelled` | 200 | It was stopped |
| `busy` | 409 | The conversation still works on an earlier message |
| `failed` | 502 | It went wrong. `problem` says why, in one sentence |

`usage` has the tokens, when the agent reports them. A request that cannot be taken gets another code and `{"error": "…"}`. Then nothing ran.

In Python, with `httpx`:

```python
import os

import httpx

dock = httpx.Client(base_url="http://127.0.0.1:8790", headers={"Authorization": f"Bearer {os.environ['DOCK_APP_TOKEN']}"}, timeout=None)
answer = dock.post("/agents/approve-expense/invoke", json={"input": "Taxi 30 USD"}).json()
print(answer["question"])
answer = dock.post("/agents/approve-expense/invoke", json={"input": "yes", "conversation": answer["conversation"]}).json()
print(answer["output"])
```

In JavaScript, on your server:

```js
async function send(input, conversation) {
  const response = await fetch("http://127.0.0.1:8790/agents/approve-expense/invoke", {
    method: "POST",
    headers: { Authorization: `Bearer ${process.env.DOCK_APP_TOKEN}`, "Content-Type": "application/json" },
    body: JSON.stringify({ input, conversation }),
  })
  return response.json()
}

const asked = await send("Taxi 30 USD")
console.log(asked.question)
console.log((await send("yes", asked.conversation)).output)
```

## Long work

An agent goes on when the connection is gone. Send `"wait": 0` to get an answer at once, with `"state": "running"`, and ask later:

```sh
curl http://127.0.0.1:8790/agents/approve-expense/conversations/trip-1/result -H "Authorization: Bearer $DOCK_APP_TOKEN"
```

This gives the latest message of the conversation, in the same form, with the names of its `steps`.

To stop it, or to close its question:

```sh
curl http://127.0.0.1:8790/agents/approve-expense/stop \
  -H "Authorization: Bearer $DOCK_APP_TOKEN" -H "Content-Type: application/json" -d '{"conversation": "trip-1"}'
```

### Be told when it is done

With `"tell": "https://shop.example.com/agent-done"`, agent-dock posts this there when the message is done, or when the agent asks something:

```json
{"agent": "approve-expense", "conversation": "trip-1", "id": "…", "state": "completed"}
```

The reply is not in it: get the result with your token. So a false call can do no more than make your app look. agent-dock calls only the hosts in
[`DOCK_TELL_HOSTS`](settings.md), and when your app does not take the call, tries again for about a day, also
after a restart. Take a call with any answer from 200 to 299. The same call can come twice.

## Try again safely

When the connection drops and you do not know what happened, send the same `id` and `conversation` again. The agent never does the work twice: you wait for
the same work, or get the result it had. To run a message that failed once more, send it with a new `id`.

## JSON in and out

An agent can take an object and return one, so your app need not take texts apart. Say it in [`agent.yaml`](agent-yaml.md#json-in-and-out):

```yaml
takes: {amount: number, currency: [USD, EUR], note: optional text}
returns: {allowed: yes or no, reason: text}
```

Then `input` is such an object, and `output` too:

```json
{"input": {"amount": 30, "currency": "USD"}}
```

A message that does not fit is refused before the agent starts, with a sentence that names the field. A reply that does not fit ends as `failed`. When the
agent asks a question, the answer is a text as always.

## Files

Send [files](files.md) with a message, each with its content in base64. `type` can be left out:

```sh
curl http://127.0.0.1:8790/agents/chart-maker/invoke \
  -H "Authorization: Bearer $DOCK_APP_TOKEN" -H "Content-Type: application/json" \
  -d "{\"input\": \"Drinks sold\", \"files\": [{\"name\": \"sales.csv\", \"type\": \"text/csv\", \"data\": \"$(base64 -w0 sales.csv)\"}]}"
```

The answer lists the files that the agent gave:

```json
{"conversation": "…", "id": "…", "state": "completed", "output": "Here is the chart of 2 lines. **Coffee** has the most.",
 "files": [{"name": "chart.png", "type": "image/png", "size": 6726, "url": "http://127.0.0.1:8790/agents/chart-maker/attachments/…"}]}
```

`url` needs the same token, so let your server load it. It works as long as agent-dock keeps the run, which is for the last 200 of an agent. An app gets only files of
conversations it began. `GET /agents` says under `files` what each agent takes, for the token `DOCK_TOKEN`.

## A2A

Every agent also has an address that speaks [A2A 1.0](https://a2a-protocol.org): JSON over HTTP, with live updates as server-sent events. Any A2A client can
use it, with `DOCK_TOKEN` or the token of an app. Every request needs two headers:

```
Authorization: Bearer <your token>
A2A-Version: 1.0
```

You choose two ids:

- `contextId` is the conversation. Use the same one to continue, a new one to start over.
- `messageId` is the message. Make a new one for each message, and keep it until you have the reply.

A2A also carries what steps did, such as the commands of a coding agent. For people who should not see that, use one of the other two ways.

### curl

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

### How a message can end

| State | Meaning |
|---|---|
| `TASK_STATE_COMPLETED` | Done. The reply is in the artifact |
| `TASK_STATE_INPUT_REQUIRED` | The agent asks something. Your next message is the answer |
| `TASK_STATE_FAILED` | It went wrong. The reason is in the status message |
| `TASK_STATE_REJECTED` | The conversation is still busy with an earlier message |
| `TASK_STATE_CANCELED` | It was stopped |

### Python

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

### JavaScript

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

### Read the stream

`SendStreamingMessage` sends these events, each on a line that starts with `data:`.

- `task` comes first. Its `id` is what you need to stop the work.
- `statusUpdate` with `TASK_STATE_WORKING` is a step. Its name is in `metadata.step`.
  Updates with `metadata.node` instead carry more detail, such as when a step ended. You can skip them.
- `artifactUpdate` is a piece of the reply. The last one also has the object in a part with `data`, when the agent `returns` one. With `append` true, add it to what you have. Otherwise it
  replaces what you have.
- When a [coding agent](coding-agents.md) or a [tool](mcp-servers.md#when-it-asks) asks for permission, `metadata.ask` has the question as `text` and a list of `choices`. Send the
  `name` of one as your next message.
- `statusUpdate` with any other state is the end. `metadata.usage` holds `input_tokens`,
  `output_tokens` and `cached_tokens` when the agent reports them. From a coding agent there can also be `metadata.spent`, with `cost` (`amount` and
  `currency` of this message) and `context` (`used` and `size`, in tokens). Each can be null.

### Stop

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

### The same message again

If the connection drops and you do not know what happened, send the same message again with the
same `messageId` and `contextId`. The agent never does the work twice:

- If it had finished, you get the same reply again.
- If it is still working, you get `TASK_STATE_REJECTED` and the text "This conversation is busy with an
  earlier message". Wait a moment and send it again.
- If the message never arrived, it runs now.
- If the run had failed or was stopped, you get `TASK_STATE_FAILED`. To really try again, send the text
  with a new `messageId`.

### Files, an object, and a model

A file is a part with `raw`, its content in base64: `{"raw": "…", "filename": "sales.csv", "mediaType": "text/csv"}`. A part with `url` is refused. A file the agent gives is an
artifact of its own, with a part that has `url`, `filename` and `mediaType`. When there are some, the whole reply comes once more after them, with `append` false.

For an agent that `takes` an object, send it as a part with `data`: `"parts": [{"data": {"amount": 30, "currency": "USD"}}]`.

For a model, add `metadata` to the message, with one of the names in the agent's `models`:

```json
{
  "role": "ROLE_USER", "messageId": "m1", "contextId": "talk-1",
  "parts": [{"text": "Hello"}],
  "metadata": {"model": "deepseek-v4-pro"}
}
```

Two more things can go in `metadata`:

- `messages`: several messages at once, oldest first, as `[{"id": "...", "text": "..."}]`. They replace
  the text in `parts`, and each one runs only once.
- `history`: an earlier conversation as plain text, for a LangGraph agent with a `messages` field or a
  Python function. It is used only for the first message of a conversation.

## Other addresses

These need `DOCK_TOKEN`.

| Address | What it gives |
|---|---|
| `GET /agents` | All agents, with state, problem and models. `kinds` and `starters` are for the web page |
| `GET /agents/<id>/.well-known/agent-card.json` | The A2A description of one agent |
| `GET /agents/<id>/runs` | The last 200 runs, or [those you look for](admin-page.md#over-http), and their totals |
| `GET /agents/<id>/runs/<run>` | One run with its steps and reply |
| `GET /agents/<id>/contexts/<contextId>` | `known`: the agent has seen this conversation. `waiting`: it is waiting for an answer |
| `GET /runs` | What is running now |
| `GET /errors` | The last 50 errors |
| `GET /healthz` | `{"ok": true}`. Needs no token |
