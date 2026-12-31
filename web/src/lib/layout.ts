// Places for the nodes of a graph or a crew, top to bottom, and the lines between them.
import type { Crew, Graph, GraphEdge, GraphNode } from "./types"

const RANK = 60
const NEAR = 38
const LANE = 24 // between two lines that run sideways in the same room
const GAP = 32
const HEIGHT = 52
const PAD = 16
const PORT = 22 // between two lines that leave a node side by side
const HEAD = 34
const NAME = '600 13px "Inter Variable", system-ui, sans-serif'
const SUB = '12px "Inter Variable", system-ui, sans-serif'

const ruler = document.createElement("canvas").getContext("2d")
function wide(text: string, font: string) {
  if (!ruler) return text.length * 7.5
  ruler.font = font
  return ruler.measureText(text).width
}

/** A node with its place: x and y are its top left corner in the whole picture. */
export type Placed = {
  path: string // the graphs it is in, then its own name
  node: GraphNode
  x: number
  y: number
  w: number
  h: number
  group: boolean
  depth: number
}
export type Line = {
  id: string
  from: string
  to: string
  d: string
  tip: { x: number; y: number; to: "down" | "up" | "left" } | null
  label: { text: string; x: number; y: number } | null // from its left side
  maybe: boolean
  link: boolean // who does a task, not an order
  by?: string // the router that chooses it
  middle: { x: number; y: number } // where it can be opened for one more node
}
export type Picture = { nodes: Placed[]; lines: Line[] }

type Cell = {
  id?: string
  node?: GraphNode
  inner?: Part
  w: number
  h: number
  x: number
  y: number
  i: number
  beside?: number // room at its right for a line back to itself
  up: Cell[]
  down: Cell[]
}
type Drawn = Omit<Line, "id" | "d"> & { points: Point[] }
type Part = {
  cells: Cell[]
  lines: Drawn[]
  left: number
  width: number
  height: number
}
type Point = [number, number]

export function about(n: GraphNode) {
  if (n.sub !== undefined) return n.sub
  if (n.kind === "tools")
    return (n.tools ?? []).map((t) => t.name).join(", ") || "no tools"
  if (n.kind === "graph" || n.kind === "agent" || n.kind === "router") return ""
  if (n.asks) return "asks a question"
  if (n.kind !== "function") return n.kind
  return n.file ? `${n.file}:${n.line}` : (n.from ?? "")
}

/** Drawn as a small sign: all it does is to choose what comes next. */
export const isRouter = (n: GraphNode) =>
  n.kind === "router" || Boolean(n.chooses)

export const isEnd = (n: GraphNode) => n.kind === "start" || n.kind === "end"

function cellOf(node: GraphNode): Cell {
  const cell = { id: node.id, node, x: 0, y: 0, i: 0, up: [], down: [] }
  if (isEnd(node)) return { ...cell, w: 60, h: 26 }
  if (node.graph) {
    const inner = arrange(node.graph)
    const w = Math.max(inner.width + 2 * PAD, wide(node.id, NAME) + 138)
    return { ...cell, inner, w, h: inner.height + HEAD + 2 * PAD }
  }
  const text = Math.max(
    wide(node.title ?? node.id, NAME),
    Math.min(wide(about(node), SUB), 190),
    74
  )
  return { ...cell, w: Math.min(288, Math.ceil(text) + 100), h: HEIGHT }
}

/** A line as it is laid out: one that a router chooses begins there, and `of` is the node that it belongs to. */
type Laid = GraphEdge & { of?: string }

/** The graph with its routers as boxes, each after its node. */
function withRouters(graph: Graph): { nodes: GraphNode[]; edges: Laid[] } {
  const plain = new Set(
    graph.edges.filter((e) => !e.by).map((e) => JSON.stringify([e.from, e.to]))
  )
  const edges: Laid[] = graph.edges.map((e) =>
    e.by && !plain.has(JSON.stringify([e.from, e.to]))
      ? { ...e, from: e.by, of: e.from }
      : e
  )
  const used = new Set(edges.filter((e) => e.of).map((e) => e.from))
  const routers = (graph.routers ?? []).filter((r) => r.of && used.has(r.id))
  return {
    nodes: [...graph.nodes, ...routers],
    edges: [...edges, ...routers.map((r) => ({ from: r.of!, to: r.id }))],
  }
}

