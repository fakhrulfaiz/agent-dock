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
- `context` is what your page says about itself, such as the open order. It goes to the agent at the end of the message, in words. Not for an agent that
  [`takes`](agent-yaml.md#json-in-and-out) an object.
- `tools` says which [tools the page has](#tools-that-your-page-carries-out). `state` has the [values that the page changed](#let-the-page-change-something).

The answer is a stream of events:

| Event | Meaning |
|---|---|
| `RUN_STARTED` | The first one |
| `STEP_STARTED`, `STEP_FINISHED` | A step, with its name |
| `TEXT_MESSAGE_START`, `TEXT_MESSAGE_CONTENT`, `TEXT_MESSAGE_END` | The reply, in pieces |
| `MESSAGES_SNAPSHOT` | All messages, with the final reply. It replaces the pieces |
| `REASONING_…` | What the model thinks before it answers, when you [let the page see it](#let-the-page-see-more) |
| `STATE_SNAPSHOT` | The fields of the state that you [let the page see](#let-the-page-see-more) |
| `TOOL_CALL_START`, `TOOL_CALL_ARGS`, `TOOL_CALL_END`, `TOOL_CALL_RESULT` | A tool that you let the page see, or that the page has to carry out |
| `CUSTOM` with the name `file` | A [file](#files) the agent gives |
| `CUSTOM` with the name `file_left_out` | A [file](#files) that was sent and that the agent cannot take, with `name` and `reason` |
| `RUN_FINISHED` | The end. `outcome.type` is `success`, `interrupt` (a question) or `cancelled`. `result` has the object of an agent that `returns` one |
| `RUN_ERROR` | It went wrong, with one sentence |

## Questions

A question ends the run with `outcome.interrupts`. Each has an `id`, the question as `message`, and the choices in `responseSchema.enum`, when there are some. Send the answer in
a new run:

```json
{"threadId": "talk-1", "runId": "run-2", "messages": [], "resume": [{"interruptId": "the id", "status": "resolved", "payload": "yes"}], "state": {}, "tools": [], "context": []}
```

`"status": "cancelled"` closes the question without an answer.

## Files

To send [files](files.md), make `content` a list. Send the content of a file, not its address:

```json
{"id": "m1", "role": "user", "content": [
  {"type": "text", "text": "What is on it?"},
  {"type": "image", "source": {"type": "data", "value": "the content in base64", "mimeType": "image/png"}}
]}
```

A file that the agent cannot take, or that comes as an address, is left out. The agent still answers, and is told that a file is missing. The page gets
`{"type": "CUSTOM", "name": "file_left_out", "value": {"name": "plan.pdf", "reason": "…"}}`.

A file the agent gives comes as `{"type": "CUSTOM", "name": "file", "value": {"name": "chart.png", "type": "image/png", "size": 6726, "url": "…"}}`. The `url` needs the token, so let
your server load it for the page. The sample page does both, see `do_GET` in `server.py` and `given` in `app.js`.

## Let the page see more

A page gets the names of steps, but not what is in them. To show a plan, a list of results or what a tool found, name it under **Settings**, **On a web page**, or in `agent.yaml`:

```yaml
shows:
  state: [plan, results]
  tools: [search, github_list_issues]
  reasoning: true
```

The page then gets a `STATE_SNAPSHOT` each time one of these fields changes, and `TOOL_CALL_…` events for these tools, with what each was given and what it answered. Everything
else stays with the agent. So name only what every visitor of the page may read.

| Kind | `state` | `tools` |
|---|---|---|
| LangGraph | Fields of the graph's state | Its tools |
| Google ADK | Values of the session, such as those of `output_key` | Its tools |
| Python function | `context.show("plan", ["read", "write"])` | `context.used("search", {"query": "tea"}, "3 pages")` |
| JavaScript, Go | `run.show("plan", […])`, `run.Show` | `run.used("search", { query: "tea" }, "3 pages")`, `run.Used` |
| CrewAI, Pydantic AI | None | Their tools |

For every kind, coding agents too, `tools` also takes the tools of [MCP servers](mcp-servers.md) and [other agents](other-agents.md), by the name they have for the agent, such as
`github_list_issues` or `ask_writer`.

`reasoning: true` lets the page see what the model thinks before it answers, for models that tell it. The chat of agent-dock itself always shows it, under **Thoughts**, and it is never kept.
It works for every kind. A Python function sends it with `context.think("…")`, a program with `run.think("…")`. Two things to know:

- Google ADK asks its model for thoughts only with a `planner` that has `include_thoughts=True`.
- `ChatOpenAI` of LangChain leaves out the thoughts of DeepSeek and others. The package of the provider, such as `langchain-deepseek`, has them.

## Let the page change something

A person on your page may want to change what the agent works with: the number of days, a plan, a filter. Name these fields and what they are, under **Settings**, **On a web page**, or in
`agent.yaml`:

```yaml
page_state:
  days: whole number
  plan: list
```

They are written [as the fields that an agent takes](agent-yaml.md#json-in-and-out). The page sees them too, without `shows`. It sends them in `state`, with a message or with the answer to a
question:

```json
{"threadId": "talk-1", "runId": "run-3", "messages": […], "state": {"days": 5, "plan": ["Museum", "Beach"]}}
```

The page can send back all that it was shown. Only what is different is changed, and fields that are not named here are ignored. A value that does not fit ends the run with `RUN_ERROR` and
says why. While the agent works, or when the page [carries out a tool](#tools-that-your-page-carries-out), nothing is changed.

| Kind | Where the agent has it |
|---|---|
| LangGraph | The fields of the graph's state with these names. They must be in its input. A field with a reducer is replaced, not added to |
| Google ADK | The values of the session with these names |
| Python function | `context.page`, with what the page sent for this message |
| JavaScript, Go | `run.page`, `run.Page`, the same |

What the page sends is what a visitor wrote. Treat it as you treat a message.

## Tools that your page carries out

An agent can use something that only your page can do: show a place on a map, open an order, fill in a form. Say so under **Settings**, **On a web page**, or in `agent.yaml`:

```yaml
page_tools:
  show_map:
    about: Shows a place on the map of the page
    takes: {place: text}
```

`about` tells the model when to use it. `takes` has its fields, as [in an agent](agent-yaml.md#json-in-and-out). The agent gets it in the same way as the
[tools of MCP servers](mcp-servers.md#how-each-kind-of-agent-uses-them). In LangGraph that is `mcp_tools("page")`, and in a function `context.use("show_map", place="Penang")`.

1. The page sends the tools it has in `tools`. Only the `name` counts.
2. When the agent uses one, the run ends. `outcome.pendingToolCallIds` has its id, and the `TOOL_CALL_…` events before it say what to do.
3. The page does it, and sends a new run with one message more: `{"id": "m2", "role": "tool", "toolCallId": "the id", "content": "The map shows Penang"}`. With `"error": "…"` the
   agent hears that it failed.
4. The agent goes on from there.

An agent that is used without such a page, for example in a terminal, hears that the tool does not work there. When the person writes something new instead, the agent gives the tool up.
A page that was closed in the middle finds the tool as `page_tool` in the [result](use-from-your-app.md#long-work) of the conversation.

The sample page has one tool, `show_note` with `takes: {text: text}`. Add it to an agent and ask for a note.

## With CopilotKit

[CopilotKit](https://docs.copilotkit.ai) has a finished chat for React that speaks AG-UI. It has a part on your server, which keeps the token:

```js
import { createServer } from "node:http"
import { CopilotRuntime } from "@copilotkit/runtime/v2"
import { createCopilotNodeListener } from "@copilotkit/runtime/v2/node"
import { HttpAgent } from "@ag-ui/client"

const guide = new HttpAgent({
  url: "http://127.0.0.1:8790/agents/my-agent/ag-ui",
  headers: { Authorization: `Bearer ${process.env.DOCK_APP_TOKEN}` },
})
const runtime = new CopilotRuntime({ agents: { guide } })
createServer(createCopilotNodeListener({ runtime, basePath: "/api/copilotkit" })).listen(4000)
```

And a part on the page:

```jsx
import { CopilotKit, CopilotChat, useAgent, useAgentContext, useFrontendTool, useInterrupt } from "@copilotkit/react-core/v2"

function Page() {
  const { agent } = useAgent({ agentId: "guide" }) // agent.state has the fields under `shows`, and agent.setState changes those under `page_state`
  useAgentContext({ description: "The open city", value: "Penang" })
  useFrontendTool({ name: "show_map", parameters: z.object({ place: z.string() }), handler: async ({ place }) => showMap(place) })
  useInterrupt({ agentId: "guide", render: ({ interrupt, resolve }) => <button onClick={() => resolve("yes")}>{interrupt.message}</button> })
  return <CopilotChat agentId="guide" />
}
```

Tried with version 1.93.1. It counts its use unless `COPILOTKIT_TELEMETRY_DISABLED=true` is set where its server runs.

## When the page is closed

The agent goes on. When the page is back, ask for the [result](use-from-your-app.md#long-work) of the conversation. A question that is open has its `question_id` there, which is
the `interruptId` of the answer. Closing the connection does not stop the agent: use [`/stop`](use-from-your-app.md#long-work) for that.

## What the page can see

The reply, the names of steps, questions, problems and the number of tokens. Fields of the state, details of tools and what the model thinks only when [`shows`](#let-the-page-see-more) names them. Never prompts or keys. The question of a
[tool that asks first](mcp-servers.md#when-it-asks) shows what the tool is about to do, as the person has to decide about that.
