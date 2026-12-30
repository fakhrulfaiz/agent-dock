// Talks AG-UI with the agent of this address: one POST, then events until the run ends.
export type Given = { name: string; type: string; address: string }
export type Line = {
  id: string
  role: "user" | "assistant" | "file" | "problem"
  text: string
  file?: Given
}
export type Question = { id: string; choices: string[] }
export type Talk = {
  thread: string
  lines: Line[]
  question: Question | null
  running: boolean
}

// `crypto.randomUUID` is missing at an address without https.
export const newId = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (one) =>
    one.toString(16).padStart(2, "0")
  ).join("")

const KEY = `chat ${location.pathname}`
export const fresh = (): Talk => ({
  thread: newId(),
  lines: [],
  question: null,
  running: false,
})
export const load = (): Talk => {
  try {
    const kept = JSON.parse(localStorage.getItem(KEY) ?? "null") as Talk | null
    return kept?.thread ? kept : fresh()
  } catch {
    return fresh()
  }
}
export const keep = (talk: Talk) => {
  try {
    localStorage.setItem(KEY, JSON.stringify(talk))
  } catch {
    // Without storage the conversation ends with the tab.
  }
}

export class Refused extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

export async function ask(path: string, body?: unknown, signal?: AbortSignal) {
  let response: Response
  try {
    response = await fetch(`.dock/${path}`, {
      signal,
      ...(body === undefined
        ? {}
        : {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify(body),
          }),
    })
  } catch {
    throw new Refused("No connection", 0)
  }
  if (!response.ok) {
    const said = await response.json().catch(() => ({}))
    throw new Refused(said.error || "Something went wrong", response.status)
  }
  return response
}

const partOf = (file: File) =>
  new Promise<unknown>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () =>
      resolve({
        type: "document",
        source: {
          type: "data",
          value: String(reader.result).split(",")[1] ?? "",
          mimeType: file.type || "application/octet-stream",
        },
        metadata: { filename: file.name },
      })
    reader.onerror = () =>
      reject(new Refused(`${file.name} could not be read`, 0))
    reader.readAsDataURL(file)
  })

type FileSaid = { name: string; type: string; url: string }
const given = ({ name, type, url }: FileSaid): Line => {
  const [run, id] = url.split("/").slice(-2)
  return {
    id,
    role: "file",
    text: name,
    file: { name, type, address: `.dock/attachments/${run}/${id}` },
  }
}

export type Change = (change: (talk: Talk) => Talk) => void

const put = (talk: Talk, line: Line): Talk => ({
  ...talk,
  lines: talk.lines.some((one) => one.id === line.id)
    ? talk.lines.map((one) => (one.id === line.id ? line : one))
    : [...talk.lines, line],
})

/** After a lost connection or a reload: the agent went on, so ask how it ended. */
export async function missed(
  thread: string,
  change: Change,
  signal: AbortSignal
) {
  for (;;) {
    const found = await (
      await ask(`conversations/${thread}/result`, undefined, signal)
    ).json()
    if (found.state !== "running") {
      change((talk) => {
        const last = talk.lines.at(-1) // perhaps the beginning of the reply
        const id = last?.role === "assistant" ? last.id : newId()
        let next: Talk
        if (found.state === "completed")
          next = put(talk, { id, role: "assistant", text: wordsOf(found.output) })
        else if (found.state === "input_required")
          next = {
            ...put(talk, {
              id: found.question_id,
              role: "assistant",
              text: found.question,
            }),
            question: { id: found.question_id, choices: found.choices ?? [] },
          }
        else
          next = put(talk, {
            id: newId(),
            role: "problem",
            text: found.problem ?? "Stopped",
          })
        return (found.files ?? []).map(given).reduce(put, next)
      })
      return
    }
    await new Promise((done) => setTimeout(done, 1000))
    if (signal.aborted) return
  }
}

const wordsOf = (output: unknown) =>
  typeof output === "string"
    ? output
    : `\`\`\`json\n${JSON.stringify(output, null, 2)}\n\`\`\``

/** Sends what is new, and follows the reply. */
export async function run(
  thread: string,
  sent: { id: string; text: string; files: File[]; answers?: string },
  change: Change,
  signal: AbortSignal
) {
  const parts = await Promise.all(sent.files.map(partOf))
  const response = await ask(
    "ag-ui",
    {
      threadId: thread,
      runId: newId(),
      messages: sent.answers
        ? []
        : [
            {
              id: sent.id,
              role: "user",
              content: parts.length
                ? [{ type: "text", text: sent.text }, ...parts]
                : sent.text,
            },
          ],
      tools: [],
      context: [],
      ...(sent.answers && {
        resume: [
          {
            interruptId: sent.answers,
            status: "resolved",
            payload: sent.text,
          },
        ],
      }),
    },
    signal
  )
  const reader = response
    .body!.pipeThrough(new TextDecoderStream())
    .getReader()
  let rest = ""
  let ended = false
  try {
    for (;;) {
      const part = await reader.read()
      if (part.done) break
      const events = (rest + part.value).split(/\r?\n\r?\n/)
      rest = events.pop() ?? ""
      for (const text of events) {
        if (!text.startsWith("data: ")) continue
        const event = JSON.parse(text.slice(6))
        ended ||= event.type === "RUN_FINISHED" || event.type === "RUN_ERROR"
        change((talk) => take(talk, event))
      }
    }
  } catch (error) {
    if (signal.aborted) throw error
  }
  if (!ended) await missed(thread, change, signal)
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
function take(talk: Talk, event: any): Talk {
  const line = (id: string) => talk.lines.find((one) => one.id === id)
  switch (event.type) {
    case "TEXT_MESSAGE_CONTENT":
      return put(talk, {
        id: event.messageId,
        role: "assistant",
        text: (line(event.messageId)?.text ?? "") + event.delta,
      })
    case "MESSAGES_SNAPSHOT": {
      const last = event.messages.at(-1)
      return last?.role === "assistant" && last.content
        ? put(talk, { id: last.id, role: "assistant", text: last.content })
        : talk
    }
    case "CUSTOM":
      if (event.name === "file") return put(talk, given(event.value))
      if (event.name === "file_left_out")
        return put(talk, {
          id: newId(),
          role: "problem",
          text: `${event.value.name}: ${event.value.reason}`,
        })
      return talk
    case "RUN_ERROR":
      return put(talk, { id: newId(), role: "problem", text: event.message })
    case "RUN_FINISHED": {
      if (event.outcome?.type === "cancelled")
        return put(talk, { id: newId(), role: "problem", text: "Stopped" })
      if (event.outcome?.type !== "interrupt") return talk
      const [asked] = event.outcome.interrupts
      return {
        ...put(talk, { id: asked.id, role: "assistant", text: asked.message }),
        question: { id: asked.id, choices: asked.responseSchema?.enum ?? [] },
      }
    }
  }
  return talk
}
