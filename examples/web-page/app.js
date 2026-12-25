// Talks AG-UI 1.0 with an agent, without a library: one POST, then events until the run ends.
const byId = (id) => document.getElementById(id)
const newId = () => crypto.randomUUID()

// The conversation stays in this tab, so a reload finds it again.
const kept = JSON.parse(sessionStorage.getItem("talk") ?? "null") ?? { thread: newId(), messages: [], running: false }
const keep = () => sessionStorage.setItem("talk", JSON.stringify(kept))
let question = null // what the agent asked and nobody answered
let calls = {} // tools the agent wants this page to carry out, by id

// What this page can do for an agent that has it under `page_tools` in agent.yaml. What it returns goes back to the agent.
const pageTools = {
  show_note: ({ text }) => {
    byId("note").textContent = text
    byId("note").hidden = false
    return "The person sees the note now"
  },
}

// Fields under `page_state` in agent.yaml that a person can change here. They go to the agent with the next message.
const canChange = ["days", "city"]

/** The fields that agent.yaml names under `shows` and `page_state`. */
function showState() {
  const lines = Object.entries(kept.state ?? {}).map(([name, value]) => {
    const line = document.createElement("label")
    line.textContent = `${name}: `
    if (canChange.includes(name)) {
      const field = Object.assign(document.createElement("input"), { value: value ?? "", type: typeof value === "number" ? "number" : "text" })
      field.onchange = () => {
        kept.state[name] = typeof value === "number" ? Number(field.value) : field.value
        keep()
      }
      line.append(field)
    } else line.append(typeof value === "string" ? value : JSON.stringify(value))
    return line
  })
  byId("state").replaceChildren(...lines)
}

/** Shows a message, or its text as it is now. A file of the agent has an address. */
function show({ id, role, content, file }) {
  let line = document.querySelector(`[data-id="${CSS.escape(id)}"]`)
  if (!line) {
    line = document.createElement("li")
    line.dataset.id = id
    line.className = role === "user" ? "user" : role === "problem" ? "problem" : "agent"
    byId("talk").append(line)
  }
  line.textContent = content // never as HTML: it comes from a model
  if (file) line.replaceChildren(fileLink(content, file))
}

const PICTURES = ["image/png", "image/jpeg", "image/gif", "image/webp"]

function fileLink(name, { type, address }) {
  const link = Object.assign(document.createElement("a"), { href: address, download: name })
  if (PICTURES.includes(type)) link.append(Object.assign(document.createElement("img"), { src: address, alt: name }))
  else link.textContent = name
  return link
}

/** A file the agent gave. Its address needs the token, so the page asks our own server for it. */
function given({ name, type, url }) {
  const [run, id] = url.split("/").slice(-2)
  add({ id, role: "file", content: name, file: { type, address: `api/file/${run}/${id}` } })
}

const inBase64 = (file) =>
  new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result.split(",")[1] ?? "")
    reader.onerror = () => reject(new Error(`${file.name} could not be read`))
    reader.readAsDataURL(file)
  })

const partOf = async (file) => ({
  type: "document",
  source: { type: "data", value: await inBase64(file), mimeType: file.type || "application/octet-stream" },
  metadata: { filename: file.name },
})

function add(message) {
  const known = kept.messages.find((one) => one.id === message.id)
  if (known) known.content = message.content
  else kept.messages.push(message)
  keep()
  show(message)
}

function busy(yes) {
  kept.running = yes
  keep()
  byId("send").disabled = yes
  byId("stop").hidden = !yes
  if (!yes) byId("steps").replaceChildren()
}

/** The buttons of a question, or a field when any text will do. */
function ask(asked) {
  question = asked
  kept.asked = Boolean(asked)
  keep()
  const form = byId("answer")
  form.replaceChildren()
  form.hidden = !asked
  byId("ask").hidden = Boolean(asked)
  if (!asked) return
  const choices = asked.responseSchema?.enum ?? []
  for (const choice of choices) {
    const button = document.createElement("button")
    button.type = "button"
    button.textContent = choice
    button.onclick = () => answer(choice)
    form.append(button)
  }
  if (!choices.length) {
    const field = Object.assign(document.createElement("input"), { required: true, ariaLabel: "Your answer" })
    const button = Object.assign(document.createElement("button"), { textContent: "Answer" })
    form.append(field, button)
    form.onsubmit = (event) => {
      event.preventDefault()
      answer(field.value)
    }
    field.focus()
  }
}

function answer(text) {
  const { id } = question
  add({ id: newId(), role: "user", content: text })
  ask(null)
  void run({ resume: [{ interruptId: id, status: "resolved", payload: text }] })
}

