// What the service has: its agents, what runs, and one conversation with each agent.
import { get, messageOf, of, session, token } from "./api"
import { offersOf, type Edited, type Editing, type Offers } from "./edits"
import type { Draft } from "./files"
import type { NewAgent } from "./new-agent"
import { Chat, remembered } from "./chat"
import { Improve } from "./improve"
import type {
  Agent,
  Inside,
  Kind,
  OpenQuestion,
  OtherRun,
  RunState,
  Provider,
  Starter,
  Step,
  Where,
  WholeRun,
} from "./types"
import { Watched } from "./watched"

/** Small preferences of this browser. */
export const kept = {
  get(name: string) {
    try {
      return localStorage.getItem(`agent-dock-${name}`)
    } catch {
      return null
    }
  },
  set(name: string, value: string) {
    try {
      localStorage.setItem(`agent-dock-${name}`, value)
    } catch {
      // Then it is only for this visit.
    }
  },
}

type Look = {
  version: string
  inside: Inside | null
  problem: string
  busy: boolean
  checked?: number // when a person asked to load it again
}

/** What can be changed on the picture of an agent, for one version of its files. */
type Bench = {
  version: string
  offers: Offers | null
  problem: string // why it can only be changed in the code
  editing: Editing | null
  done: { edited: Edited; words: string } | null // the last change, to undo it
}

/** What is typed in the settings of an agent, and what they were when it began. */
export type Form = {
  loaded: { agent: Agent; inside: Inside; version: string }
  values: Record<string, string>
}

/** How an agent's graph was left. */
export type Board = {
  view?: { x: number; y: number; zoom: number }
  picked: string | null
}

/** An earlier run, shown on the graph until the next message. */
export type Pinned = {
  steps: Step[]
  state: RunState
  started: number
  seconds: number
  turns: number // how long the conversation was
  problem: string
  where: Where | null
}

/** `off`: why it cannot be chosen here. */
type Place = { id: string; name: string; off?: string | null }

class Dock extends Watched {
  agents: Agent[] = []
  runs: OtherRun[] = []
  questions: OpenQuestion[] = []
  kinds: Record<string, Kind> = {}
  starters: Starter[] = []
  connections: Provider[] = []
  places: Place[] = [] // where an agent can run, besides this computer
  canEdit = false
  fileBytes = 0 // the largest file of a message
  agentsDir = "" // the full path of the agents folder
  updated = false // the page is newer than the service that runs
  tick = 0 // grows each time the service was asked
  pinned = new Map<string, Pinned>()
  drafts = new Map<string, Draft>() // files changed here, by "agent path"
  forms = new Map<string, Form>() // settings changed here, by agent
  typing = new Map<string, unknown>() // other things typed and not saved, by agent and part
  boards = new Map<string, Board>()
  chatOpen = kept.get("chat") !== "shut"
  newAgent: NewAgent | null = null // the form, over a look at another part
  signedIn = Boolean(token.get())
  loaded = false
  lost = "" // why the service cannot be reached
  refused = "" // why the token was not accepted
  justSetUp = new Set<string>() // here, on this page
  private benches = new Map<string, Bench>()
  private looks = new Map<string, Look>()
  asking = new Map<string, string>() // agents with the panel of the coding agent open, and what the request is about
  private chats = new Map<string, Chat>()
  private improving = new Map<string, Improve>()

  constructor() {
    super()
    session.refused = () => this.signOut("That token was not accepted", true)
  }

  agent = (id: string) => this.agents.find((a) => a.id === id)
  kindOf = (agent: Agent): Kind =>
    this.kinds[agent.framework] ?? { name: agent.framework }

  /** Whether it has a graph or a crew to show. Of a program that is known only after it was loaded. */
  hasPicture = (agent: Agent) =>
    !!this.kindOf(agent).picture || !!this.looks.get(agent.id)?.inside?.graph

  /** How far a message is: it can wait for other work of the agent, or for the agent's process to start. */
  paceOf(run: OtherRun) {
    if (run.state !== "waiting") return run.state
    const held =
      this.questions.some(
        (q) => q.agent === run.agent && q.context !== run.context
      ) ||
      this.runs.some(
        (r) =>
          r.agent === run.agent && r.task !== run.task && r.state !== "waiting"
      )
    return held ? "queued" : "starting"
  }

