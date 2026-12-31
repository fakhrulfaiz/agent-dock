// The parts of a harness, and which of them a run uses.
import type { Step, StepState } from "@/lib/types"

export type Level = "allow" | "ask" | "off"
export type Part = {
  key: string
  group: "instructions" | "memory" | "may" | "skills" | "subagents" | "tools"
  name: string
  about: string
  path: string | null
  tokens: number
  on: boolean
  level: Level | null // null: it is only on or off
  files?: number // of a skill
  line?: number // of a tool in tools.py
  server?: string // MCP server name, when from an MCP server
}

const TOOLS: Record<string, string> = {
  ls: "read",
  read_file: "read",
  glob: "read",
  grep: "read",
  write_file: "change",
  edit_file: "change",
  delete: "change",
  execute: "commands",
}

/** The part that did a step. The model is "model"; a tool of an MCP server is none. */
export function partOf(step: Step, parts: Part[]): string | null {
  if (step.name === "model") return step.parent ? null : "model" // that of a subagent is its own
  const [, folder, name] = (step.about ?? "").split("/")
  if (step.name in TOOLS) {
    if (folder === "memory") return "memory"
    if (folder === "skills" && name) return `skills/${name}`
    return TOOLS[step.name]
  }
  return (
    parts.find(
      (p) => ["subagents", "tools"].includes(p.group) && p.name === step.name
    )?.key ?? null
  )
}

/** How each part stands in a run: what runs now or waits counts more than what was done before. */
export function lightsOf(steps: Step[], parts: Part[]) {
  const found = new Map<string, StepState>()
  const busy = (state?: StepState) => state === "running" || state === "waiting"
  for (const step of steps) {
    const key = partOf(step, parts)
    if (key && (busy(step.state) || !busy(found.get(key))))
      found.set(key, step.state)
  }
  return found
}

/** What was switched and not saved: on or off, or the level, by the key of a part. */
export type Switches = Record<string, boolean | Level>

/** The parts as they would be when saved, and what they would add to every message. */
export function switched(
  parts: Part[],
  switches: Switches,
  shared: Record<string, number>
) {
  const changed: Part[] = []
  const now = parts.map((part) => {
    const value = switches[part.key]
    if (value === undefined || value === (part.level ?? part.on)) return part
    const next =
      typeof value === "boolean"
        ? { ...part, on: value }
        : { ...part, level: value, on: value !== "off" }
    changed.push(next)
    return next
  })
  const on = now.filter((p) => p.on)
  const groups = new Set<string>(on.map((p) => p.group))
  const tokens =
    on.reduce((sum, p) => sum + p.tokens, 0) +
    Object.entries(shared).reduce(
      (sum, [g, n]) => sum + (groups.has(g) ? n : 0),
      0
    )
  return { parts: now, changed, tokens }
}