function take(event) {
  const step = (name) => [...byId("steps").children].find((line) => line.textContent === name)
  switch (event.type) {
    case "STEP_STARTED":
      byId("steps").append(Object.assign(document.createElement("li"), { textContent: event.stepName }))
      break
    case "STEP_FINISHED":
      step(event.stepName)?.remove()
      break
    case "TEXT_MESSAGE_START":
      add({ id: event.messageId, role: "assistant", content: "" })
      break
    case "TEXT_MESSAGE_CONTENT": {
      const message = kept.messages.find((one) => one.id === event.messageId)
      add({ ...message, content: message.content + event.delta })
      break
    }
    case "MESSAGES_SNAPSHOT": // the whole conversation as it is now
      event.messages.forEach(add)
      break
    case "CUSTOM":
      if (event.name === "file") given(event.value)
      break
    case "STATE_SNAPSHOT": // the fields that agent.yaml names under `shows`
      kept.state = event.snapshot
      keep()
      showState()
      break
    case "REASONING_MESSAGE_START": // what the model thinks, with `reasoning: true` under `shows`
      byId("thoughts").hidden = false
      byId("thought").textContent = ""
      break
    case "REASONING_MESSAGE_CONTENT":
      byId("thought").textContent += event.delta
      break
    case "TOOL_CALL_START":
      calls[event.toolCallId] = { name: event.toolCallName, given: "" }
      break
    case "TOOL_CALL_ARGS":
      calls[event.toolCallId].given += event.delta
      break
    case "TOOL_CALL_RESULT": // the agent did this one itself
      add({ id: event.toolCallId, role: "assistant", content: `${calls[event.toolCallId].name} ${calls[event.toolCallId].given}` })
      break
    case "RUN_ERROR":
      show({ id: newId(), role: "problem", content: event.message })
      break
    case "RUN_FINISHED":
      if (event.outcome?.type === "interrupt") {
        const [asked] = event.outcome.interrupts
        add({ id: asked.id, role: "assistant", content: asked.message })
        ask(asked)
      } else if (event.outcome?.type === "cancelled") show({ id: newId(), role: "problem", content: "Stopped" })
  }
  return event.type === "RUN_FINISHED" || event.type === "RUN_ERROR"
}

const tools = Object.keys(pageTools).map((name) => ({ name, description: "", parameters: {} })) // which ones this page has

/** Carries out what the agent wants from this page, and tells it what came of it. */
function carryOut(id, name, given) {
  try {
    if (!pageTools[name]) throw new Error("This page cannot do that")
    return { id: newId(), role: "tool", toolCallId: id, content: pageTools[name](given) }
  } catch (error) {
    return { id: newId(), role: "tool", toolCallId: id, content: "", error: error.message }
  }
}

/** What was said, for the agent. Files go only with the message they came with. */
const said = () => kept.messages.filter(({ role }) => role !== "file")

async function run(more = {}) {
  busy(true)
  let ended = false
  let waits = []
  calls = {}
  try {
    const response = await fetch("api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ threadId: kept.thread, runId: newId(), messages: said(), tools, context: [], state: kept.state ?? {}, ...more }),
    })
    if (!response.ok) throw new Error((await response.json()).error)
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
    let rest = ""
    for (let part = await reader.read(); !part.done; part = await reader.read()) {
      const events = (rest + part.value).split("\n\n")
      rest = events.pop()
      for (const text of events) {
        if (!text.startsWith("data: ")) continue
        const event = JSON.parse(text.slice(6))
        ended = take(event) || ended
        waits = event.outcome?.pendingToolCallIds ?? waits
      }
    }
    if (!ended) await missed()
  } catch (error) {
    show({ id: newId(), role: "problem", content: error.message })
  }
  if (waits.length) {
    const done = waits.map((id) => carryOut(id, calls[id].name, JSON.parse(calls[id].given)))
    return run({ messages: [...said(), ...done] })
  }
  busy(false)
}

/** After a lost connection or a reload: the agent went on, so ask how it ended. */
async function missed() {
  for (;;) {
    const response = await fetch(`api/result/${kept.thread}`)
    const found = await response.json()
    if (!response.ok) throw new Error(found.error)
    if (found.state !== "running") {
      const last = said().at(-1) // perhaps the beginning of the reply
      if (found.state === "completed") add({ id: last?.role === "assistant" ? last.id : newId(), role: "assistant", content: found.output })
      else if (found.page_tool) {
        const { id, name, arguments: given } = found.page_tool
        return run({ messages: [...said(), carryOut(id, name, given)] })
      } else if (found.state === "input_required") {
        add({ id: found.question_id, role: "assistant", content: found.question })
        ask({ id: found.question_id, responseSchema: found.choices.length ? { enum: found.choices } : {} })
      } else show({ id: newId(), role: "problem", content: found.problem ?? "Stopped" })
      found.files?.forEach(given)
      return
    }
    await new Promise((done) => setTimeout(done, 1000))
  }
}

byId("ask").onsubmit = async (event) => {
  event.preventDefault()
  const [text, files] = [byId("text").value, [...byId("files").files]]
  busy(true)
  try {
    const parts = await Promise.all(files.map(partOf))
    const message = { id: newId(), role: "user", content: [text, ...files.map((file) => file.name)].join("\n") }
    const before = said()
    add(message)
    event.target.reset()
    void run(parts.length ? { messages: [...before, { ...message, content: [{ type: "text", text }, ...parts] }] } : {})
  } catch (error) {
    busy(false)
    show({ id: newId(), role: "problem", content: error.message })
  }
}
byId("stop").onclick = () =>
  fetch("api/stop", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ conversation: kept.thread }) })

kept.messages.forEach(show)
showState()
if (kept.running || kept.asked) {
  busy(true)
  missed()
    .catch((error) => show({ id: newId(), role: "problem", content: error.message }))
    .finally(() => busy(false))
}
