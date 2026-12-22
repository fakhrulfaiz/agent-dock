// What the service has: its agents, what runs, and one conversation with each agent.
import { get, messageOf, of, session, token } from "./api"
import { Chat } from "./chat"
import type { Agent, Inside, Kind, OtherRun } from "./types"
import { Watched } from "./watched"

type Look = { version: string; inside: Inside | null; problem: string }

class Dock extends Watched {
  agents: Agent[] = []
  runs: OtherRun[] = []
  kinds: Record<string, Kind> = {}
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
  async open(id: string) {
    const version = this.agent(id)?.version
    const known = this.looks.get(id)
    if (version === undefined || known?.version === version) return
    const look: Look = { version, inside: known?.inside ?? null, problem: "" }
    this.looks.set(id, look)
    try {
      look.inside = await get<Inside>(of(id, "/inside"))
    } catch (error) {
      look.problem = messageOf(error)
    }
    if (this.looks.get(id) === look) this.changed()
  }

  async refresh() {
    if (!token.get()) return
    try {
      const [a, r] = await Promise.all([
        get<{ agents: Agent[]; kinds: Record<string, Kind> }>("/agents"),
        get<{ runs: OtherRun[] }>("/runs"),
      ])
      this.agents = a.agents
      this.kinds = a.kinds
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
    Object.assign(this, { signedIn: false, loaded: false, lost: "" })
    this.refused = why
    this.changed()
  }
}

export const dock = new Dock()
