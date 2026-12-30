// The conversation with one agent. It goes on while another agent is open.
import { inBase64 } from "./attachments"
import { cancelTask, get, messageOf, newId, of, rpc } from "./api"
import { pauses } from "./pauses"
import type {
  Usage,
  Ask,
  Origin,
  OtherRun,
  PlanEntry,
  RunFile,
  RunState,
  Spent,
  Step,
  WholeRun,
  Where,
} from "./types"
import { Watched } from "./watched"

export type Turn = {
  id: string
  task?: string // of a message sent from this page, whose run has another id
  said: string
  from: Origin | null // the earlier run whose rest this is
  steps: Step[]
  told: string[] // ids of the steps the agent itself tells about, not those inside them
  plan: PlanEntry[] | null
  thoughts: string // what its model thinks before it answers; only while the page is open
  thinking: boolean
  answer: string
  question: string
  ask: Ask | null
  asked: "open" | "sending" | "closed" | null // where an open question with choices is
  problem: string
  where: Where | null
  state: RunState
  started: number
  seconds?: number
  usage?: Usage
  spent?: Spent | null
  files: RunFile[] // of the message, and given by the agent
  sending: File[] // of the message, until the service has them
}

type Part = { text?: string }
type Event = {
  error?: { message: string }
  result: {
    task?: { id: string }
    artifactUpdate?: {
      append?: boolean
      artifact: { parts: Part[] }
      metadata?: { file?: RunFile }
    }
    statusUpdate?: {
      status: { state: string; message?: { parts: Part[] } }
      metadata?: {
        plan?: PlanEntry[]
        files?: RunFile[] // that its code wrote
        node?: Partial<Step> & { id: string }
        step?: string
        usage?: Turn["usage"]
        spent?: Spent
        thought?: string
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

// The id of the open conversation with each agent, so a reload goes on with it. What was said stays in the service.
const KEY = "agent-dock-chat-"
export const remembered = {
  get(agent: string) {
    try {
      return sessionStorage.getItem(KEY + agent)
    } catch {
      return null
    }
  },
  set(agent: string, context: string | null) {
    try {
      if (context) sessionStorage.setItem(KEY + agent, context)
      else sessionStorage.removeItem(KEY + agent)
    } catch {
      // Then a reload starts a new conversation.
    }
  },
  clear() {
    try {
      for (const key of Object.keys(sessionStorage))
        if (key.startsWith(KEY)) sessionStorage.removeItem(key)
    } catch {
      // Nothing was kept.
    }
  },
}

/** A turn as it was, from what the service keeps of its run. */
function turnOf(run: WholeRun, open: boolean): Turn {
  const state = run.status as RunState
  const text = run.output ?? ""
  return {
    id: run.id,
    task: run.task,
    said: run.message,
    from: run.origin,
    steps: run.steps,
    told: run.steps.filter((s) => !s.path.includes(":")).map((s) => s.id),
    plan: null,
    thoughts: "",
    thinking: false,
    answer: state === "completed" ? text : "",
    question: state === "input_required" ? (run.ask?.text ?? text) : "",
    ask: run.ask,
    asked: run.ask ? (open ? "open" : "closed") : null,
    problem: state === "failed" ? text || "Failed" : "",
    where: run.where,
    state,
    started: run.started,
    seconds: run.ended === null ? undefined : run.ended - run.started,
    usage: run.usage ?? undefined,
    spent: run.spent,
    files: run.files.map((file) => ({ ...file, run: run.id })),
    sending: [],
  }
}

/** A message that waits until the agent is done. */
export type Queued = {
  id: string
  said: string
  files: File[]
  model: string | null
  settings: Settings
}

/** How a coding agent does a message. */
type Settings = { effort?: string; plan?: boolean }

const EFFORT = "agent-dock-effort-"

export class Chat extends Watched {
  queue: Queued[] = []
  /** Other work that needs this conversation, such as a repair in several tries: how to stop it. */
  held: () => (() => Promise<void>) | null = () => null
  private pressed = false // the first of the queue goes whatever became of the message before it
  turns: Turn[] = []
  draft = ""
  files: File[] = [] // that go with the next message
  more: Record<string, { is: unknown }> = {} // other fields of the state that go with it
  model: string | null = null
  effort: string | null // null: as its program has it
  plan = false // it plans first, until a plan is accepted
  busy = false
  stopping = false
  task: string | null = null
  loading = false
  problem = "" // why an earlier conversation could not be opened
  context = newId()
  readonly agent: string // its id, with /ask for its coding agent
  private readonly refresh: () => void

  constructor(agent: string, refresh: () => void) {
    super()
    this.agent = agent
    this.refresh = refresh
    try {
      this.effort = localStorage.getItem(EFFORT + agent)
    } catch {
      this.effort = null
    }
    const before = remembered.get(agent)
    if (before) void this.resume(before)
  }

  fill(name: string, value: { is: unknown } | null) {
    this.more = { ...this.more }
    if (value) this.more[name] = value
    else delete this.more[name]
    this.changed()
  }

  /** Goes on with an earlier conversation, one of another client too. */
  async resume(context: string) {
    if (this.busy) return
    const turns = this.turns
    // What waits is meant for this conversation. The tries of a repair are several.
    if (this.context !== context && !this.held()) this.queue = []
    this.context = context
    Object.assign(this, { loading: true, problem: "" })
    this.changed()
    try {
      let going = true
      while (going && this.context === context) {
        const { runs, waiting } = await get<{
          runs: WholeRun[]
          waiting: boolean
        }>(of(this.agent, `/conversations/${encodeURIComponent(context)}`))
        if (this.context !== context) return
        const last = runs.at(-1)
        going = last?.status === "running"
        // While it runs, its steps are only in the list of what runs now.
        const live = going
          ? await get<{ runs: OtherRun[]; asks: OtherRun[] }>("/runs").then(
              ({ runs, asks }) =>
                [...runs, ...asks].find((r) => r.task === last!.task)
            )
          : undefined
        this.turns = runs.map((run) =>
          turnOf(
            run === last && live ? { ...run, steps: live.steps } : run,
            run === last && waiting
          )
        )
        const done = this.busy && !going
        this.loading = false
        this.busy = going
        this.task = going ? last!.task : null
        if (!going) this.stopping = false
        this.changed()
        if (runs.length) remembered.set(this.agent, context)
        if (done) this.refresh()
        if (!going) this.next()
        if (going) await new Promise((next) => setTimeout(next, 1000))
      }
    } catch (error) {
      if (this.context !== context) return
      if (!this.turns.length) this.turns = turns
      this.problem = messageOf(error)
      Object.assign(this, { loading: false, busy: false, task: null })
      this.changed()
    }
  }

  get last() {
    return this.turns.at(-1)
  }

  write(draft: string) {
    this.draft = draft
    this.changed()
  }

  attach(files: File[]) {
    this.files = files
    this.changed()
  }

  choose(model: string) {
    this.model = model
    this.changed()
  }

  chooseEffort(effort: string | null) {
    this.effort = effort
    try {
      if (effort) localStorage.setItem(EFFORT + this.agent, effort)
      else localStorage.removeItem(EFFORT + this.agent)
    } catch {
      // Then it is chosen until the page is loaded again.
    }
    this.changed()
  }

  planFirst(plan: boolean) {
    this.plan = plan
    this.changed()
  }

  private get settings(): Settings {
    return {
      ...(this.effort && { effort: this.effort }),
      ...(this.plan && { plan: true }),
    }
  }

  restart() {
    if (this.busy) return
    this.queue = []
    this.context = newId()
    this.turns = []
    this.problem = ""
    remembered.set(this.agent, null)
    this.changed()
  }

  async cancel() {
    const turn = this.last
    if (!this.task || !turn) return
    this.stopping = true
    this.changed()
    try {
      await cancelTask(this.agent, this.task)
    } catch (error) {
      this.stopping = false
      turn.problem = messageOf(error)
      this.changed()
    }
  }

  /** Answers a question by the name of a choice, so any other client can do the same. Several, or own words, go as they are. */
  async answer(given: number | string, model = this.model) {
    const turn = this.last
    if (!turn?.ask || turn.asked !== "open") return
    this.model = model
    const { choices } = turn.ask
    const same = new Set(choices.map((c) => c.name)).size < choices.length
    const words =
      typeof given === "string"
        ? given
        : same
          ? String(given + 1)
          : choices[given].name
    if (
      turn.ask.plan !== undefined &&
      typeof given === "number" &&
      choices[given].kind?.startsWith("allow")
    )
      this.plan = false
    turn.asked = "sending"
    this.changed()
    try {
      // A late press must not reach the agent as a new message.
      const { waiting } = await get<{ waiting: boolean }>(
        of(this.agent, `/contexts/${encodeURIComponent(this.context)}`)
      )
      if (this.last !== turn) return
      turn.asked = "closed"
      if (waiting) return this.send(words)
      turn.problem = "This question is closed. Nothing was allowed"
    } catch (error) {
      turn.asked = "open"
      turn.problem = messageOf(error)
    }
    this.changed()
  }

  /** Runs a step of an earlier run again, and those after it, in a new conversation. With `state`: goes on after that step, with these fields changed. */
  async again(run: WholeRun, step: Step, state?: Record<string, unknown>) {
    if (this.busy || this.loading) return
    // A run that went on after a question has the answer as its message. The one that asked first has the message.
    const { runs } = await get<{ runs: WholeRun[] }>(
      of(this.agent, `/conversations/${encodeURIComponent(run.context)}`)
    )
    let first = run
    for (const one of runs.filter((r) => r.started < run.started).reverse()) {
      if (one.status !== "input_required") break
      first = one
    }
    this.restart()
    void this.send(
      first.message,
      run.model,
      [],
      {
        run: run.id,
        context: run.context,
        step: step.name,
        ...(state && { changed: Object.keys(state) }),
      },
      {
        run: run.id,
        step: step.id,
        ...(state && { state: JSON.stringify(state) }),
      }
    )
  }

  async send(
    given?: string,
    model: string | null = this.model,
    files: File[] = given === undefined ? this.files : [],
    from: Origin | null = null,
    again: { run: string; step: string; state?: string } | null = null,
    settings = this.settings
  ) {
    const said = given ?? this.draft.trim()
    const answers = !this.busy && this.last?.state === "input_required"
    if (given === undefined && (this.busy || (this.held() && !answers))) {
      if (!(said || files.length)) return
      this.queue = [
        ...this.queue,
        { id: newId(), said, files, model, settings },
      ]
      Object.assign(this, { draft: "", files: [] })
      this.changed()
      return
    }
    if (!(said || files.length) || this.busy || this.loading) return
    remembered.set(this.agent, this.context)
    const before = this.last
    if (before?.asked) before.asked = "closed"
    const filled = Object.entries(this.more)
    const more =
      filled.length && !again && before?.state !== "input_required"
        ? JSON.stringify(
            Object.fromEntries(filled.map(([name, { is }]) => [name, is]))
          )
        : null
    if (more) this.more = {}
    if (given === undefined) Object.assign(this, { draft: "", files: [] })
    const turn: Turn = {
      id: newId(),
      said,
      // An answer to one node alone still belongs to that.
      from:
        from ??
        (before?.state === "input_required" && before.from?.only
          ? before.from
          : null),
      steps: [],
      told: [],
      plan: null,
      thoughts: "",
      thinking: false,
      answer: "",
      question: "",
      ask: null,
      asked: null,
      problem: "",
      where: null,
      state: "running",
      started: now(),
      files: [],
      sending: files,
    }
    this.turns = [...this.turns, turn]
    Object.assign(this, { busy: true, stopping: false, task: null })
    this.changed()
    this.refresh() // so the list and the header know it too
    try {
      const message = {
        messageId: newId(),
        contextId: this.context,
        role: "ROLE_USER",
        parts: [
          { text: said },
          ...(await Promise.all(
            files.map(async (file) => ({
              raw: await inBase64(file),
              filename: file.name,
              mediaType: file.type,
            }))
          )),
        ],
        metadata: {
          ...(model && { model }),
          ...(again && { again }),
          ...(before?.state !== "input_required" &&
            Object.keys(settings).length > 0 && { settings }),
          ...pauses.sent(this.agent),
          ...(more && { more }),
        },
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
    this.refresh()
    this.next()
  }

  /** Sends the first message that waits, when the one before it went well or a person pressed Send now. */
  next(pressed = false) {
    this.pressed ||= pressed
    const [first, ...rest] = this.queue
    if (!first) this.pressed = false
    if (!first || this.busy || this.loading || this.held()) return
    const state = this.last?.state
    if (state === "input_required") this.pressed = false
    if (!this.pressed && state !== "completed") return
    this.pressed = false
    this.queue = rest
    void this.send(
      first.said,
      first.model,
      first.files,
      null,
      null,
      first.settings
    )
  }

  /** Stops what runs, and sends this one. */
  async sendNow(id: string) {
    const item = this.queue.find((q) => q.id === id)
    if (!item) return
    this.queue = [item, ...this.queue.filter((q) => q !== item)]
    this.pressed = true
    this.changed()
    const stop = this.held()
    if (!stop) {
      if (this.busy) await this.cancel()
    } else
      try {
        await stop()
      } catch (error) {
        this.pressed = false
        this.problem = messageOf(error)
        this.changed()
      }
    this.next()
  }

  /** Back in the box, to change it. */
  takeBack(id: string) {
    const item = this.queue.find((q) => q.id === id)
    if (!item) return
    this.draft = [item.said, this.draft].filter((t) => t.trim()).join("\n\n")
    this.files = [...item.files, ...this.files]
    this.unqueue(id)
  }

  unqueue(id: string) {
    this.queue = this.queue.filter((q) => q.id !== id)
    this.changed()
  }

  /** Takes in one event; says whether more will come. */
  private take(turn: Turn, result: Event["result"]): boolean {
    if (result.task) this.task = turn.task = result.task.id
    if (result.artifactUpdate) {
      const { append, artifact, metadata } = result.artifactUpdate
      if (metadata?.file) {
        turn.files = [...turn.files, metadata.file]
        return true
      }
      turn.thinking = false
      turn.answer = (append ? turn.answer : "") + textOf(artifact.parts)
    }
    if (!result.statusUpdate) return true
    const { status, metadata: meta } = result.statusUpdate
    if (meta?.plan) turn.plan = meta.plan
    if (meta?.files) turn.files = [...turn.files, ...meta.files]
    if (meta?.thought) {
      turn.thoughts +=
        (turn.thinking || !turn.thoughts ? "" : "\n\n") + meta.thought
      turn.thinking = true
    } else turn.thinking = false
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
    turn.spent = meta?.spent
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