function arrange(whole: Graph): Part {
  const graph = withRouters(whole)
  const cells = new Map(graph.nodes.map((n) => [n.id, cellOf(n)]))
  const pairs = new Map<string, Laid>()
  for (const e of graph.edges) {
    if (!cells.has(e.from) || !cells.has(e.to)) continue
    const key = JSON.stringify([e.from, e.to])
    const known = pairs.get(key)
    if (known) known.label = [known.label, e.label].filter(Boolean).join(", ")
    else pairs.set(key, { ...e })
  }
  const edges = [...pairs.values()]

  // A router is only as wide as its ways out; its name shows when it is pointed at.
  for (const c of cells.values())
    if (isRouter(c.node!)) {
      const ways = edges.filter((e) => e.from === c.id).length
      c.w = Math.max(36, ways * PORT + 6)
      c.h = 26
    }

  for (const e of edges)
    if (e.from === e.to)
      cells.get(e.from)!.beside = 34 + (e.label ? wide(e.label, SUB) + 12 : 0)

  // An edge back to a node we are still coming from closes a loop: it is laid out the other way round.
  const out = new Map([...cells.keys()].map((id) => [id, [] as Laid[]]))
  for (const e of edges) if (e.from !== e.to) out.get(e.from)!.push(e)
  const back = new Set<Laid>()
  const seen = new Set<string>()
  const open = new Set<string>()
  const order: string[] = []
  const visit = (id: string) => {
    seen.add(id)
    open.add(id)
    for (const e of out.get(id)!) {
      if (open.has(e.to)) back.add(e)
      else if (!seen.has(e.to)) visit(e.to)
    }
    open.delete(id)
    order.unshift(id)
  }
  for (const id of cells.keys()) if (!seen.has(id)) visit(id)

  const down = edges
    .filter((e) => e.from !== e.to)
    .map((edge) => {
      const turned = back.has(edge)
      return {
        edge,
        turned,
        a: turned ? edge.to : edge.from,
        b: turned ? edge.from : edge.to,
        via: [] as Cell[],
        x0: 0,
        x1: 0,
      }
    })
  const rank = new Map(order.map((id) => [id, 0]))
  for (let i = 0; i < order.length; i += 1) {
    let changed = false
    for (const { a, b } of down) {
      if (rank.get(b)! > rank.get(a)!) continue
      rank.set(b, rank.get(a)! + 1)
      changed = true
    }
    if (!changed) break
  }
  const last = Math.max(0, ...rank.values())
  if (cells.has("__end__")) rank.set("__end__", last)

  // A long edge gets a place in every rank it crosses.
  let ranks: Cell[][] = Array.from({ length: last + 1 }, () => [])
  for (const id of order) ranks[rank.get(id)!].push(cells.get(id)!)
  for (const line of down) {
    line.via = [cells.get(line.a)!]
    for (let r = rank.get(line.a)! + 1; r < rank.get(line.b)!; r += 1) {
      const bend: Cell = { w: 12, h: 0, x: 0, y: 0, i: 0, up: [], down: [] }
      ranks[r].push(bend)
      line.via.push(bend)
    }
    line.via.push(cells.get(line.b)!)
    for (let i = 1; i < line.via.length; i += 1) {
      line.via[i - 1].down.push(line.via[i])
      line.via[i].up.push(line.via[i - 1])
    }
  }

  // The order in each rank with the fewest crossings that a few sweeps find.
  const number = () => ranks.forEach((row) => row.forEach((c, i) => (c.i = i)))
  const crossings = () => {
    let count = 0
    for (const row of ranks) {
      const lines = row.flatMap((c) => c.down.map((m) => [c.i, m.i]))
      for (let i = 0; i < lines.length; i += 1)
        for (let j = i + 1; j < lines.length; j += 1)
          if ((lines[i][0] - lines[j][0]) * (lines[i][1] - lines[j][1]) < 0)
            count += 1
    }
    return count
  }
  const mean = (list: Cell[], f: (c: Cell) => number) =>
    list.reduce((sum, c) => sum + f(c), 0) / list.length
  number()
  let best = { count: crossings(), rows: ranks.map((r) => [...r]) }
  for (let turn = 0; turn < 12 && best.count > 0; turn += 1) {
    const side = turn % 2 ? "down" : "up"
    for (const row of side === "up" ? ranks : [...ranks].reverse()) {
      const at = new Map(
        row.map((c) => [c, c[side].length ? mean(c[side], (m) => m.i) : c.i])
      )
      row.sort((a, b) => at.get(a)! - at.get(b)!)
      row.forEach((c, i) => (c.i = i))
    }
    const count = crossings()
    if (count < best.count) best = { count, rows: ranks.map((r) => [...r]) }
  }
  ranks = best.rows
  number()

  // Each node goes to the middle of its neighbours; two packings, from the left and the right, share the room.
  for (const row of ranks) {
    let x = 0
    for (const c of row) {
      c.x = x + c.w / 2
      x += c.w + (c.beside ?? 0) + GAP
    }
    for (const c of row) c.x -= (x - GAP) / 2
  }
  for (let turn = 0; turn < 24; turn += 1) {
    for (const row of turn % 2 ? [...ranks].reverse() : ranks) {
      const wish = row.map((c) => {
        // A router stays below its node.
        const near =
          c.node?.kind === "router" && c.up.length
            ? c.up
            : turn > 16
              ? [...c.up, ...c.down]
              : turn % 2
                ? c.down
                : c.up
        return near.length ? mean(near, (m) => m.x) : c.x
      })
      const room = (i: number) =>
        (row[i - 1].w + row[i].w) / 2 + (row[i - 1].beside ?? 0) + GAP
      const left = [...wish]
      const right = [...wish]
      for (let i = 1; i < row.length; i += 1)
        left[i] = Math.max(left[i], left[i - 1] + room(i))
      for (let i = row.length - 2; i >= 0; i -= 1)
        right[i] = Math.min(right[i], right[i + 1] - room(i + 1))
      row.forEach((c, i) => (c.x = (left[i] + right[i]) / 2))
    }
  }
  // A long line goes straight past the ranks between its ends, where there is room for that in all of them.
  for (const { via } of down) {
    const bends = via.slice(1, -1)
    const free = (x: number) =>
      bends.every((bend) =>
        ranks
          .find((row) => row.includes(bend))!
          .every(
            (c) =>
              c === bend ||
              x < c.x - c.w / 2 - 14 ||
              x > c.x + c.w / 2 + (c.beside ?? 0) + 14
          )
      )
    const far = (x: number) =>
      Math.abs(x - via[0].x) + Math.abs(x - via.at(-1)!.x)
    const [x] = [via[0].x, via.at(-1)!.x, ...bends.map((c) => c.x)]
      .filter(free)
      .sort((a, b) => far(a) - far(b))
    if (x !== undefined) for (const bend of bends) bend.x = x
  }

  // Lines leave and arrive side by side, in the order of where they go.
  const ends = new Map<
    string,
    {
      cell: Cell
      list: { set: (x: number) => void; x: number; back: number }[]
    }
  >()
  const port = (
    cell: Cell,
    side: string,
    x: number,
    turned: boolean,
    set: (x: number) => void
  ) => {
    const key = `${cell.id} ${side}`
    if (!ends.has(key)) ends.set(key, { cell, list: [] })
    ends.get(key)!.list.push({ set, x, back: turned ? 1 : 0 })
  }
  for (const line of down) {
    const { via, turned } = line
    port(via[0], "down", via[1].x, turned, (x) => (line.x0 = x))
    port(via.at(-1)!, "up", via.at(-2)!.x, turned, (x) => (line.x1 = x))
  }
  for (const { cell, list } of ends.values()) {
    list.sort((a, b) => a.x - b.x || a.back - b.back)
    const room = cell.node && isRouter(cell.node) ? 0 : 24
    const step = Math.min(PORT, (cell.w - room) / list.length)
    list.forEach((p, i) => p.set(cell.x + (i - (list.length - 1) / 2) * step))
  }

  // A line that is nearly straight becomes straight.
  const alone = (cell: Cell, side: string, x: number) =>
    ends.get(`${cell.id} ${side}`)!.list.length === 1 &&
    Math.abs(x - cell.x) < cell.w / 2 - 14
  for (const line of down) {
    const { via } = line
    let x = line.x0
    for (const bend of via.slice(1, -1)) {
      if (Math.abs(bend.x - x) < 14) bend.x = x
      x = bend.x
    }
    if (Math.abs(line.x1 - x) > 60) continue
    if (alone(via.at(-1)!, "up", x)) line.x1 = x
    else if (via.length === 2 && alone(via[0], "down", line.x1))
      line.x0 = line.x1
  }

  // Lines that run sideways between the same two ranks and would touch get a height of their own.
  const runs: Run[][] = ranks.map(() => [])
  for (const line of down) {
    let x = line.x0
    line.via.slice(1).forEach((cell, i) => {
      const to = i === line.via.length - 2 ? line.x1 : cell.x
      if (Math.abs(to - x) > 0.5)
        runs[rank.get(line.a)! + i].push({ line, from: x, to, lane: 0 })
      x = to
    })
  }
  const lanes = runs.map(inLanes)

  // Nodes hang from the top of their rank, so lines below a small one run beside a tall one, not behind it.
  // Where all lines go straight down and none has a name, two ranks are closer.
  const calm = runs.map(
    (list, i) =>
      !list.length &&
      !down.some(
        ({ edge, a, b }) => edge.label && rank.get(a)! <= i && rank.get(b)! > i
      )
  )
  const tops: number[] = []
  let y = 0
  ranks.forEach((row, i) => {
    tops.push(y)
    for (const c of row) c.y = y
    y +=
      Math.max(...row.map((c) => c.h)) +
      (calm[i] ? NEAR : RANK) +
      (lanes[i] - 1) * LANE
  })

  const lines: Drawn[] = down.map((line) => {
    const { edge, via, turned, x0, x1, a } = line
    const first = via[0]
    const from = rank.get(a)!
    // Straight down through a rank, sideways only in the room between two ranks.
    const points: Point[] = [[x0, first.y + first.h]]
    let x = x0
    via.slice(1).forEach((cell, i) => {
      const to = i === via.length - 2 ? x1 : cell.x
      const gap = from + i
      const run = runs[gap].find((one) => one.line === line)
      if (run) {
        const bottom = tops[gap + 1] - RANK / 2
        const side = bottom - (lanes[gap] - 1 - run.lane) * LANE
        points.push([x, side], [to, side])
      }
      x = to
    })
    points.push([x1, via.at(-1)!.y])
    if (turned) points.reverse()
    const [tipX, tipY] = points.at(-1)!
    return {
      from: edge.of ?? edge.from,
      to: edge.to,
      by: edge.of && edge.from,
      points,
      tip: { x: tipX, y: tipY, to: turned ? "up" : "down" },
      middle: { x: 0, y: 0 },
      label: edge.label ? { text: edge.label, x: 0, y: 0 } : null,
      maybe: Boolean(edge.conditional),
      link: false,
    }
  })
  for (const e of edges) {
    if (e.from !== e.to) continue
    const c = cells.get(e.from)!
    const right = c.x + c.w / 2
    const middle = c.y + c.h / 2
    lines.push({
      from: e.from,
      to: e.to,
      points: [
        [right, middle - 9],
        [right + 22, middle - 9],
        [right + 22, middle + 9],
        [right, middle + 9],
      ],
      tip: { x: right, y: middle + 9, to: "left" },
      middle: { x: 0, y: 0 },
      label: e.label ? { text: e.label, x: 0, y: 0 } : null,
      maybe: Boolean(e.conditional),
      link: false,
    })
  }

  setNames(
    lines,
    [...cells.values()].map((c) => [
      c.x - c.w / 2,
      c.y,
      c.x + c.w / 2,
      c.y + c.h,
    ])
  )

  let least = Infinity
  let most = -Infinity
  const reach = (from: number, to: number) => {
    least = Math.min(least, from)
    most = Math.max(most, to)
  }
  for (const c of ranks.flat()) reach(c.x - c.w / 2, c.x + c.w / 2)
  for (const { points, label } of lines) {
    for (const [px] of points) reach(px, px)
    if (!label) continue
    reach(label.x, label.x + wide(label.text, SUB) + 5)
  }
  if (!cells.size) reach(0, 0)
  return {
    cells: [...cells.values()],
    lines,
    left: least,
    width: most - least,
    height: y - (calm.at(-1) ? NEAR : RANK),
  }
}

