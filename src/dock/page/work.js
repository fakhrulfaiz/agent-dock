// What an agent without a graph does: its plan, each step, and the files it changed.
import { duration, el, mark } from './lib.js'

const lineKind = (line) => (line.startsWith('@@') ? 'at' : { '+': 'added', '-': 'removed' }[line[0]] ?? null)
const counts = ({ added, removed }) => [added ? el('span', { class: 'plus' }, `+${added}`) : null, removed ? el('span', { class: 'minus' }, `−${removed}`) : null]

// One change of one file.
export function diff(change) {
  const words = change.text === null ? 'Too large to show' : change.text === '' ? (change.new ? 'An empty file' : 'Only spaces at the end or line endings change') : null
  return el('div', { class: 'diff' }, el('div', { class: 'bar' }, el('span', { class: 'mono path' }, change.path), change.new ? el('span', { class: 'muted' }, 'new') : null, counts(change)),
    words ? el('p', { class: 'muted' }, words) : el('pre', { tabindex: 0, 'aria-label': `Change of ${change.path}` }, change.text.split('\n').map((line) => el('span', { class: lineKind(line) }, line || ' '))),
    change.cut ? el('p', { class: 'cut' }, `${change.cut} more lines are not shown`) : null)
}
export const changesOf = (step) => [...(step?.work?.changes ?? []).map(diff), step?.work?.more ? el('p', { class: 'cut' }, `${step.work.more} more files are not shown`) : null].filter(Boolean)

// A line that opens. `opened` remembers which are open, as everything is drawn again while the agent works.
function row(key, opened, head, inside) {
  if (!inside.length) return el('li', {}, el('div', { class: 'line' }, head))
  const box = el('details', { open: opened.has(key) }, el('summary', { class: 'line', 'data-key': key }, head), el('div', { class: 'inside' }, inside))
  box.addEventListener('toggle', () => { if (box.open) opened.add(key); else opened.delete(key) })
  return el('li', {}, box)
}

export function stepList(steps, opened, prefix = '') {
  return el('ol', { class: 'did' }, steps.map((s) => {
    const w = s.work, inside = w ? [w.command && w.command !== s.name ? el('pre', {}, w.command) : null, ...changesOf(s), w.output ? el('pre', { class: 'output' }, w.output) : null, w.output_cut ? el('p', { class: 'cut' }, 'The rest of the output is not shown') : null].filter(Boolean) : []
    return row(`${prefix}${s.id}`, opened, [mark(s.state), el('span', { class: `what ${w?.command ? 'mono' : ''}` }, s.name), el('span', { class: 'num muted' }, s.seconds === undefined ? '' : duration(s.seconds))], inside)
  }))
}

// The files that steps changed, each with all its changes. Only what was really done counts.
export function changedFiles(steps, opened) {
  const files = new Map()
  for (const s of steps) if (s.state === 'done') for (const c of s.work?.changes ?? []) files.set(c.path, [...(files.get(c.path) ?? []), c])
  if (!files.size) return null
  const sum = (list, k) => list.reduce((n, c) => n + c[k], 0)
  return el('section', {}, el('h3', {}, 'Changed files'), el('ul', { class: 'did' }, [...files].map(([path, list]) =>
    row(`file ${path}`, opened, [el('span', { class: 'what mono' }, path), list[0].new ? el('span', { class: 'muted' }, 'new') : null, counts({ added: sum(list, 'added'), removed: sum(list, 'removed') })], list.map(diff)))))
}

const plan = (entries) => el('ol', { class: 'plan' }, entries.map((e) => el('li', { class: e.state }, e.text, el('span', { class: 'sr' }, { running: ' (now)', done: ' (done)' }[e.state] ?? ''))))

// turns: [{ text, state, steps, plan, seconds }], oldest first.
export function work(turns, opened) {
  const real = (t) => t.steps.filter((s) => s.path !== 'plan')
  return el('div', { class: 'sheet work' }, changedFiles(turns.flatMap(real), opened),
    ...turns.map((t, i) => el('section', {}, el('div', { class: 'bar' }, el('h3', {}, t.text), mark(t.state)), t.plan?.length ? plan(t.plan) : null,
      real(t).length ? stepList(real(t), opened, `${i} `) : el('p', { class: 'muted' }, t.state === 'running' ? 'No steps yet' : 'No steps'))).reverse())
}
