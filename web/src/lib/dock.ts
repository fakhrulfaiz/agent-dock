// What the service has: its agents, what runs, and one conversation with each agent.
import { get, messageOf, of, session, token } from "./api"
import type { Draft } from "./files"
import type { NewAgent } from "./new-agent"
import { Chat } from "./chat"
import type {
  Agent,
  Inside,
  Kind,
  OtherRun,
  RunState,
  Starter,
  Step,
} from "./types"
import { Watched } from "./watched"

type Look = {
  version: string
  inside: Inside | null
  problem: string
  busy: boolean
}

/** An earlier run, shown on the graph until the next message. */
export type Pinned = {
  steps: Step[]
  state: RunState
  started: number
  seconds: number
  turns: number // how long the conversation was
}

class Dock extends Watched {
  agents: Agent[] = []
  runs: OtherRun[] = []
  kinds: Record<string, Kind> = {}
  starters: Starter[] = []
  canEdit = false
  tick = 0 // grows each time the service was asked
  pinned = new Map<string, Pinned>()
  drafts = new Map<string, Draft>() // files changed here, by "agent path"
  newAgent: NewAgent | null = null // the form, over a look at another part
  signedIn = Boolean(token.get())
  loaded = false
  lost = "" // why the service cannot be reached
  refused = "" // why the token was not accepted
  private looks = new Map<string, Look>()
  private chats = new Map<string, Chat>()

  constructor() {
    super()
    session.refused = () => this.signOut("That token was not accepted")
  }

  agent = (id: string) => this.agents.find((a) => a.id === id)
  kindOf = (agent: Agent): Kind =>
    this.kinds[agent.framework] ?? { name: agent.framework }

  /** A state in one word: what the service knows, and what this page found when it loaded the files. */
  stateOf(agent: Agent) {
    if (this.runs.some((r) => r.agent === agent.id)) return "running"
    const look = this.looks.get(agent.id)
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
    if (this.looks.get(id) === look) this.changed()
  }

  async refresh() {
    if (!token.get()) return
    try {
      const [a, r] = await Promise.all([
        get<{
          agents: Agent[]
          kinds: Record<string, Kind>
          starters: Starter[]
          edit: boolean
        }>("/agents"),
        get<{ runs: OtherRun[] }>("/runs"),
      ])
      this.agents = a.agents
      this.kinds = a.kinds
      this.starters = a.starters
      this.canEdit = a.edit === true
      this.tick += 1
      this.runs = r.runs
      this.lost = ""
      this.loaded = true
      for (const [id, chat] of this.chats)
        if (!this.agent(id) && !chat.busy) this.chats.delete(id)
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
    return [...this.drafts.values()].some((d) => d.text !== d.saved)
  }

  /** The agent is gone: nothing here belongs to it any more. */
  forget(id: string) {
    for (const key of this.drafts.keys())
      if (key.startsWith(`${id} `)) this.drafts.delete(key)
    for (const kept of [this.chats, this.looks, this.pinned]) kept.delete(id)
  }

  async signIn(value: string) {
    token.set(value)
    this.refused = ""
    this.signedIn = true
    this.changed()
    await this.refresh()
  }

  signOut(why = "") {
    session.epoch += 1
    token.set(null)
    this.agents = []
    this.runs = []
    this.looks.clear()
    this.chats.clear()
    this.drafts.clear()
    this.pinned.clear()
    this.newAgent = null
    Object.assign(this, { signedIn: false, loaded: false, lost: "" })
    this.refused = why
    this.changed()
  }
}

export const dock = new Dock()