type Run = { line: unknown; from: number; to: number; lane: number }

/** Gives each run a lane, the first at the top, so that few of them cross. Returns how many lanes there are. */
function inLanes(runs: Run[]): number {
  const span = (a: Run) => [Math.min(a.from, a.to), Math.max(a.from, a.to)]
  const touch = (a: Run, b: Run) => {
    const [[a0, a1], [b0, b1]] = [span(a), span(b)]
    return a0 < b1 + 12 && b0 < a1 + 12
  }
  const inside = (x: number, a: Run) => span(a)[0] < x && x < span(a)[1]
  /** What it costs when `a` is above `b`: crossings, and most of all lines on top of each other. */
  const cost = (a: Run, b: Run) =>
    Number(inside(a.to, b)) +
    Number(inside(b.from, a)) +
    (Math.abs(a.to - b.from) < 6 ? 5 : 0)
  const order = [...runs].sort((a, b) => span(a)[0] - span(b)[0])
  for (let turn = 0; turn < order.length; turn += 1)
    for (let i = 1; i < order.length; i += 1) {
      const [a, b] = [order[i - 1], order[i]]
      if (cost(a, b) > cost(b, a)) [order[i - 1], order[i]] = [b, a]
    }
  order.forEach((run, i) => {
    const above = order.slice(0, i).filter((other) => touch(run, other))
    run.lane = Math.max(-1, ...above.map((other) => other.lane)) + 1
  })
  return Math.max(0, ...runs.map((run) => run.lane)) + 1
}

