// Draws a graph or a crew as SVG, top to bottom, and lights its nodes up during a run.
import { duration, el, iconPath, svg } from './lib.js'

const RANK = 46, GAP = 28, HEIGHT = 44, PAD = 14, HEAD = 30
const ruler = document.createElement('canvas').getContext('2d')
function wide(text, font) { ruler.font = font; return ruler.measureText(text).width }
const NAME = '600 13px system-ui, sans-serif', SUB = '12px system-ui, sans-serif'
function cut(text, font, max) {
  if (wide(text, font) <= max) return text
  let end = text.length
  while (end > 1 && wide(`${text.slice(0, end)}…`, font) > max) end -= 1
  return `${text.slice(0, end)}…`
}

// ---------- layout: ranks, then order in a rank, then places ----------
function layout(graph) {
  const nodes = new Map(graph.nodes.map((n) => [n.id, { ...n, ...size(n) }]))
  const pairs = new Map()
  for (const e of graph.edges) {
    if (!nodes.has(e.from) || !nodes.has(e.to)) continue
    const key = JSON.stringify([e.from, e.to]), known = pairs.get(key)
    if (known) known.label = [known.label, e.label].filter(Boolean).join(', ')
    else pairs.set(key, { ...e })
  }
  const edges = [...pairs.values()]
  const out = new Map([...nodes.keys()].map((id) => [id, []]))
  for (const e of edges) if (e.from !== e.to) out.get(e.from).push(e)

  // An edge back to a node we are still coming from closes a loop: it is laid out the other way round.
  const seen = new Set(), open = new Set(), order = []
  const visit = (id) => {
    seen.add(id); open.add(id)
    for (const e of out.get(id)) { if (open.has(e.to)) e.back = true; else if (!seen.has(e.to)) visit(e.to) }
    open.delete(id); order.unshift(id)
  }
  for (const id of nodes.keys()) if (!seen.has(id)) visit(id)
  const down = edges.filter((e) => e.from !== e.to).map((e) => ({ edge: e, a: e.back ? e.to : e.from, b: e.back ? e.from : e.to }))
  const rank = new Map(order.map((id) => [id, 0]))
  for (let i = 0; i < order.length; i += 1) {
    let changed = false
    for (const { a, b } of down) if (rank.get(b) < rank.get(a) + 1) { rank.set(b, rank.get(a) + 1); changed = true }
    if (!changed) break
  }
  const last = Math.max(0, ...rank.values())
  if (nodes.has('__end__')) rank.set('__end__', Math.max(rank.get('__end__'), last))

  // A long edge gets a place in every rank it crosses.
  const ranks = Array.from({ length: Math.max(...rank.values()) + 1 }, () => [])
  for (const id of order) { const n = nodes.get(id); n.up = []; n.down = []; ranks[rank.get(id)].push(n) }
  for (const line of down) {
    line.via = [nodes.get(line.a)]
    for (let r = rank.get(line.a) + 1; r < rank.get(line.b); r += 1) {
      const bend = { bend: true, w: 12, h: 0, up: [], down: [] }
      ranks[r].push(bend); line.via.push(bend)
    }
    line.via.push(nodes.get(line.b))
    for (let i = 1; i < line.via.length; i += 1) { line.via[i - 1].down.push(line.via[i]); line.via[i].up.push(line.via[i - 1]) }
  }
  const number = () => ranks.forEach((row) => row.forEach((n, i) => { n.i = i }))
  const crossings = () => {
    let count = 0
    for (const row of ranks) {
      const lines = row.flatMap((n) => n.down.map((m) => [n.i, m.i]))
      for (let i = 0; i < lines.length; i += 1) for (let j = i + 1; j < lines.length; j += 1) if ((lines[i][0] - lines[j][0]) * (lines[i][1] - lines[j][1]) < 0) count += 1
    }
    return count
  }
  const mean = (list, f) => list.reduce((s, n) => s + f(n), 0) / list.length
  number()
  let best = { count: crossings(), rows: ranks.map((r) => [...r]) }
  for (let turn = 0; turn < 12 && best.count > 0; turn += 1) {
    const side = turn % 2 ? 'down' : 'up'
    for (const row of side === 'up' ? ranks : [...ranks].reverse()) {
      const at = new Map(row.map((n) => [n, n[side].length ? mean(n[side], (m) => m.i) : n.i]))
      row.sort((a, b) => at.get(a) - at.get(b)); row.forEach((n, i) => { n.i = i })
    }
    const count = crossings()
    if (count < best.count) best = { count, rows: ranks.map((r) => [...r]) }
  }
  best.rows.forEach((row, r) => { ranks[r] = row }); number()

  // Each node goes to the middle of its neighbours; two packings, from the left and the right, share the room.
  for (const row of ranks) { let x = 0; for (const n of row) { n.x = x + n.w / 2; x += n.w + GAP }; for (const n of row) n.x -= (x - GAP) / 2 }
  for (let turn = 0; turn < 24; turn += 1) {
    for (const row of turn % 2 ? [...ranks].reverse() : ranks) {
      const wish = row.map((n) => { const near = turn > 16 ? [...n.up, ...n.down] : turn % 2 ? n.down : n.up; return near.length ? mean(near, (m) => m.x) : n.x })
      const room = (i) => (row[i - 1].w + row[i].w) / 2 + GAP
      const left = [...wish], right = [...wish]
      for (let i = 1; i < row.length; i += 1) left[i] = Math.max(left[i], left[i - 1] + room(i))
      for (let i = row.length - 2; i >= 0; i -= 1) right[i] = Math.min(right[i], right[i + 1] - room(i + 1))
      row.forEach((n, i) => { n.x = (left[i] + right[i]) / 2 })
    }
  }
  let y = 0
  for (const row of ranks) {
    const tall = Math.max(...row.map((n) => n.h))
    for (const n of row) { n.y = y + tall / 2; n.rowTall = tall }
    y += tall + RANK
  }
  const all = ranks.flat(), loops = edges.filter((e) => e.from === e.to)
  let least = Math.min(...all.map((n) => n.x - n.w / 2)), most = Math.max(...all.map((n) => n.x + n.w / 2), ...loops.map((e) => { const n = nodes.get(e.from); return n.x + n.w / 2 + 34 }))

  // Lines leave and arrive side by side, in the order of where they go.
  const ends = new Map()
  const port = (n, side, line, other) => { const key = `${n.id} ${side}`; if (!ends.has(key)) ends.set(key, { n, list: [] }); ends.get(key).list.push({ line, x: other.x }) }
  for (const line of down) { port(line.via[0], 'down', line, line.via[1]); port(line.via.at(-1), 'up', line, line.via.at(-2)) }
  for (const [key, { n, list }] of ends) {
    list.sort((a, b) => a.x - b.x || (a.line.edge.back ? 1 : 0) - (b.line.edge.back ? 1 : 0))
    const step = Math.min(22, (n.w - 24) / list.length)
    list.forEach((p, i) => { p.line[key.endsWith('down') ? 'x0' : 'x1'] = n.x + (i - (list.length - 1) / 2) * step })
  }
  const drawn = down.map((line) => {
    const { edge, via } = line, first = via[0], end = via.at(-1)
    const points = [[line.x0, first.y + first.h / 2]]
    for (const bend of via.slice(1, -1)) points.push([bend.x, bend.y - bend.rowTall / 2], [bend.x, bend.y + bend.rowTall / 2])
    points.push([line.x1, end.y - end.h / 2])
    if (edge.back) points.reverse()
    const near = edge.back ? points.length - 2 : 0
    return { ...edge, d: curve(points), tip: points.at(-1), up: Boolean(edge.back), label: edge.label, at: [(points[near][0] + points[near + 1][0]) / 2, (points[near][1] + points[near + 1][1]) / 2] }
  })
  for (const e of loops) {
    const n = nodes.get(e.from), x = n.x + n.w / 2
    drawn.push({ ...e, d: `M${x},${n.y - 9}c26,-10 26,28 4,18`, tip: [x, n.y + 9], left: true, at: [x + 26, n.y] })
  }
  for (const e of drawn) if (e.label) { const half = wide(e.label, SUB) / 2 + 6; least = Math.min(least, e.at[0] - half); most = Math.max(most, e.at[0] + half) }
  return { nodes: [...nodes.values()], edges: drawn, left: least, width: most - least, height: y - RANK }
}
function curve(points) {
  let d = `M${points[0]}`
  for (let i = 1; i < points.length; i += 1) {
    const [x0, y0] = points[i - 1], [x1, y1] = points[i], middle = (y0 + y1) / 2
    d += x0 === x1 ? `L${x1},${y1}` : `C${x0},${middle} ${x1},${middle} ${x1},${y1}`
  }
  return d
}