  /** A state in one word: what the service knows, and what this page found when it loaded the files. */
  stateOf(agent: Agent) {
    const runs = this.runs.filter((r) => r.agent === agent.id)
    if (runs.some((r) => r.state !== "waiting")) return "running"
    // This page knows of its own message before the service is asked again.
    const chat = this.chats.get(agent.id)
    const own = chat?.last?.state
    const open = this.questions.some(
      (q) =>
        q.agent === agent.id &&
        !(own === "running" && q.context === chat?.context)
    )
    if (open || own === "input_required") return "input_required"
    if (own === "running" && !runs.length) return "running"
    if (runs.length) return this.paceOf(runs[0])
    const look = this.looks.get(agent.id)
    if (agent.state === "new")
      return look?.busy ? "starting" : look?.inside?.problem ? "failed" : "new"
    const broken = look?.version === agent.version && look.inside?.ok === false
    return broken ? "failed" : agent.state
  }

  chat(id: string) {
    let chat = this.chats.get(id)
    if (!chat) {
      chat = new Chat(id, () => void this.refresh())
      this.chats.set(id, chat)
    }
    return chat
  }

  /** The conversation with the coding agent that changes a copy of this one. */
  helper = (id: string) => this.chat(`${id}/ask`)

  /** The coding agent and the tests in turns, until they pass. */
  improve(id: string) {
    let it = this.improving.get(id)
    if (!it) {
      it = new Improve(id, this.helper(id))
      this.improving.set(id, it)
    }
    return it
  }

  /** Opens the panel of the coding agent. `about` begins the request, unless something is typed already. */
  ask(id: string, about = "") {
    const helper = this.helper(id)
    if (about && !helper.draft.trim()) helper.write(about)
    this.asking.set(id, about)
    this.changed()
  }

  /** Opens it with a request about a run or some lines. What a person typed there before stays below it. */
  begin(id: string, request: string) {
    const helper = this.helper(id)
    const typed = helper.draft === this.asking.get(id) ? "" : helper.draft
    helper.write([request, typed].filter((t) => t.trim()).join("\n\n"))
    this.asking.set(id, request)
    this.changed()
  }

  isAsking = (agent: Agent) =>
    this.canEdit &&
    this.kindOf(agent).code !== false &&
    this.asking.has(agent.id)

  stopAsking(id: string) {
    this.asking.delete(id)
    this.changed()
  }

  showChat(open: boolean) {
    this.chatOpen = open
    kept.set("chat", open ? "open" : "shut")
    this.changed()
  }

  /** Opens an earlier conversation in the chat. */
  resume(id: string, context: string) {
    this.pinned.delete(id)
    void this.chat(id).resume(context)
    this.showChat(true)
  }

  /** Paints an earlier run on the graph, with one of its nodes open. */
  pin(id: string, run: WholeRun, seconds: number, picked: string | null) {
    this.pinned.set(id, {
      steps: run.steps,
      state: run.status as RunState,
      started: run.started,
      seconds,
      turns: this.chat(id).turns.length,
      problem: run.status === "failed" ? (run.output ?? "") : "",
      where: run.where,
    })
    this.boards.set(id, { ...this.boards.get(id), picked })
    this.changed()
  }

  look = (id: string) => this.looks.get(id)

  /** Asks what is in an agent, once for each version of its files. */
  async open(id: string, fresh = false) {
    const version = this.agent(id)?.version
    const known = this.looks.get(id)
    if (version === undefined) return
    if (!fresh && known?.version === version) return
    const look: Look = {
      version,
      inside: known?.inside ?? null,
      problem: "",
      busy: true,
    }
    this.looks.set(id, look)
    this.changed()
    try {
      look.inside = await get<Inside>(
        of(id, `/inside${fresh ? "?fresh=1" : ""}`)
      )
    } catch (error) {
      look.problem = messageOf(error)
    }
    look.busy = false
    if (fresh) look.checked = Date.now() / 1000
    if (this.looks.get(id) !== look) return
    if (this.agent(id)?.state === "new") {
      await this.refresh() // it may be set up now
      if (fresh && this.agent(id)?.state !== "new") this.justSetUp.add(id)
    }
    this.changed()
    if (!look.inside) return
    const { checking, ...shown } = look.inside
    if (!checking) return
    // What is shown was kept from before. It changes only when the service finds something else.
    try {
      const found = await get<Inside>(of(id, "/inside?settled=1"))
      if (this.looks.get(id) !== look) return
      if (JSON.stringify(found) !== JSON.stringify(shown)) {
        look.inside = found
        this.changed()
      } else look.inside.checking = false
    } catch {
      // The next look says what is wrong.
    }
  }

  bench = (id: string) => this.benches.get(id)