type Box = [number, number, number, number] // left, top, right, bottom

/** The room of the button on a line, and of the name beside it. */
function around(
  x: number,
  y: number,
  label: { text: string } | null,
  left = false
): Box {
  const side = label ? wide(label.text, SUB) + 20 : 11
  return [x - (left ? side : 11), y - 11, x + (left ? 11 : side), y + 11]
}

/** Puts the button and the name of each line where they cover no node, no other line and no other name, as near to its middle as possible. */
function setNames(lines: Drawn[], nodes: Box[]) {
  const hit = (a: Box, b: Box) =>
    a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]
  const pieces = lines.map(({ points }) =>
    points.slice(1).map(([x, y], i): Box => {
      const [px, py] = points[i]
      return [
        Math.min(x, px) - 1,
        Math.min(y, py) - 1,
        Math.max(x, px) + 1,
        Math.max(y, py) + 1,
      ]
    })
  )
  const taken: Box[] = []
  // Those with a name need the most room, so they choose first.
  const turns = lines
    .map((line, i) => ({ line, i }))
    .sort((a, b) => Number(!!b.line.label) - Number(!!a.line.label))
  for (const { line, i } of turns) {
    const { points } = line
    const half = halfway(points)
    const others = pieces.flatMap((list, j) => (j === i ? [] : list))
    let best = { cost: Infinity, x: half.x, y: half.y, left: false }
    const judge = (x: number, y: number, left = false) => {
      const box = around(x, y, line.label, left)
      const cost =
        (left ? 6 : 0) +
        Math.hypot(x - half.x, y - half.y) +
        1000 * nodes.filter((one) => hit(box, one)).length +
        1000 * taken.filter((one) => hit(box, one)).length +
        300 * others.filter((one) => hit(box, one)).length
      if (cost < best.cost) best = { cost, x, y, left }
      if (line.label && !left) judge(x, y, true)
    }
    judge(half.x, half.y)
    points.slice(1).forEach(([x, y], k) => {
      const [px, py] = points[k]
      const steps = Math.ceil(Math.hypot(x - px, y - py) / 8)
      for (let n = 0; n <= steps; n += 1)
        judge(px + ((x - px) * n) / steps, py + ((y - py) * n) / steps)
    })
    line.middle = { x: best.x, y: best.y }
    if (line.label) {
      const [x0] = around(best.x, best.y, line.label, best.left)
      line.label.x = best.left ? x0 + 5 : best.x + 15
      line.label.y = best.y
    }
    taken.push(around(best.x, best.y, line.label, best.left))
  }
}

