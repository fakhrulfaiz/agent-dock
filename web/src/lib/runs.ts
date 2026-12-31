// The runs of an agent: what a person looks for, and what was found.
import { get, messageOf, of } from "./api"
import type { PastRun, Usage, WholeRun } from "./types"
import { Watched } from "./watched"

/** What the service adds when runs are looked through. */
type Kept = {
  kept: boolean // of older runs the message and the steps are gone
  state: string // the status, or what became of a question
  took: number | null // 0: it was refused before the agent saw it
  source: string
  source_name: string | null
  follows: boolean // an earlier run is in the same conversation
}
export type FoundRun = PastRun & Kept
export type FoundWhole = WholeRun & Kept

export type Totals = {
  totals: {
    runs: number
    failed: number
    running: number
    worked: number // that ended, without those that were refused
    first: number | null
    timed: number
    counted: number // with tokens
    usage: Usage | null
    median: number | null
    slow: number | null
    costs: { currency: string; amount: number; runs: number }[]
  }
  days: Day[]
  choices: {
    status: string[]
    model: string[]
    version: number[]
    from: { id: string; name: string | null }[]
  }
}
export type Day = {
  start: number
  runs: number
  failed: number
  costs: Record<string, number>
}

const NAMES = ["q", "status", "model", "version", "from", "time"] as const
export type Filters = Partial<Record<(typeof NAMES)[number], string>>

export const TIMES: Record<string, { name: string; days: number }> = {
  "1": { name: "Today", days: 1 },
  "7": { name: "7 days", days: 7 },
  "30": { name: "30 days", days: 30 },
}
const SHOWN_DAYS = 90 // on the bars, when all runs are chosen
const PAGE = 100

/** The filters in the address of the page. What a person cannot have chosen is left out. */
export function filtersOf(query: string): Filters {
  const given = new URLSearchParams(query)
  const found: Filters = {}
  for (const name of NAMES) {
    const value = given.get(name)?.slice(0, 200)
    if (!value || (name === "time" && !(value in TIMES))) continue
    if (name === "version" && !/^\d{1,9}$/.test(value)) continue
    found[name] = value
  }
  return found
}

export function queryOf(filters: Filters) {
  const query = new URLSearchParams()
  for (const name of NAMES) {
    const value = filters[name]
    if (value) query.set(name, value)
  }
  return query.size ? `?${query}` : ""
}

/** When each of the last days began, on the clock of this computer. */
function midnights(days: number) {
  const now = new Date()
  return Array.from(
    { length: days },
    (_, i) =>
      new Date(
        now.getFullYear(),
        now.getMonth(),
        now.getDate() - days + 1 + i
      ).getTime() / 1000
  )
}

/** The same as a request to the service: of the list, and what only the totals need. */
export function askedBy({ time, ...filters }: Filters) {
  const asked = new URLSearchParams(filters)
  const days = midnights(time ? TIMES[time].days : SHOWN_DAYS)
  if (time) asked.set("since", String(days[0]))
  return { asked: String(asked), days: days.join(",") }
}

const SOURCES: Record<string, string> = {
  page: "This page",
  a2a: "A2A",
  json: "JSON",
  "ag-ui": "AG-UI",
  mcp: "MCP",
  terminal: "Terminal",
  workflow: "Workflow of Agentry",
  again: "Run again from a step",
  only: "One node alone",
  unknown: "Not known",
}
export function sourceOf(id: string, name: string | null) {
  const [kind, ...rest] = id.split(":")
  if (kind === "app") return `${name ?? rest.join(":")} (app)`
  if (kind === "agent") return `${name ?? rest.join(":")} (agent)`
  if (kind === "cli") return `${name ?? rest.join(":")} (CLI)`
  return SOURCES[id] ?? id
}

type List = { mark: string; same?: true; runs: FoundRun[]; more: boolean }
type Sums = Totals & { mark: string; same?: true }

/** The runs that are shown. They stay until the next ones are here. */
export class Past extends Watched {
  runs: FoundRun[] | null = null
  more = false // older ones match too
  sums: Totals | null = null
  problem = ""
  busy = false
  private readonly id: string
  private asked = ""
  private days = ""
  private of: string | null = null // what `runs` are the answer to
  private marks = { list: "", sums: "" }

  constructor(id: string) {
    super()
    this.id = id
  }

  private get key() {
    return `${this.asked} ${this.days}`
  }

  /** What is shown is the answer to something else. */
  get stale() {
    return this.of !== this.key
  }

  /** Looks for these, or looks again whether something changed. */
  look({ asked, days }: { asked: string; days: string }) {
    this.asked = asked
    this.days = days
    if (!this.busy) void this.work(() => Promise.resolve())
  }

  older() {
    const last = this.runs?.at(-1)?.id
    if (this.busy || !last || !this.more) return
    const { asked } = this
    void this.work(async () => {
      const found = await this.list(asked, { before: last })
      if (asked !== this.asked) return
      this.runs = [...this.runs!, ...found.runs]
      this.more = found.more
    })
  }

  private list = (asked: string, more: Record<string, string>) =>
    get<List>(
      of(
        this.id,
        `/runs?${asked}&${new URLSearchParams({ limit: String(PAGE), ...more })}`
      )
    )

  /** One request after the other, so that a late answer never replaces a newer one. */
  private async work(first: () => Promise<void>) {
    this.busy = true
    this.changed()
    let key: string
    try {
      await first()
    } catch (error) {
      this.problem = messageOf(error)
    }
    do {
      const { asked, days } = this
      key = this.key
      const again = this.of === key
      const last = this.runs?.at(-1)?.id
      try {
        const [list, sums] = await Promise.all([
          this.list(asked, {
            ...(again && { mark: this.marks.list }),
            ...(again && last && { through: last }),
          }),
          get<Sums>(
            of(
              this.id,
              `/runs/totals?${asked}&${new URLSearchParams({ days, ...(again && { mark: this.marks.sums }) })}`
            )
          ),
        ])
        if (key !== this.key) continue
        this.of = key
        this.marks = { list: list.mark, sums: sums.mark }
        if (!list.same)
          Object.assign(this, { runs: list.runs, more: list.more })
        if (!sums.same) this.sums = sums
        this.problem = ""
      } catch (error) {
        this.problem = messageOf(error)
      }
    } while (key !== this.key)
    this.busy = false
    this.changed()
  }
}
