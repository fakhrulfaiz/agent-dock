# Agents in any language

An agent can be a program in any language: JavaScript, TypeScript, Go, Rust, Java and so on. agent-dock starts it, sends it messages and
shows its replies, steps, questions, tokens and cost, as for any other agent.

For JavaScript and Go there is a small helper file, so you only write the answer. For other languages, see
[The messages](#the-messages).

| | |
|---|---|
| Works | Live replies, steps, questions, Stop, history, models, cost, [MCP servers](mcp-servers.md), runs, Ask a coding agent |
| Does not | Changing it on the picture, which is for Python agents only. It has a picture only when the program sends one |

## Start with JavaScript or Go

On the page choose **New agent**, then **JavaScript** or **Go**. Or in a terminal:

```sh
uv run dock new javascript my-agent
uv run dock new go my-agent
uv run dock run my-agent "Hello"
```

JavaScript needs Node.js 18 or newer, Go needs Go 1.22 or newer. Install them yourself, and start agent-dock again so that it finds them.

```yaml
name: My agent
framework: program
command: node agent.mjs
```

```js
import { serve } from "./dock.mjs"

serve(async (message, run) => {
  return `You said: ${message}`
})
```

In Go:

```yaml
name: My agent
framework: program
command: .build/agent
build: go build -o .build/ .
```

```go
package main

func main() {
	Serve(func(message string, run *Run) (string, error) {
		return "You said: " + message, nil
	})
}
```

`dock.mjs` and `dock.go` belong to your agent. You can read and change them.

## What `run` can do

| JavaScript | Go | |
|---|---|---|
| `run.step("Searching")` | `run.Step("Searching")` | Shows what the program does now. The step before it is done |
| `run.step("Search", query)`, `run.gave(found)` | `run.Step("Search", query)`, `run.Gave(found)` | The same, with what goes into the step and what came out. Kept only with [`record: true`](agent-yaml.md#what-goes-in-and-out-of-steps) |
| `run.say("piece")` | `run.Say("piece")` | Sends the next piece of the reply. What the function returns comes after it |
| `await run.ask("Send it?", ["Yes", "No"])` | `run.Ask("Send it?", "Yes", "No")` | Asks the person and waits for the answer. The choices are buttons, but any text can come back |
| `run.history` | `run.History` | What was said before: `role` (`user` or `assistant`) and `content` |
| `run.data` | `run.Data` | With [`takes`](agent-yaml.md#json-in-and-out): the message as an object. In Go, read it with `json.Unmarshal` |
| `run.model` | `run.Model` | The model the caller chose, or `model` from `agent.yaml` |
| `run.conversation` | `run.Conversation` | The same for all messages of one conversation |
| `await run.use("github_search", { query })` | `run.Use("github_search", map[string]any{"query": q})` | Uses a tool of an [MCP server](mcp-servers.md) |
| `await run.look("screen_screenshot")` | `run.Look("screen_screenshot", nil)` | The same, and also returns the pictures in the answer: `type`, such as `image/png`, and `data` in base64 |
| `run.show("plan", […])` | `run.Show("plan", …)` | Shows a value on [a web page](web-page.md#let-the-page-see-more), when `shows` in `agent.yaml` has its name in `state` |
| `run.think("piece")` | `run.Think("piece")` | What a model thinks before it answers. The page shows it, and [a web page](web-page.md#let-the-page-see-more) with `reasoning: true` |
| `run.page` | `run.Page` | With [`page_state`](web-page.md#let-the-page-change-something): what a web page has set, as an object |
| `run.used("search", { query }, answer)` | `run.Used("search", …, answer)` | Says that the program used a tool of its own. A web page sees it when `shows` has its name in `tools` |
| `await run.askAgent("writer", "…")` | `run.AskAgent("writer", "…")` | Asks [another agent](other-agents.md) and returns its reply |
| `run.files` | `run.Files` | The [files](files.md) that came with the message: `name`, `type`, `size` and `path` |
| `await run.file("chart.png")` | `run.File("chart.png")` | Gives the person a file |
| `run.tools` | `run.Tools` | Those tools: `name`, `server`, `description`, `schema` |
| `run.usage(input, output, cached)` | `run.Usage(input, output, cached)` | Adds tokens |
| `run.spent(0.002, "USD")` | `run.Spent(0.002, "USD")` | Adds what a call has cost |

With `returns` in `agent.yaml`, return an object in JavaScript, and JSON as text in Go.

An error you throw, or return in Go, ends the message and is shown to the person. What you print goes to the service log.

An agent that asks a model, word by word:

```js
import { serve } from "./dock.mjs"

serve(async (message, run) => {
  const address = process.env.DEEPSEEK_BASE_URL ?? "https://api.deepseek.com" // set when it has a connection
  const response = await fetch(`${address}/chat/completions`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${process.env.DEEPSEEK_API_KEY}` },
    body: JSON.stringify({ model: run.model, stream: true, messages: [...run.history, { role: "user", content: message }] }),
  })
  if (!response.ok) throw new Error(`The model answered ${response.status}`)
  let rest = ""
  for await (const text of response.body.pipeThrough(new TextDecoderStream())) {
    const lines = (rest + text).split("\n")
    rest = lines.pop()
    for (const line of lines) {
      if (line.startsWith("data: {")) run.say(JSON.parse(line.slice(6)).choices[0]?.delta?.content)
    }
  }
})
```

It needs `model: deepseek-flash` and `env: [DEEPSEEK_API_KEY]` in [`agent.yaml`](agent-yaml.md). With `connection: deepseek` instead of `env`,
agent-dock [keeps the key](keys.md#keep-a-key-away-from-the-agent) and counts the tokens.

### LangGraph.js and other frameworks

They work inside your function: call `graph.stream(…)`, and use `run.step` and `run.say` for what it reports. agent-dock does not draw the graph.
Packages from npm go in a `package.json`, with `build: npm ci` in `agent.yaml`.

## agent.yaml

| Field | |
|---|---|
| `command` | Starts the program. With a `/` in its first word it is a file in the agent's folder, otherwise a program on the `PATH` |
| `build` | Optional. Runs before the first start and when the code changes. Put `&&` between several commands |

- There is no shell: no `|`, `>` or `$NAME`. Quotes keep words with spaces together.
- Build into a folder that starts with a dot, such as `.build/`, or one your language marks by itself, such as Rust's `target`. Then the result does not count as a change of the code.
- When a build fails, the page shows what the compiler said, with a link to the line.
- The build does not get the keys of the agent.
- `model`, `models`, `env` and `mcp` work as for [every agent](agent-yaml.md).

Rust: `build: cargo build --release` and `command: target/release/my-agent`. Java: `build: javac -d .build Agent.java` and `command: java -cp .build Agent`.
Python with your own environment: `command: .venv/bin/python agent.py`.

## Processes

Each running message has a process to itself, and Stop ends it at once, with everything it started. A process that is done takes the next
message, also of another conversation, so keep nothing about a conversation in variables. Use `history`, or a file named after `conversation`.
Up to [`DOCK_CREW_PROCESSES`](settings.md) messages run at once.

The program and its build run as you, unless you choose a [sandbox](sandbox.md).

## The messages

For a language without a helper file, or to know what is behind it. agent-dock starts the program in the agent's folder. Both write one JSON
object per line, in UTF-8: agent-dock to the program's standard input, the program to its standard output. Print anything for
yourself to standard error. Send each line at once (flush). When the input ends, the program must end.

**1. agent-dock asks whether the program is ready.** Answer within a minute, and without calling a model:

```
→ {"op": "load", "protocol": 1, "name": "My agent", "model": null, "tools": [], …}
← {"type": "loaded", "ok": true, "protocol": 1}
```

If something is missing: `{"type": "loaded", "ok": false, "protocol": 1, "problem": "One sentence for the person"}`.

**2. A message comes.** Everything you send about it repeats its `run`:

```
→ {"op": "run", "run": "r1", "context": "c1", "messages": [{"id": "m1", "text": "Hello"}], "model": null,
   "earlier": [{"role": "user", "content": "…"}, {"role": "assistant", "content": "…"}], "resume": false}
← {"type": "step", "run": "r1", "id": "s1", "node": "Searching"}
← {"type": "node", "run": "r1", "id": "s1", "state": "done"}
← {"type": "token", "run": "r1", "text": "You "}
← {"type": "token", "run": "r1", "text": "said hello"}
← {"type": "done", "run": "r1", "reply": "You said hello", "streamed": "You said hello"}
```

`{"type": "thought", "run": "r1", "text": "…"}` is a piece of what a model thinks. With `page_state` in `agent.yaml`, `page` in the message has what a web page set.

Only `done` is needed. `streamed` is all the pieces together; leave it out when you sent none. If it fails, send
`{"type": "error", "run": "r1", "message": "One sentence"}` in place of `done`.

**3. A question ends the message.** The answer comes as the next `run`, with a new id and `"resume": true`, to the same process:

```
← {"type": "interrupt", "run": "r1", "question": "Send it?", "ask": {"choices": [{"name": "Yes"}, {"name": "No"}]}}
→ {"op": "run", "run": "r2", "messages": [{"id": "m2", "text": "Yes"}], "resume": true, …}
← {"type": "done", "run": "r2", "reply": "Sent"}
```

**4. A tool of an MCP server.** `tools` in `load` lists them. Keep reading while you wait, as a person may be asked first:

```
← {"type": "call", "run": "r1", "id": "t1", "name": "github_search", "arguments": {"query": "login"}}
→ {"op": "result", "run": "r1", "id": "t1", "ok": true, "text": "3 results"}
```

**5. Files.** A message that came with some has them under `files`. Read them at `path`:

```
→ {"op": "run", "run": "r1", "messages": [{"id": "m1", "text": "Draw it", "files": [{"id": "…", "name": "sales.csv", "type": "text/csv", "size": 48, "path": "/…"}]}], …}
```

To give one, send its path. With an `id` you get a `result` that says whether it was taken; without it, a file that is refused ends the message:

```
← {"type": "file", "run": "r1", "id": "f1", "path": "/tmp/chart.png", "name": "Chart.png"}
→ {"op": "result", "run": "r1", "id": "f1", "ok": true, "text": "Chart.png"}
```

**6. Tokens and cost**, if you know them. `done` and `interrupt` may have
`"usage": {"input_tokens": 10, "output_tokens": 5, "cached_tokens": 0}`. At any time:
`{"type": "spent", "run": "r1", "cost": {"amount": 0.002, "currency": "USD"}, "context": {"used": 1200, "size": 128000}}`, each the sum for this run
so far, or null.

**A picture.** Send `"abilities": ["picture"]` in `loaded`. Then agent-dock asks for it, and a step lights up the node whose `id` it has as `path`:

```
→ {"op": "describe"}
← {"type": "described", "view": {"graph": {"nodes": [{"id": "in", "kind": "start"}, {"id": "search", "kind": "function"}],
   "edges": [{"from": "in", "to": "search"}]}}}
```

If the program keeps its conversations itself, also after it ends, send `"abilities": ["keeps"]`. Then `earlier` is left out.

Ignore fields and `op`s you do not know, as new ones may come. Every field is in [the contract](design/contract.md). A message that is not right
fails with a sentence that says what is missing. Other lines on the standard output go to the log.