const plain = { start: 'Start', end: 'End' }
function about(n) {
  if (n.sub !== undefined) return n.sub
  if (n.kind === 'tools') return n.tools.map((t) => t.name).join(', ') || 'no tools'
  if (n.kind === 'graph') return ''
  if (n.asks) return 'asks a question'
  return n.kind === 'function' ? (n.file ? `${n.file}:${n.line}` : n.from) : n.kind
}
function size(n) {
  if (n.kind in plain) return { w: 58, h: 24 }
  if (n.kind === 'graph' && n.graph) {
    n.inner = layout(n.graph)
    return { w: Math.max(n.inner.width + 2 * PAD, wide(n.id, NAME) + 110), h: n.inner.height + HEAD + 2 * PAD, inner: n.inner }
  }
  const text = Math.max(wide(n.title ?? n.id, NAME), Math.min(wide(about(n), SUB), 190), 74)
  return { w: Math.min(260, Math.ceil(text) + 62), h: HEIGHT }
}

// ---------- a crew: members on the left, their tasks in order on the right ----------
function crewLayout(crew) {
  const left = 210, right = 270, between = 74, high = 50, x = left + between + right / 2
  const place = (n, w, cx, y) => ({ ...n, w, h: high, x: cx, y })
  const tasks = crew.tasks.map((t, i) => place({
    id: `task-${i}`, kind: 'task', title: `${i + 1}. ${t.name || t.description.trim().split('\n')[0]}`, sub: crew.members[t.agent]?.role.trim() ?? crew.process,
  }, right, x, 70 + i * (high + 30)))
  const members = crew.members.map((m, i) => {
    const mine = tasks.filter((_, j) => crew.tasks[j].agent === i)
    return place({ id: `member-${i}`, kind: 'person', title: m.role.trim(), sub: [m.model, ...m.tools.map((t) => t.name)].filter(Boolean).join(', ') }, left, left / 2,
      mine.length ? mine.reduce((s, t) => s + t.y, 0) / mine.length : 70 + i * (high + 30))
  })
  const sorted = [...members].sort((a, b) => a.y - b.y)
  sorted.forEach((m, i) => { m.y = Math.max(m.y, i ? sorted[i - 1].y + high + 14 : 25) })
  const bottom = tasks.length ? tasks.at(-1).y + high / 2 + 30 : 60
  const start = { id: '__start__', kind: 'start', title: 'Message', w: 76, h: 24, x, y: 12 }, end = { id: '__end__', kind: 'end', title: 'Reply', w: 76, h: 24, x, y: bottom + 12 }
  const straight = (a, b) => ({ from: a.id, to: b.id, d: `M${x},${a.y + a.h / 2}L${x},${b.y - b.h / 2}`, tip: [x, b.y - b.h / 2] })
  const chain = [start, ...tasks, end]
  const edges = chain.slice(1).map((n, i) => straight(chain[i], n))
  let most = x + right / 2
  crew.tasks.forEach((t, i) => t.context.forEach((c) => {
    if (!t.named || c === i - 1) return // what comes just before is the arrow already there
    const a = tasks[c], b = tasks[i], edge = x + right / 2, out = 18 + 9 * Math.abs(i - c)
    if (!a) return
    most = Math.max(most, edge + out)
    edges.push({ from: a.id, to: b.id, context: true, d: `M${edge},${a.y}C${edge + out * 1.3},${a.y} ${edge + out * 1.3},${b.y} ${edge},${b.y}`, tip: [edge, b.y], left: true })
  }))
  const links = tasks.flatMap((t, i) => {
    const m = members[crew.tasks[i].agent]
    return m ? [{ from: m.id, to: t.id, link: true, d: `M${left},${m.y}C${left + between / 2},${m.y} ${left + between / 2},${t.y} ${left + between},${t.y}` }] : []
  })
  return { nodes: [start, end, ...tasks, ...members], edges: [...links, ...edges], left: 0, width: most, height: Math.max(end.y + 12, ...members.map((m) => m.y + high / 2)) }
}

