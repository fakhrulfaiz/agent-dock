// Talks with agent-dock, so that agent.mjs only has to answer. Needs Node.js 18 or newer, and no packages.
//
//   import { serve } from "./dock.mjs"
//   serve(async (message, run) => `You said: ${message}`)
//
// In `run`:
//   run.history              what was said before: [{ role: "user" | "assistant", content }]
//   run.data                 with `takes` in agent.yaml: the message as an object
//   run.page                 with `page_state` in agent.yaml: what a web page has set, as an object
//   run.files                the files that came with the message: [{ name, type, size, path }], where path is for reading it
//   await run.file("chart.png")                  gives the person a file from the agent's folder or the temporary folder; a second
//                            text is the name the person sees
//   run.model                the model that was chosen, or null
//   run.conversation         the same for all messages of one conversation
//   run.step("Searching")    shows what the program does now; the step before it is done
//   run.step("Search", got)  the same, with what goes into it; run.gave(value) says what came out.
//                            Both are kept only with `record: true` in agent.yaml
//   run.say("piece")         sends the next piece of the reply; what the function returns comes after it
//   await run.ask("Send it?", ["Yes", "No"])     asks the person and waits; returns the answer as text
//   await run.use("github_search", { query })    uses a tool of an MCP server; returns its answer as text
//   await run.look("screen_screenshot")          the same with the pictures in the answer: { text, pictures: [{ type, data }] },
//                            where data is base64
//   await run.askAgent("writer", "A poem")       asks another agent, listed under `agents` in agent.yaml; returns its reply.
//                            For one with `takes`, give an object instead of a text. A third argument lists names of files it gets too
//   run.show("plan", value)  shows a value on a web page that talks over AG-UI, when agent.yaml has "plan" in `state` under `shows`
//   run.think("piece")       what a model thinks before it answers; a web page sees it with `reasoning: true` under `shows`
//   run.used("find", args, answer)               says that the program used a tool of its own; shown when "find" is in `tools` there
//   run.tools                those tools: [{ name, server, description, schema }]
//   run.usage(input, output, cached)             adds tokens
//   run.spent(amount, "USD")                     adds what a call has cost
import { Console } from "node:console"
import { randomUUID } from "node:crypto"
import path from "node:path"
import { createInterface } from "node:readline"
import { fileURLToPath } from "node:url"

const PROTOCOL = 1
const send = (message) => process.stdout.write(JSON.stringify(message) + "\n")
globalThis.console = new Console(process.stderr, process.stderr) // the standard output is for messages

let tools = []
let shows = {} // what agent.yaml lets a page see
let returns = false // whether agent.yaml says what comes out
let current = null // the one message this process works on
const calls = new Map()

class Run {
  #id
  #said = ""
  #step = 0
  #open = false
  #gave = null
  #tokens = null
  #cost = null
  #answer = null
  #shown = {}
  #used = 0

  constructor(request) {
    this.#id = request.run
    this.history = request.earlier ?? []
    this.data = request.data ?? null
    this.page = this.#shown = request.page ?? {}
    this.files = request.messages.flatMap((m) => m.files ?? [])
    this.model = request.model ?? null
    this.conversation = request.context
    this.tools = tools
  }