  /** Asks what can be changed on the picture, once for each version of its files. */
  async offers(id: string) {
    const agent = this.agent(id)
    const known = this.benches.get(id)
    if (!agent || known?.version === agent.version) return
    const bench: Bench = {
      version: agent.version,
      offers: known?.offers ?? null,
      problem: "",
      editing: known?.editing ?? null,
      done: known?.done ?? null,
    }
    this.benches.set(id, bench)
    try {
      bench.offers = await offersOf(id)
    } catch (error) {
      bench.offers = null
      bench.problem = messageOf(error)
    }
    // Asked again meanwhile: the newer answer counts.
    if (this.benches.get(id) === bench) this.changed()
  }

  setBench(id: string, change: Partial<Pick<Bench, "editing" | "done">>) {
    const bench = this.benches.get(id)
    if (!bench) return
    Object.assign(bench, change)
    this.changed()
  }

  /** Forgets what was read of files that were changed elsewhere. */
  dropFiles(id: string, paths: string[]) {
    for (const path of paths) this.drafts.delete(`${id} ${path}`)
  }

  async refresh() {
    if (!token.get()) return
    try {
      const [a, r] = await Promise.all([
        get<{
          agents: Agent[]
          kinds: Record<string, Kind>
          starters: Starter[]
          connections: Provider[]
          places: Place[]
          edit: boolean
          updated?: boolean
          agents_dir?: string
          file_bytes: number
        }>("/agents"),
        get<{ runs: OtherRun[]; questions: OpenQuestion[] }>("/runs"),
      ])
      this.agents = a.agents
      this.kinds = a.kinds
      this.starters = a.starters
      this.connections = a.connections
      this.places = a.places
      this.canEdit = a.edit === true
      this.fileBytes = a.file_bytes
      this.agentsDir = a.agents_dir ?? "agents"
      this.updated = a.updated !== false // an older one does not say it
      this.tick += 1
      this.runs = r.runs
      this.questions = r.questions
      this.lost = ""
      this.loaded = true
      for (const [id, chat] of this.chats)
        if (!this.agent(id.split("/")[0]) && !chat.busy) this.chats.delete(id)
    } catch (error) {
      if (!token.get()) return // signed out meanwhile
      this.lost = messageOf(error)
    }
    this.changed()
  }

  /** Keeps what is typed in a file, or what is known of it after loading or saving. */
  edit(key: string, change: Partial<Draft>) {
    const draft = this.drafts.get(key)
    this.drafts.set(key, { ...draft, ...change } as Draft)
    this.changed()
  }

  /** Keeps what is typed in the settings, over a look at another part. */
  keepForm(id: string, form: Form | null) {
    if (form) this.forms.set(id, form)
    else this.forms.delete(id)
    this.changed()
  }

  keepTyping(key: string, value: unknown) {
    if (value === null) this.typing.delete(key)
    else this.typing.set(key, value)
    this.changed()
  }

  fill(form: NewAgent | null) {
    this.newAgent = form
    this.changed()
  }

  /** Whether a file of the agent is changed here and not saved. */
  unsaved = (id: string) =>
    [...this.drafts].some(
      ([key, d]) => key.startsWith(`${id} `) && d.text !== d.saved
    )
  get anyUnsaved() {
    return (
      this.forms.size > 0 ||
      this.typing.size > 0 ||
      [...this.drafts.values()].some((d) => d.text !== d.saved)
    )
  }

  /** The agent is gone: nothing here belongs to it any more. */
  forget(id: string) {
    for (const key of this.drafts.keys())
      if (key.startsWith(`${id} `)) this.drafts.delete(key)
    for (const key of this.typing.keys())
      if (key.startsWith(`${id} `)) this.typing.delete(key)
    remembered.set(id, null)
    remembered.set(`${id}/ask`, null)
    this.chats.delete(`${id}/ask`)
    this.asking.delete(id)
    for (const known of [
      this.chats,
      this.looks,
      this.pinned,
      this.forms,
      this.boards,
      this.benches,
    ])
      known.delete(id)
  }

  async signIn(value: string) {
    token.set(value)
    this.refused = ""
    this.signedIn = true
    this.changed()
    await this.refresh()
  }

  /** `keep`: what is typed stays for the next sign-in, as nobody asked to leave. */
  signOut(why = "", keep = false) {
    session.epoch += 1
    token.set(null)
    this.agents = []
    this.runs = []
    this.questions = []
    this.looks.clear()
    this.benches.clear()
    this.chats.clear()
    this.pinned.clear()
    if (!keep) {
      this.drafts.clear()
      this.forms.clear()
      this.typing.clear()
      this.boards.clear()
      this.newAgent = null
      remembered.clear()
    }
    Object.assign(this, { signedIn: false, loaded: false, lost: "" })
    this.refused = why
    this.changed()
  }
}

export const dock = new Dock()
