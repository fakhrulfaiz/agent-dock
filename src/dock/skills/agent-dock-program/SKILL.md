---
name: agent-dock-program
description: Use when an agent for agent-dock is, or should be, written in a language other than Python, such as JavaScript, TypeScript, Go, Rust or Java.
---

# A program in any language in agent-dock

agent.yaml has `framework: program` and no `entry`, `input` or `output`. There is no pyproject.toml.

```yaml
name: Helper
framework: program
command: node agent.mjs            # or .build/agent
build: npm ci                      # optional; runs when the code changes, for Go: go build -o .build/ .
```

No shell: no pipes and no `$NAME`. `&&` between several build commands works. Build into a folder that starts with a dot.

## JavaScript and Go

Keep the helper file `dock.mjs` or `dock.go` as it is, and write only the function. `create_agent` or `uv run dock new javascript <id>` (or `go`) makes an agent with it.

```js
import { serve } from "./dock.mjs"

serve(async (message, run) => {
  run.step("Search")                                              // shown as a step
  const poem = await run.askAgent("writer", message) // another agent, listed under agents in agent.yaml; run.AskAgent in Go
  const found = await run.use("github_search", { query: message }) // a tool of an MCP server in agent.yaml
  const answer = await run.ask("Send it?", ["Yes", "No"])          // waits for the person
  run.say("piece of the reply")                                    // streams
  return "the rest of the reply"
})
```

In Go: `Serve(func(message string, run *Run) (string, error) {...})` with `run.Step`, `run.Use(name, map[string]any{...})`, `run.Ask(question, choices...)` and `run.Say`.
Both have `history` (`role`, `content`), `model`, `conversation`, `tools`, `usage(input, output, cached)` and `spent(amount, currency)`.

With `takes` in agent.yaml, `run.data` is the message as an object (`run.Data`, raw JSON, in Go). With `returns`, return an object, or JSON as text in Go.

`run.files` (`run.Files`) are the files that came with the message, each with `name`, `type`, `size` and `path`. `await run.file(path)` (`run.File(path)`) gives the person one.

## Other languages

One JSON object per line, flushed at once: read from standard input, write to standard output, print everything else to standard error.

- `{"op":"load"}` comes first. Answer `{"type":"loaded","ok":true,"protocol":1}`.
- `{"op":"run","run":"r1","messages":[{"text":"Hi"}],"model":null,"earlier":[{"role":"user","content":"…"}]}` is a message. Answer with any of
  `{"type":"step","run":"r1","id":"s1","node":"Search"}` and `{"type":"token","run":"r1","text":"piece"}`, and end with
  `{"type":"done","run":"r1","reply":"all of it","streamed":"the pieces together"}` or `{"type":"error","run":"r1","message":"one sentence"}`.
- A question: `{"type":"interrupt","run":"r1","question":"Send it?","ask":{"choices":[{"name":"Yes"}]}}`. The answer is the next `run`, with a new id.
- A tool: `{"type":"call","run":"r1","id":"t1","name":"github_search","arguments":{}}`. Then `{"op":"result","id":"t1","ok":true,"text":"…"}` comes. Keep reading while you wait.
- Files of a message: `messages[].files`, each with `name`, `type`, `size` and `path`. To give one: `{"type":"file","run":"r1","path":"/tmp/chart.png"}`.
- End when the input ends. Ignore what you do not know.

## Rules

- A process may get messages of several conversations one after another. Keep nothing about a conversation in variables.
- Say what a framework inside does with `step` and `say`; agent-dock cannot see into it.
- To wrap an existing program, put the function around it, or start it from there and return its output. A web server is not needed.