/** The point halfway along a line of straight pieces. */
function halfway(points: Point[]) {
  const size = (i: number) =>
    Math.abs(points[i][0] - points[i - 1][0]) +
    Math.abs(points[i][1] - points[i - 1][1])
  let left = 0
  for (let i = 1; i < points.length; i += 1) left += size(i) / 2
  for (let i = 1; i < points.length; i += 1) {
    const long = size(i)
    if (left <= long && long > 0) {
      const part = left / long
      const [[x0, y0], [x1, y1]] = [points[i - 1], points[i]]
      return { x: x0 + (x1 - x0) * part, y: y0 + (y1 - y0) * part }
    }
    left -= long
  }
  return { x: points[0][0], y: points[0][1] }
}

/** A line of straight pieces with round corners. */
function rounded(points: Point[]) {
  let d = `M${points[0]}`
  for (let i = 1; i < points.length - 1; i += 1) {
    const [px, py] = points[i - 1]
    const [x, y] = points[i]
    const [nx, ny] = points[i + 1]
    const before = Math.hypot(x - px, y - py)
    const after = Math.hypot(nx - x, ny - y)
    const r = Math.min(9, before / 2, after / 2)
    if (r < 0.5) {
      d += `L${x},${y}`
      continue
    }
    d += `L${x + ((px - x) / before) * r},${y + ((py - y) / before) * r}`
    d += `Q${x},${y} ${x + ((nx - x) / after) * r},${y + ((ny - y) / after) * r}`
  }
  return `${d}L${points.at(-1)}`
}

