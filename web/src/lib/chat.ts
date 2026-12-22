// The conversation with one agent. It goes on while another agent is open.
import { get, messageOf, newId, of, rpc } from "./api"
import type { Ask, PlanEntry, RunState, Step, Where } from "./types"
import { Watched } from "./watched"

export type Turn = {
  id: string
  said: string
  steps: Step[]
  told: string[] // ids of the steps the agent itself tells about, not those inside them
  plan: PlanEntry[] | null
  answer: string
  question: string
  ask: Ask | null
  asked: "open" | "sending" | "closed" | null // where an open question with choices is
  problem: string
  where: Where | null
  state: RunState
  started: number
  seconds?: number
  usage?: { input_tokens: number; output_tokens: number }
}

type Part = { text?: string }
type Event = {
  error?: { message: string }
  result: {
    task?: { id: string }
    artifactUpdate?: { append?: boolean; artifact: { parts: Part[] } }
    statusUpdate?: {
      status: { state: string; message?: { parts: Part[] } }
      metadata?: {
        plan?: PlanEntry[]
        node?: Partial<Step> & { id: string }
        step?: string
        usage?: Turn["usage"]
        ask?: Ask
        where?: Where
      }
    }
  }
}

async function* events(response: Response): AsyncGenerator<Event> {
  if (!response.headers.get("content-type")?.includes("event-stream")) {
    yield await response.json()
    return
  }
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ""
  for (;;) {
    const { done, value } = await reader.read()
    if (done) return
    buffer += value
    const lines = buffer.split("\n")
    buffer = lines.pop()!
    for (const line of lines)
      if (line.startsWith("data:")) yield JSON.parse(line.slice(5))
  }
}

const textOf = (parts?: Part[]) =>
  (parts ?? []).map((p) => p.text ?? "").join("")
const now = () => Date.now() / 1000

export class Chat extends Watched {
  turns: Turn[] = []
  draft = ""
  model: string | null = null
  busy = false
  stopping = false
  task: string | null = null
  private context = newId()
  private readonly agent: string
  private readonly ended: () => void

  constructor(agent: string, ended: () => void) {
    super()
    this.agent = agent
    this.ended = ended
  }

  get last() {
    return this.turns.at(-1)
  }

  write(draft: string) {
    this.draft = draft
    this.changed()
  }

  choose(model: string) {
    this.model = model
    this.changed()
  }

  restart() {
    if (this.busy) return
    this.context = newId()
    this.turns = []
    this.changed()
  }

  async cancel() {
    const turn = this.last
    if (!this.task || !turn) return
    this.stopping = true
    this.changed()
    try {
      const { error } = await (
        await rpc(this.agent, "CancelTask", { id: this.task })
      ).json()
      if (error) throw new Error(error.message)
    } catch (error) {
      this.stopping = false
      turn.problem = messageOf(error)
      this.changed()
    }
  }

  /** Answers a question by the name of a choice, so any other client can do the same. */
  async answer(index: number) {
    const turn = this.last
    if (!turn?.ask || turn.asked !== "open") return
    const { choices } = turn.ask
    const same = new Set(choices.map((c) => c.name)).size < choices.length
    turn.asked = "sending"
    this.changed()
    try {
      // A late press must not reach the agent as a new message.
      const { waiting } = await get<{ waiting: boolean }>(
        of(this.agent, `/contexts/${encodeURIComponent(this.context)}`)
      )
      if (this.last !== turn) return
      turn.asked = "closed"
      if (waiting)
        return this.send(same ? String(index + 1) : choices[index].name)
      turn.problem = "This question is closed. Nothing was allowed"
    } catch (error) {
      turn.asked = "open"
      turn.problem = messageOf(error)
    }
    this.changed()
  }

  async send(given?: string, model: string | null = this.model) {
    const said = given ?? this.draft.trim()
    if (!said || this.busy) return
    const before = this.last
    if (before?.asked) before.asked = "closed"
    if (given === undefined) this.draft = ""
    const turn: Turn = {
      id: newId(),
      said,
      steps: [],
      told: [],
      plan: null,
      answer: "",
      question: "",
      ask: null,
      asked: null,
      problem: "",
      where: null,
      state: "running",
      started: now(),
    }
    this.turns = [...this.turns, turn]
    Object.assign(this, { busy: true, stopping: false, task: null })
    this.changed()
    try {
      const message = {
        messageId: newId(),
        contextId: this.context,
        role: "ROLE_USER",
        parts: [{ text: said }],
        metadata: model ? { model } : undefined,
      }
      const response = await rpc(this.agent, "SendStreamingMessage", {
        message,
      })
      for await (const event of events(response)) {
        if (event.error) throw new Error(event.error.message)
        const more = this.take(turn, event.result)
        this.changed()
        if (!more) break
      }
      if (turn.state === "running") throw new Error("The connection was lost")
    } catch (error) {
      turn.state = "failed"
      turn.problem = messageOf(error)
    }
    this.close(turn)
    Object.assign(this, { busy: false, stopping: false, task: null })
    this.changed()
    this.ended()
  }

  /** Takes in one event; says whether more will come. */
  private take(turn: Turn, result: Event["result"]): boolean {
    if (result.task) this.task = result.task.id
    if (result.artifactUpdate) {
      const { append, artifact } = result.artifactUpdate
      turn.answer = (append ? turn.answer : "") + textOf(artifact.parts)
    }
    if (!result.statusUpdate) return true
    const { status, metadata: meta } = result.statusUpdate
    if (meta?.plan) turn.plan = meta.plan
    if (meta?.node) {
      const { node } = meta
      const known = turn.steps.findIndex((s) => s.id === node.id)
      if (known >= 0)
        turn.steps = turn.steps.with(known, { ...turn.steps[known], ...node })
      else if (node.name)
        turn.steps = [...turn.steps, { ...(node as Step), since: now() }]
      if (meta.step && !turn.told.includes(node.id))
        turn.told = [...turn.told, node.id]
    }
    const state = status.state.replace("TASK_STATE_", "").toLowerCase()
    if (state === "submitted" || state === "working") return true
    const words = textOf(status.message?.parts)
    turn.state = ({ canceled: "cancelled", rejected: "failed" }[state] ??
      state) as RunState
    turn.usage = meta?.usage
    if (turn.state === "input_required") {
      turn.question = meta?.ask?.text ?? words
      turn.ask = meta?.ask ?? null
      turn.asked = meta?.ask ? "open" : null
    }
    if (turn.state === "failed") {
      turn.problem = words || "Failed"
      turn.where = meta?.where ?? null
    }
    return false
  }

  /** Nothing of a turn that ended is still running. */
  private close(turn: Turn) {
    turn.seconds = now() - turn.started
    const state = ({
      cancelled: "stopped",
      failed: "failed",
      input_required: "waiting",
    }[turn.state as string] ?? "done") as Step["state"]
    turn.steps = turn.steps.map((s) =>
      s.state === "running"
        ? { ...s, state, seconds: now() - (s.since ?? s.started) }
        : s
    )
  }
}

/** Messages with what followed, over the questions in between. */
export function wholeTurns(turns: Turn[]) {
  const whole: Pick<Turn, "id" | "said" | "steps" | "plan" | "state">[] = []
  for (const turn of turns) {
    const open = whole.at(-1)
    if (open?.state !== "input_required") {
      whole.push({ ...turn })
      continue
    }
    const steps = new Map([...open.steps, ...turn.steps].map((s) => [s.id, s]))
    open.steps = [...steps.values()]
    open.plan = turn.plan ?? open.plan
    open.state = turn.state
  }
  return whole
}
