// What a run did so far, seen on the picture: the state of each node, and the lines that were taken.
import type { Line, Picture } from "./layout"
import type { Crew, Graph, Step, StepState } from "./types"

export type Lit = {
  state: StepState
  times: number
  running: number // how many of it run now, side by side
  seconds?: number
  since: number
  quiet?: boolean // shown for someone else's step
}
export type Progress = { nodes: Map<string, Lit>; lines: Set<string> }

const SLACK = 0.005
const endOf = (s: Step) =>
  s.seconds === undefined ? Infinity : s.started + s.seconds
const graphOf = (s: Step) => s.path.slice(0, -s.name.length)

/** What a graph chose at a fork, which is told as a step but is no node (_dock_routes.py). */
export const isChoice = (s: Step) => s.path.endsWith(" →")

/** Steps say only which node they are inside. When that one runs several graphs, the one with a node of that name is meant, if there is just one. */
export function inPicture(steps: Step[], graph?: Graph | null): Step[] {
  const placed = (path: string[], here?: Graph | null): string[] => {
    if (!path.length || !here) return path
    const [first, ...rest] = path
    if (here.several) {
      const fit = here.nodes.filter((n) =>
        n.graph?.nodes.some((inner) => inner.id === first)
      )
      return fit.length === 1
        ? [fit[0].id, ...placed(path, fit[0].graph)]
        : path
    }
    const node = here.nodes.find((n) => n.id === first)
    return [first, ...placed(rest, node?.graph)]
  }
  return steps.map((s) => {
    const end = isChoice(s) ? " →" : ""
    const path = placed(
      s.path.slice(0, s.path.length - end.length).split(":"),
      graph
    )
    return { ...s, path: path.join(":") + end }
  })
}

export function progressOf(
  picture: Picture,
  all: Step[],
  completed: boolean,
  crew?: Crew
): Progress {
  const steps = all.filter((s) => !isChoice(s))
  const nodes = new Map<string, Lit>()
  for (const s of steps) {
    const before = nodes.get(s.path)
    const running = (before?.running ?? 0) + (s.state === "running" ? 1 : 0)
    nodes.set(s.path, {
      state: running ? "running" : s.state,
      times: (before?.times ?? 0) + 1,
      running,
      seconds: s.seconds,
      since: s.since ?? s.started,
    })
  }
  crew?.tasks.forEach((task, i) => {
    const lit = nodes.get(`task-${i}`)
    if (!lit || task.agent === null) return
    nodes.set(`member-${task.agent}`, { ...lit, quiet: true })
  })
  const lines = new Set<string>()
  const into = new Map<string, Line[]>()
  for (const line of picture.lines) {
    if (line.link) {
      if (nodes.get(line.to)?.state === "running") lines.add(line.id)
      continue
    }
    into.set(line.to, [...(into.get(line.to) ?? []), line])
  }

  // A line counts as taken when it leads from the group of nodes that ran just before.
  const groups = new Map<string, { before: string[]; now: Step[] }>()
  const crowded = sideBySide(steps)
  steps.forEach((s, at) => {
    const above = crew ? "" : graphOf(s)
    let group = groups.get(above)
    if (!group) {
      group = { before: [`${above}__start__`], now: [] }
      groups.set(above, group)
    }
    if (
      group.now.length &&
      group.now.every((p) => endOf(p) <= s.started + SLACK)
    ) {
      group.before = group.now.map((p) => p.path)
      group.now = []
    }
    group.now.push(s)
    // The same graph several times at once has no such groups: there, what ended since the node last began counts.
    const last = steps.slice(0, at).findLast((p) => p.path === s.path)
    for (const line of into.get(s.path) ?? []) {
      const since =
        crowded.has(above) &&
        steps.some(
          (p) =>
            p.path === line.from &&
            endOf(p) <= s.started + SLACK &&
            endOf(p) > (last?.started ?? 0)
        )
      if (since || group.before.includes(line.from)) lines.add(line.id)
    }
  })
  // A step inside of another one: there and back, where the picture has these lines.
  const byId = new Map(steps.map((s) => [s.id, s]))
  const drawn = new Set(picture.lines.map((l) => l.id))
  for (const s of steps) {
    const outer = s.parent && byId.get(s.parent)?.path
    if (!outer) continue
    const [there, back] = [`${outer} → ${s.path}`, `${s.path} → ${outer}`]
    if (drawn.has(there)) lines.add(there)
    if (drawn.has(back) && s.state === "done") lines.add(back)
  }
  for (const [above, group] of groups) {
    // One of several graphs of a node has no step of its own, so that of the node counts.
    let outer = above.slice(0, -1)
    while (outer && !nodes.has(outer))
      outer = outer.slice(0, Math.max(outer.lastIndexOf(":"), 0))
    const done = outer ? nodes.get(outer)!.state === "done" : completed
    if (!done) continue
    for (const line of into.get(`${above}__end__`) ?? [])
      if (group.now.some((s) => s.path === line.from)) lines.add(line.id)
  }
  // A router is no step. It ran when it was told as a choice, or when a line that it chooses was taken.
  for (const { path, node } of picture.nodes) {
    if (node.kind !== "router") continue
    const told = all.findLast((s) => isChoice(s) && s.path === path)
    const taken = picture.lines.some((l) => l.by === path && lines.has(l.id))
    if (!told && !taken) continue
    const state = told?.state ?? "done"
    const running = state === "running" ? 1 : 0
    const since = told?.since ?? told?.started ?? 0
    nodes.set(path, { state, times: 1, running, since, quiet: true })
    const stem = into.get(path)?.[0]
    if (stem) lines.add(stem.id)
  }
  return { nodes, lines }
}

/** The inside of every graph that ran more than once at the same time, as "outer:graph:". */
function sideBySide(steps: Step[]) {
  const found = new Set<string>()
  const latest = new Map<string, number>()
  for (const s of steps) {
    const end = latest.get(s.path)
    if (end !== undefined && end > s.started) found.add(`${s.path}:`)
    latest.set(s.path, Math.max(end ?? 0, endOf(s)))
  }
  return found
}