export function graphPicture(graph: Graph): Picture {
  const nodes: Placed[] = []
  const lines: Line[] = []
  const put = (part: Part, dx: number, dy: number, above: string) => {
    const depth = above.split(":").length - 1
    for (const c of part.cells) {
      const path = above + c.id
      const x = dx + c.x - c.w / 2
      const y = dy + c.y
      const group = Boolean(c.inner)
      nodes.push({ path, node: c.node!, x, y, w: c.w, h: c.h, group, depth })
      if (!c.inner) continue
      const left = x + (c.w - c.inner.width) / 2 - c.inner.left
      put(c.inner, left, y + HEAD + PAD, `${path}:`)
    }
    for (const {
      points,
      middle,
      tip,
      label,
      from,
      to,
      maybe,
      link,
      by,
    } of part.lines)
      lines.push({
        id: `${above}${from} → ${to}`,
        from: above + from,
        to: above + to,
        d: rounded(points.map(([x, y]) => [x + dx, y + dy])),
        middle: { x: middle.x + dx, y: middle.y + dy },
        tip: tip && { ...tip, x: tip.x + dx, y: tip.y + dy },
        label: label && { ...label, x: label.x + dx, y: label.y + dy },
        maybe,
        link,
        by: by && above + by,
      })
  }
  put(arrange(graph), 0, 0, "")
  return { nodes, lines }
}