// ---------- drawing ----------
export function picture(inside, onselect) {
  const plan = inside.crew ? crewLayout(inside.crew) : layout(inside.graph)
  const nodes = new Map(), edges = []
  const margin = 24, width = plan.width + 2 * margin, height = plan.height + 2 * margin
  const root = svg('svg', { class: 'drawing', width, height, viewBox: `0 0 ${width} ${height}`, role: 'group', 'aria-label': inside.crew ? 'Crew' : 'Graph' })
  draw(plan, root, margin - plan.left, margin, '')

  function draw(part, parent, dx, dy, above) {
    const group = svg('g', { transform: `translate(${dx},${dy})` }), labels = []
    for (const e of part.edges) {
      const [x, y] = e.tip ?? [], arrow = e.link ? null : svg('path', { class: 'tip', d: e.left ? `M${x},${y}l7,-4v8z` : e.up ? `M${x},${y}l-4,7h8z` : `M${x},${y}l-4,-7h8z` })
      const line = svg('g', { class: `edge${e.conditional ? ' maybe' : ''}${e.link ? ' link' : ''}${e.context ? ' context' : ''}` }, svg('path', { class: 'line', d: e.d }), arrow)
      if (e.label) labels.push(svg('text', { class: 'choice', x: e.at[0], y: e.at[1] + 4, 'text-anchor': 'middle' }, e.label))
      edges.push({ from: above + e.from, to: above + e.to, line, link: e.link, context: e.context })
      group.append(line)
    }
    group.append(...labels) // over every line
    for (const n of part.nodes) group.append(node(n, above))
    parent.append(group)
  }

  function node(n, above) {
    const path = above + n.id, left = n.x - n.w / 2, top = n.y - n.h / 2, title = n.title ?? plain[n.kind] ?? n.id
    if (n.kind in plain) {
      const g = svg('g', { class: 'end' }, svg('rect', { x: left, y: top, width: n.w, height: n.h, rx: n.h / 2 }), svg('text', { x: n.x, y: n.y + 4, 'text-anchor': 'middle' }, title))
      nodes.set(path, { g }); return g
    }
    const pick = () => onselect(path, n)
    const sub = svg('text', { class: 'sub', x: left + 34, y: top + (n.inner ? 0 : n.h / 2 + 15) })
    const badge = svg('g', { class: 'badge', transform: `translate(${left + n.w - 22},${top + (n.inner ? 9 : n.h / 2 - 7)})` })
    const g = svg('g', {
      class: `node kind-${n.kind}`, role: 'button', tabindex: 0, 'aria-label': title, 'data-path': path, onclick: pick,
      onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick() } },
    }, svg('title', {}, title), svg('rect', { class: 'box', x: left, y: top, width: n.w, height: n.h, rx: 6 }),
    svg('g', { transform: `translate(${left + 11},${top + (n.inner ? 8 : n.h / 2 - 8)})` }, svg('path', { class: 'glyph', d: iconPath(n.asks ? 'question' : n.kind) })),
    svg('text', { class: 'name', x: left + 34, y: top + (n.inner ? 20 : n.h / 2 - 3) }, cut(title, NAME, n.w - 62)), n.inner ? null : sub, badge)
    if (n.inner) sub.setAttribute('text-anchor', 'end'), sub.setAttribute('x', left + n.w - 28), sub.setAttribute('y', top + 20), g.append(sub)
    const words = n.inner ? '' : cut(about(n), SUB, n.w - 44)
    sub.textContent = words
    nodes.set(path, { g, sub, badge, words, title })
    if (!n.inner) return g
    const whole = svg('g', {}, g)
    draw(n.inner, whole, left + (n.w - n.inner.width) / 2 - n.inner.left, top + HEAD + PAD, `${path}:`)
    return whole
  }

  const MARKS = { done: 'check', failed: 'x', waiting: 'question', stopped: 'stop', running: 'play' }
  return {
    root, width, height,
    select(path) { for (const [id, n] of nodes) n.g.classList.toggle('picked', id === path) },
    // steps: what a run did so far, in order. ended: how it ended, if it did.
    show(steps, ended) {
      const latest = new Map(), count = new Map()
      for (const s of steps) { latest.set(s.path, s); count.set(s.path, (count.get(s.path) ?? 0) + 1) }
      for (const [path, s] of [...latest]) {
        const who = inside.crew?.tasks[Number(path.split('-')[1])]?.agent
        if (path.startsWith('task-') && who !== undefined && who !== null) latest.set(`member-${who}`, { ...s, quiet: true })
      }
      for (const [path, n] of nodes) {
        if (!n.badge) { continue }
        const s = latest.get(path)
        for (const state of Object.keys(MARKS)) n.g.classList.toggle(state, s?.state === state)
        n.g.classList.toggle('idle', steps.length > 0 && !s)
        n.badge.replaceChildren(...(s ? [svg('path', { d: iconPath(MARKS[s.state]), transform: 'scale(.88)' })] : []))
        const took = s && !s.quiet ? (s.state === 'running' ? duration(Date.now() / 1000 - (s.since ?? s.started)) : s.seconds === undefined ? '' : duration(s.seconds)) : ''
        const times = count.get(path) > 1 ? ` × ${count.get(path)}` : ''
        n.sub.textContent = took ? took + times : n.words
        n.g.setAttribute('aria-label', s ? `${n.title}, ${s.state}` : n.title)
      }
      // An arrow counts as taken when it leads from the group of nodes that ran just before.
      const taken = new Set(), groups = new Map()
      for (const s of steps) {
        const above = inside.crew ? '' : s.path.slice(0, -s.name.length)
        if (!groups.has(above)) groups.set(above, { before: [`${above}__start__`], now: [] })
        const group = groups.get(above)
        if (group.now.length && group.now.every((p) => p.seconds !== undefined && p.started + p.seconds <= s.started + 0.005)) { group.before = group.now.map((p) => p.path); group.now = [] }
        group.now.push(s)
        for (const e of edges) if (e.to === s.path && !e.link && (inside.crew || group.before.includes(e.from))) taken.add(e)
      }
      for (const [above, group] of groups) {
        if (above ? latest.get(above.slice(0, -1))?.state !== 'done' : ended !== 'completed') continue
        for (const e of edges) if (e.to === `${above}__end__` && !e.link && group.now.some((s) => s.path === e.from)) taken.add(e)
      }
      for (const [path, n] of nodes) if (!n.badge) n.g.classList.toggle('taken', [...taken].some((e) => e.from === path || e.to === path))
      for (const e of edges) e.line.classList.toggle('taken', taken.has(e) || Boolean(e.link && latest.get(e.to)?.state === 'running'))
    },
  }
}