  #send(type, more) {
    send({ type, run: this.#id, ...more })
  }

  #end(state) {
    if (this.#open) this.#send("node", { id: `step-${this.#step}`, state, gave: shown(this.#gave) })
    this.#open = false
    this.#gave = null
  }

  step(name, got) {
    this.#end("done")
    this.#step += 1
    this.#open = true
    this.#send("step", { id: `step-${this.#step}`, node: String(name), got: shown(got) })
  }

  gave(value) {
    this.#gave = value
  }

  show(name, value) {
    this.#shown = { ...this.#shown, [name]: value ?? null }
    const values = Object.fromEntries(Object.entries(this.#shown).filter(([one]) => shows.state?.includes(one)))
    if (name in values) this.#send("state", { values })
  }

  think(text) {
    if (text) this.#send("thought", { text: String(text) })
  }

  used(name, args, answer) {
    if (!shows.tools?.includes(name)) return
    this.#used += 1
    this.#send("used", { id: `used-${this.#used}`, name, arguments: args ?? {}, result: shown(answer) ?? "" })
  }

  say(text) {
    if (!text) return
    this.#said += text
    this.#send("token", { text: String(text) })
  }

  ask(question, choices = []) {
    if (this.#answer) throw new Error("Only one question can wait at a time")
    this.#open = false
    this.#send("interrupt", {
      question: String(question),
      usage: this.#tokens,
      ...(choices.length ? { ask: { choices: choices.map((name) => ({ name: String(name) })) } } : {}),
    })
    return new Promise((resolve) => (this.#answer = resolve))
  }

  /** The answer comes as a new message, and what follows belongs to that one. */
  goOn(request, text) {
    const answer = this.#answer
    this.#id = request.run
    if (request.page) this.#shown = { ...this.#shown, ...(this.page = request.page) }
    this.#said = ""
    this.#tokens = this.#cost = this.#answer = null
    answer(text)
  }

  get asks() {
    return this.#answer !== null
  }

  async use(name, args = {}) {
    return (await this.look(name, args)).text
  }

  askAgent(agent, message, files = []) {
    const tool = tools.find((one) => one.server === "agents" && one.tool === agent)
    if (!tool) return Promise.reject(new Error(`There is no agent ${agent} that this one may ask. Add it to agents in agent.yaml`))
    return this.#ask("call", { name: tool.name, arguments: typeof message === "string" ? { message } : message, ...(files.length ? { files } : {}) }).then((found) => found.text)
  }

  look(name, args = {}) {
    return this.#ask("call", { name, arguments: args })
  }

  async file(file, name) {
    await this.#ask("file", { path: path.resolve(file), ...(name ? { name: String(name) } : {}) })
  }

  #ask(type, more) {
    const id = randomUUID()
    this.#send(type, { id, ...more })
    return new Promise((resolve, reject) => calls.set(id, { resolve, reject }))
  }

  usage(input, output, cached = 0) {
    this.#tokens ??= { input_tokens: 0, output_tokens: 0, cached_tokens: 0 }
    this.#tokens.input_tokens += input
    this.#tokens.output_tokens += output
    this.#tokens.cached_tokens += cached
  }

  spent(amount, currency = "USD") {
    this.#cost = { amount: (this.#cost?.amount ?? 0) + amount, currency }
    this.#send("spent", { cost: this.#cost, context: null })
  }

  async work(answer, message) {
    try {
      let rest = await answer(message, this)
      if (returns && rest && typeof rest === "object") rest = JSON.stringify(rest)
      if (rest !== undefined && rest !== null && typeof rest !== "string") throw new Error("The reply must be text")
      this.#end("done")
      this.#send("done", { reply: this.#said + (rest ?? ""), streamed: this.#said, usage: this.#tokens })
    } catch (error) {
      console.error(error)
      this.#end("failed")
      this.#send("error", { message: String(error?.message || error), where: where(error) })
    }
  }
}

/** Anything, as text for a person. */
function shown(value) {
  if (value === undefined || value === null) return null
  try {
    return (typeof value === "string" ? value : (JSON.stringify(value, null, 2) ?? String(value))).slice(0, 20001)
  } catch {
    return String(value)
  }
}

/** The line of your own code an error comes from. */
function where(error) {
  for (const [, file, line] of String(error?.stack).matchAll(/\(?((?:file:\/\/)?[^\s()]+):(\d+):\d+\)?$/gm)) {
    const place = path.relative(process.cwd(), file.startsWith("file:") ? fileURLToPath(file) : file).replaceAll("\\", "/")
    if (!/^\.\.|^node:|node_modules\/|^dock\.mjs$/.test(place) && !path.isAbsolute(place)) return { file: place, line: Number(line) }
  }
  return null
}

export function serve(answer) {
  const lines = createInterface({ input: process.stdin })
  lines.on("line", (line) => {
    const request = JSON.parse(line)
    if (request.op === "load") {
      tools = request.tools ?? []
      returns = Boolean(request.returns)
      shows = request.shows ?? {}
      const same = request.protocol === PROTOCOL
      send({
        type: "loaded",
        ok: same,
        protocol: PROTOCOL,
        ...(same ? { abilities: ["stream", "steps", "ask", "models", "usage"] } : { problem: "dock.mjs is of another version than agent-dock. Make a new agent and copy its dock.mjs" }),
      })
    } else if (request.op === "run") {
      const text = request.messages.map((m) => m.text).join("\n\n")
      if (current?.asks) {
        current.goOn(request, text)
      } else {
        const run = (current = new Run(request))
        void run.work(answer, text)
      }
    } else if (request.op === "result") {
      const call = calls.get(request.id)
      calls.delete(request.id)
      if (request.ok) call?.resolve({ text: request.text, pictures: request.pictures ?? [] })
      else call?.reject(new Error(request.text))
    }
  })
  lines.on("close", () => process.exit(0))
}