/** Members on the left, their tasks in order on the right. */
export function crewPicture(crew: Crew): Picture {
  const left = 220
  const right = 280
  const x = left + 74
  const high = 54
  const middle = x + right / 2
  const box = (node: GraphNode, w: number, px: number, y: number): Placed => ({
    path: node.id,
    node,
    x: px,
    y,
    w,
    h: isEnd(node) ? 26 : high,
    group: false,
    depth: 0,
  })
  const tasks = crew.tasks.map((t, i) => {
    const name = t.name || t.description.trim().split("\n")[0]
    const who = t.agent === null ? undefined : crew.members[t.agent]
    const sub = who?.role.trim() ?? crew.process
    const node = {
      id: `task-${i}`,
      kind: "task",
      title: `${i + 1}. ${name}`,
      sub,
    }
    return box(node, right, x, 56 + i * (high + 30))
  })
  const members = crew.members.map((m, i) => {
    const mine = tasks.filter((_, j) => crew.tasks[j].agent === i)
    const sub = [m.model, ...m.tools.map((t) => t.name)].filter(Boolean)
    const node = {
      id: `member-${i}`,
      kind: "person",
      title: m.role.trim(),
      sub: sub.join(", "),
      model: m.model || undefined,
    }
    const y = mine.length
      ? mine.reduce((sum, t) => sum + t.y, 0) / mine.length
      : 56 + i * (high + 30)
    return box(node, left, 0, y)
  })
  let free = -Infinity
  for (const m of [...members].sort((a, b) => a.y - b.y)) {
    m.y = Math.max(m.y, free)
    free = m.y + high + 14
  }
  const bottom = tasks.length ? tasks.at(-1)!.y + high + 30 : 56
  const start = { id: "__start__", kind: "start" }
  const end = { id: "__end__", kind: "end" }
  const chain = [
    box(start, 60, middle - 30, 0),
    ...tasks,
    box(end, 60, middle - 30, bottom),
  ]
  const lines: Line[] = []
  const line = (a: Placed, b: Placed, more: Partial<Line> & { d: string }) =>
    lines.push({
      id: `${a.path} → ${b.path}`,
      from: a.path,
      to: b.path,
      tip: null,
      label: null,
      maybe: false,
      link: false,
      middle: { x: 0, y: 0 },
      ...more,
    })
  crew.tasks.forEach((t, i) => {
    const m = t.agent === null ? undefined : members[t.agent]
    if (!m) return
    const y0 = m.y + high / 2
    const y1 = tasks[i].y + high / 2
    const half = (left + x) / 2
    const d = `M${left},${y0}C${half},${y0} ${half},${y1} ${x},${y1}`
    line(m, tasks[i], { link: true, d })
  })
  chain.slice(1).forEach((b, i) => {
    const a = chain[i]
    line(a, b, {
      d: `M${middle},${a.y + a.h}L${middle},${b.y}`,
      tip: { x: middle, y: b.y, to: "down" },
    })
  })
  crew.tasks.forEach((t, i) =>
    t.context.forEach((c) => {
      // What comes just before is the arrow already there.
      if (!t.named || c === i - 1 || !tasks[c]) return
      const edge = x + right
      const out = edge + 24 + 12 * Math.abs(i - c)
      const y0 = tasks[c].y + high / 2
      const y1 = tasks[i].y + high / 2
      line(tasks[c], tasks[i], {
        maybe: true,
        d: `M${edge},${y0}C${out},${y0} ${out},${y1} ${edge},${y1}`,
        tip: { x: edge, y: y1, to: "left" },
      })
    })
  )
  return { nodes: [...members, ...chain], lines }
}
