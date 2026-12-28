/** The service's agent list, kept on disk so it stays listed while the service is down. */

import { readFileSync, renameSync, writeFileSync } from 'node:fs'
import type { DockClient } from './client.ts'

export interface AgentRow {
  id: string
  name: string
  description: string
  models: string[]
  /** The name of each model, when its program tells one. */
  names: Record<string, string>
  /** What it is written with, such as `langgraph`; empty when not said. */
  framework: string
  /** Its model when none is chosen; empty when not said. */
  model: string
  /** Why it cannot answer now; empty when it can. */
  problem: string
  /** Whether it takes pictures. */
  pictures: boolean
}

/** A program with more models than this, such as OpenCode with hundreds, would bury every other model in Agentry's list. */
const MOST_OFFERS = 40

/** Checks rows from the service or the cache file; drops what cannot be listed. */
export function agentRows(value: unknown): AgentRow[] {
  if (!Array.isArray(value)) throw new Error('not an agent list')
  return value.flatMap((row) => {
    if (typeof row?.id !== 'string' || !/^[a-z0-9][a-z0-9-]*$/.test(row.id)) return []
    // `offers` has what the program itself can use, when agent.yaml names no models.
    const offers: { id: string; name: string }[] = Array.isArray(row.offers) ? row.offers.filter((m: any) => typeof m?.id === 'string' && m.id !== '' && typeof m.name === 'string') : []
    const models: string[] = Array.isArray(row.models) ? row.models.filter((m: unknown): m is string => typeof m === 'string' && m !== '') : []
    return [{
      id: row.id,
      name: typeof row.name === 'string' && row.name !== '' ? row.name : row.id,
      description: typeof row.description === 'string' ? row.description : '',
      models: models.length > 0 ? models : offers.length > MOST_OFFERS ? [] : offers.map(m => m.id),
      names: offers.length > 0 ? Object.fromEntries(offers.map(m => [m.id, m.name])) : (row.names ?? {}), // as the saved list has them
      framework: typeof row.framework === 'string' ? row.framework : '',
      model: typeof row.model === 'string' ? row.model : '',
      problem: typeof row.problem === 'string' ? row.problem : '',
      pictures: row.pictures === true || row.files?.any === true || (Array.isArray(row.files?.types) && row.files.types.some((t: unknown) => typeof t === 'string' && /^(image|\*)\//.test(t))),
    }]
  })
}

export class Catalog {
  agents: AgentRow[] = []
  private running: Promise<void> | undefined
  /** Why the service itself does not answer; empty when it does. */
  offline = ''

  constructor(
    private readonly client: DockClient,
    private readonly file: string,
    private readonly events: { changed(): void; warn(message: string): void },
  ) {
    try {
      this.agents = agentRows(JSON.parse(readFileSync(file, 'utf8')))
    } catch { /* no list saved yet */ }
  }

  /** The list; with none saved, asks the service first: a model no provider lists goes to the default provider. */
  async list(): Promise<AgentRow[]> {
    if (this.agents.length === 0) await this.refresh()
    return this.agents
  }

  refresh(): Promise<void> {
    this.running ??= this.load().finally(() => { this.running = undefined })
    return this.running
  }

  private async load(): Promise<void> {
    try {
      const agents = agentRows(await this.client.agents())
      const same = JSON.stringify(agents) === JSON.stringify(this.agents)
      if (same && this.offline === '') return
      this.offline = ''
      this.agents = agents
      if (!same) this.save()
      this.events.changed()
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error)
      if (message === this.offline) return
      this.offline = message
      this.events.warn(message)
      this.events.changed()
    }
  }

  private save(): void {
    try {
      const partial = `${this.file}.${process.pid}.tmp`
      writeFileSync(partial, JSON.stringify(this.agents), { mode: 0o600 })
      renameSync(partial, this.file)
    } catch (error) {
      this.events.warn(`could not save the agent list: ${(error as Error).message}`)
    }
  }
}
