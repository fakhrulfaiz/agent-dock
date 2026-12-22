import { $, announce, button, cancel, clock, duration, el, filePath, get, icon, iconButton, kept, mark, of, send, session, token } from './lib.js'
import { Chat } from './chat.js'
import { ModelPicker } from './models.js'
import { editor, listing } from './code.js'
import { picture } from './graph.js'
import { changedFiles, stepList, work } from './work.js'
import { field, forget, naming, newAgent } from './new.js'

const TABS = [['graph', 'Graph'], ['code', 'Code'], ['runs', 'Runs'], ['settings', 'Settings']]
let agents = [], runs = [], canEdit = false, kinds = {}, starters = [], timer = null, view = null
const chats = new Map(), looks = new Map(), drafts = new Map() // drafts: "agent path" -> { text, version, saved }

const kindOf = (a) => kinds[a.framework] ?? { name: a.framework }
// Agents without a picture have their work in its place.
const firstTab = (a) => (kindOf(a).picture ? 'graph' : 'work')
const tabsOf = (a) => [[firstTab(a), kindOf(a).picture ? 'Graph' : 'Work'], ...TABS.slice(1)]
const agentOf = (id) => agents.find((a) => a.id === id)
const link = (id, tab = 'graph', rest = '') => `#/a/${id}/${tab}${rest && `/${encodeURIComponent(rest)}`}`
const go = (hash) => { if (location.hash === hash) route(); else location.hash = hash }
const place = (id, where) => el('a', { href: link(id, 'code', `${where.file}:${Math.round(where.line)}`) }, `${where.file}:${Math.round(where.line)}`)
const problemLine = (id, words, where) => el('div', { class: 'strip bad', role: 'alert' }, el('span', {}, words), where ? place(id, where) : null)
const key = (id, path) => `${id} ${path}`
const dirty = (id) => [...drafts].some(([k, d]) => k.startsWith(`${id} `) && d.text !== d.saved)

function chatOf(id) {
  if (!chats.has(id)) chats.set(id, new Chat(agentOf(id), {
    changed: (chat, ended) => { if (view?.id === id) { view.pinned = null; view.live?.() } if (ended) refresh() },
    place: (where) => place(id, where), collapse: () => collapse(true),
  }))
  return chats.get(id)
}

// A state in one word: what the service knows, and what this page found when it loaded the files.
function stateOf(a) {
  const it = looks.get(a.id)
  return runs.some((r) => r.agent === a.id) ? 'running' : it && it.version === a.version && !it.ok ? 'failed' : a.state
}

// What is in an agent, asked again when its files changed.
function look(id, fresh = false) {
  const version = agentOf(id)?.version, known = looks.get(id)
  if (known && known.version === version && !fresh) return known.asked
  const asked = get(of(id, `/inside${fresh ? '?fresh=1' : ''}`))
  const it = { version, asked, ok: true }
  looks.set(id, it)
  asked.then((inside) => { it.ok = inside.ok; drawAgents(); if (view?.id === id) view.head?.() }, () => {})
  asked.catch(() => { if (looks.get(id)?.asked === asked) looks.delete(id) })
  return asked
}

// ---------- agents ----------
function drawAgents() {
  const words = $('filter').value.trim().toLowerCase()
  $('filter').hidden = agents.length < 9 && !words
  const rows = agents.filter((a) => !words || `${a.name} ${a.id}`.toLowerCase().includes(words)).map((a) => {
    const busy = runs.filter((r) => r.agent === a.id).length, state = stateOf(a)
    return { id: a.id, name: a.name, framework: a.framework, state, busy, open: view?.id === a.id }
  })
  const now = JSON.stringify([rows, words])
  if ($('agents').dataset.now === now) return
  $('agents').dataset.now = now
  const focused = document.activeElement?.dataset?.agent
  $('agents').replaceChildren(...rows.map((r) => el('li', {}, el('a', { href: link(r.id), 'data-agent': r.id, 'aria-current': r.open ? 'page' : null },
    el('span', { class: 'name' }, r.name), el('span', { class: 'sub' }, el('span', { class: `state ${r.state}` }, r.state === 'ready' ? kindOf(r).name : r.busy > 1 ? `Running ${r.busy}` : { needs_key: 'Needs a key', failed: 'Failed', running: 'Running' }[r.state]))))),
  ...(rows.length ? [] : [el('li', { class: 'empty' }, words ? 'No match' : 'No agents')]))
  if (focused) $('agents').querySelector(`[data-agent="${CSS.escape(focused)}"]`)?.focus()
}

async function refresh() {
  if (!token.get()) return false
  try {
    const [a, r] = await Promise.all([get('/agents'), get('/runs')])
    const before = view && agentOf(view.id)
    agents = a.agents; runs = r.runs; canEdit = a.edit === true; kinds = a.kinds; starters = a.starters
    $('new').hidden = !canEdit; $('lost').hidden = true
    for (const [id, chat] of chats) { const agent = agentOf(id); if (agent) chat.update(agent); else if (!chat.busy) chats.delete(id) }
    drawAgents()
    const count = runs.length
    $('activity').replaceChildren(icon('pulse'), 'Activity', count ? el('span', { class: 'count' }, count) : '')
    const after = view && agentOf(view.id)
    if (view?.id && !after) go('#/')
    else if (view) { if (before && before.version !== after.version) view.changed?.(); view.refresh?.() }
    return true
  } catch (error) {
    if (token.get()) { $('lost').textContent = error.message; $('lost').hidden = false }
    return false
  }
}

// ---------- the open agent ----------
function openAgent(id, tab, rest) {
  const agent = agentOf(id), chat = chatOf(id)
  if ($('chat-pane').firstChild !== chat.node) $('chat-pane').replaceChildren(chat.node)
  if (view?.id === id && view.tab === tab && view.follow?.(rest)) return
  view?.leave?.()
  const same = view?.id === id, pinned = same ? view.pinned : null
  const name = el('h2'), state = el('span'), trouble = el('div'), body = el('div', { class: `tab ${tab}` })
  const check = button('Check', async () => {
    check.disabled = true; check.textContent = 'Checking…'
    try { const inside = await look(id, true); announce(inside.ok ? 'OK' : inside.problem); check.textContent = inside.ok ? 'Loads' : 'Fails'; drawTrouble(); view.changed?.(true) } catch (e) { check.textContent = 'Check'; showTrouble([problemLine(id, e.message)]) }
    check.disabled = false; setTimeout(() => { check.textContent = 'Check' }, 2500)
  }, { id: 'check' })
  const showTrouble = (lines) => trouble.replaceChildren(...lines)
  const mine = view = { id, tab, pinned }
  const head = () => {
    const a = agentOf(id); if (!a) return
    name.textContent = a.name
    state.replaceChildren(mark(stateOf(a)), el('span', { class: 'muted' }, kindOf(a).name, a.model ? ` · ${a.model}` : ''))
  }
  const drawTrouble = async () => {
    const lines = [], a = agentOf(id)
    try {
      const inside = await look(id)
      chat.offer(inside.models, inside.model)
      if (view !== mine) return
      if (!inside.ok) lines.push(problemLine(id, inside.problem, inside.where))
      const missing = inside.env.filter((e) => !e.set).map((e) => e.name)
      if (missing.length) lines.push(el('div', { class: 'strip warn' }, `Not set: ${missing.join(', ')}`))
      for (const w of inside.warnings ?? []) lines.push(el('div', { class: 'strip warn' }, w))
    } catch (e) { if (view !== mine || !a) return; lines.push(problemLine(id, e.message)) }
    showTrouble(lines)
  }
  const tabs = el('nav', { class: 'tabs', 'aria-label': 'Agent' }, tabsOf(agent).map(([t, label]) => el('a', { href: link(id, t), 'aria-current': t === tab ? 'page' : null }, label, t === 'code' && dirty(id) ? el('span', { class: 'unsaved' }, ' · unsaved') : null)))
  $('view').replaceChildren(el('header', {}, el('div', { class: 'bar' }, name, state, el('span', { class: 'grow' }), check), tabs), trouble, body)
  mine.head = head; head(); drawTrouble()
  const part = { graph: graphTab, work: workTab, code: codeTab, runs: runsTab, settings: settingsTab }[tab](mine, id, body, rest)
  Object.assign(mine, part)
  mine.refresh = () => { head(); part.refresh?.() }
  mine.changed = (checked) => { if (!checked) drawTrouble(); part.changed?.() }
}

// ---------- graph ----------
function graphTab(mine, id, body) {
  const canvas = el('div', { class: 'canvas', tabindex: -1 }), bottom = el('section', { class: 'inspector', 'aria-label': 'Details', hidden: true }), caption = el('div', { class: 'caption', 'aria-live': 'off' })
  body.append(el('div', { class: 'board' }, canvas, caption), bottom)
  let drawing = null, inside = null, ticking = null, picked = null
  const fit = () => {
    if (!drawing) return
    const scale = Math.min(1, Math.max(0.55, Math.min((canvas.clientWidth - 2) / drawing.width, Math.max(1, (canvas.clientHeight - 2) / drawing.height))))
    drawing.root.setAttribute('width', drawing.width * scale); drawing.root.setAttribute('height', drawing.height * scale)
  }
  const watch = new ResizeObserver(fit); watch.observe(canvas)
  const live = () => {
    if (!drawing) return
    const chat = chatOf(id), other = runs.find((r) => r.agent === id && r.task !== chat.task)
    const run = mine.pinned ?? (chat.run?.state === 'running' || !other ? chat.run : { ...other, state: 'running', other: true })
    drawing.show(run?.steps ?? [], run?.state)
    canvas.classList.toggle('used', Boolean(run?.steps.length))
    const running = run?.state === 'running'
    caption.replaceChildren(...(run ? [mark(run.state), el('span', {}, mine.pinned ? clock(run.started) : run.other ? 'from another client' : ''), el('span', { class: 'num' }, duration(running ? Math.max(0, Date.now() / 1000 - run.started) : run.seconds)),
      mine.pinned ? button('Clear', () => { mine.pinned = null; live() }, { class: 'quiet' }) : null].filter(Boolean) : []))
    clearTimeout(ticking)
    if (running) ticking = setTimeout(live, 200)
  }
  const pick = (path, node) => {
    picked = path; drawing.select(path)
    bottom.replaceChildren(details(id, node, () => { bottom.hidden = true; picked = null; drawing.select(null); canvas.querySelector(`[data-path="${CSS.escape(path)}"]`)?.focus() }))
    bottom.hidden = false; bottom.scrollTop = 0
    requestAnimationFrame(() => { fit(); canvas.querySelector('.picked')?.scrollIntoView({ block: 'nearest', inline: 'nearest' }) })
  }
  const load = async () => {
    if (!drawing) canvas.replaceChildren(el('p', { class: 'empty' }, 'Loading…'))
    try {
      const asked = await look(id)
      if (view !== mine || asked === inside) return
      inside = asked
      if (!inside.ok) { drawing = null; bottom.hidden = true; canvas.replaceChildren(el('p', { class: 'empty' }, 'No graph while the agent does not load')); caption.replaceChildren(); return }
      drawing = picture(inside, pick)
      canvas.replaceChildren(drawing.root); fit(); live()
      if (picked) { const node = canvas.querySelector(`[data-path="${CSS.escape(picked)}"]`); if (node) node.dispatchEvent(new MouseEvent('click')); else bottom.hidden = true }
    } catch (e) { if (view === mine) canvas.replaceChildren(el('p', { class: 'empty' }, e.message)) }
  }
  load()
  return { live, refresh: live, changed: load, leave: () => { watch.disconnect(); clearTimeout(ticking) } }
}

// ---------- work, for agents without a graph ----------
function workTab(mine, id, body) {
  const scroll = el('div', { class: 'scroll' }), opened = new Set()
  body.append(scroll)
  let shown = ''
  const live = () => {
    const chat = chatOf(id), turns = [...chat.turns]
    for (const r of runs) if (r.agent === id && r.task !== chat.task) turns.push({ text: `${r.message || '(empty)'} · from another client`, state: r.state === 'waiting' ? 'queued' : r.state, steps: r.steps })
    const now = JSON.stringify(turns)
    if (now === shown) return
    shown = now
    const focused = document.activeElement?.dataset?.key
    scroll.replaceChildren(turns.length ? work(turns, opened) : el('p', { class: 'empty' }, 'Nothing in this conversation yet. Earlier work is under ', el('a', { href: link(id, 'runs') }, 'Runs')))
    if (focused) scroll.querySelector(`[data-key="${CSS.escape(focused)}"]`)?.focus()
  }
  live()
  return { live, refresh: live }
}

const prose = (label, text) => (text ? [el('h4', {}, label), el('p', { class: 'text prose' }, text)] : [])
function toolList(tools) {
  return el('ul', { class: 'tools-list' }, tools.map((t) => el('li', {}, el('h4', { class: 'mono' }, t.name), t.description ? el('p', { class: 'text' }, t.description) : null,
    t.args.length ? el('dl', { class: 'args' }, t.args.map((a) => [el('dt', {}, el('span', { class: 'mono' }, a.name)), el('dd', {}, a.type, a.default === null ? '' : ` = ${a.default}`, a.description ? el('span', { class: 'muted' }, ` ${a.description}`) : '')])) : null)))
}
function details(id, n, close) {
  const title = n.kind === 'person' ? n.title : n.kind === 'task' ? n.title.match(/^\d+/)[0] : n.id, parts = []
  const inside = looks.get(id), crewPart = el('div')
  if (n.kind === 'person' || n.kind === 'task') inside?.asked.then(({ crew }) => {
    const i = Number(n.id.split('-')[1]), m = crew.members[i], t = crew.tasks[i]
    crewPart.append(...(n.kind === 'person'
      ? [...prose('Goal', m.goal), ...prose('Backstory', m.backstory), ...(m.model ? prose('Model', m.model) : []), ...(m.tools.length ? [el('h4', {}, 'Tools'), toolList(m.tools)] : [])]
      : [...prose('Description', t.description), ...prose('Expected output', t.expected_output), ...prose('Done by', crew.members[t.agent]?.role ?? `chosen by the ${crew.process} process`),
        ...prose('Gets the results of', t.context.map((c) => `Task ${c + 1}`).join(', ')), ...(t.tools.length ? [el('h4', {}, 'Tools'), toolList(t.tools)] : [])]))
  })
  for (const p of n.prompts ?? []) parts.push(el('h4', {}, 'Prompt ', p.name ? el('span', { class: 'mono muted' }, p.name) : null), el('p', { class: 'text prose' }, p.text))
  if (n.tools && n.kind === 'tools') parts.push(toolList(n.tools))
  if (n.source) parts.push(el('h4', {}, 'Source'), listing(n.source, n.file, n.line))
  if (n.from) parts.push(...prose('From', n.from))
  const kinds = { function: 'Function', tools: 'Tools', graph: 'Graph', chain: 'Chain', person: 'Member', task: 'Task', step: 'Step' }
  return el('div', {}, el('div', { class: 'bar' }, el('h3', {}, n.kind === 'task' ? `Task ${title}` : title), n.kind === 'task' ? null : el('span', { class: 'muted' }, kinds[n.kind]), el('span', { class: 'grow' }),
    n.file ? el('a', { href: link(id, 'code', `${n.file}:${n.line}`) }, `${n.file}:${n.line}`) : el('a', { href: link(id, 'code') }, 'Code'), iconButton('Close details', 'x', close)), el('div', { class: 'body' }, crewPart, parts))
}

// ---------- code ----------
function codeTab(mine, id, body, rest) {
  const files = el('ul', { class: 'files' }), pane = el('div', { class: 'file' }), side = el('div', { class: 'side' }, files)
  body.append(side, pane)
  let open = null, listed = []
  if (canEdit) side.append(button('New file', () => {
    const path = el('input', { class: 'mono', 'aria-label': 'File name', placeholder: 'notes.md', required: true }), problem = el('small', { class: 'bad' })
    const form = el('form', { onsubmit: async (e) => {
      e.preventDefault()
      try { await send('PUT', filePath(id, path.value.trim()), { text: '', version: null }); form.remove(); await refresh(); await list(); go(link(id, 'code', path.value.trim())) } catch (error) { problem.textContent = error.message }
    } }, path, problem)
    side.querySelector('form')?.remove(); side.append(form); path.focus()
    path.addEventListener('keydown', (e) => { if (e.key === 'Escape') form.remove() })
  }, { class: 'quiet', icon: 'plus' }))
  const drawFiles = () => files.replaceChildren(...listed.map((f) => {
    const d = drafts.get(key(id, f.path)), changed = d && d.text !== d.saved
    return el('li', {}, el('a', { href: link(id, 'code', f.path), 'aria-current': f.path === open?.path ? 'true' : null }, f.path, changed ? el('span', { class: 'unsaved', title: 'Not saved' }, '•') : null))
  }))
  // The editor knows only \n. A file whose lines all end the Windows way is saved that way again.
  const loaded = ({ text, version }) => { const plain = text.replaceAll('\r\n', '\n'), windows = plain !== text && !/(?<!\r)\n/.test(text); return { text: plain, saved: plain, version, windows } }
  const list = async () => { listed = (await get(of(id, '/files'))).files; if (view === mine) drawFiles() }
  const show = async (target) => {
    const [, path, line] = target.match(/^(.*?)(?::(\d+))?$/)
    if (open?.path === path) { if (line) open.code.goto(Number(line)); return }
    let d = drafts.get(key(id, path))
    try {
      if (!d || d.text === d.saved) { d = loaded(await get(filePath(id, path))); drafts.set(key(id, path), d) }
    } catch (e) { if (view === mine) { open = null; pane.replaceChildren(el('p', { class: 'empty' }, e.message)); drawFiles() } return }
    if (view !== mine) return
    const note = el('div'), save = el('button', { type: 'button', class: 'primary', disabled: true, onclick: () => store() }, 'Save')
    const sync = () => { const changed = d.text !== d.saved; save.disabled = !changed; const item = files.querySelector('[aria-current] .unsaved'); if (Boolean(item) !== changed) drawFiles() }
    const reload = async () => { Object.assign(d, loaded(await get(filePath(id, path)))); open = null; show(target) }
    const store = async (version = d.version) => {
      if (d.text === d.saved) return
      const text = d.text; save.disabled = true
      try {
        const saved = await send('PUT', filePath(id, path), { text: d.windows ? text.replaceAll('\n', '\r\n') : text, version })
        d.saved = text; d.version = saved.version; note.replaceChildren(); announce('Saved')
        await refresh(); mine.changed()
      } catch (e) {
        note.replaceChildren(el('div', { class: 'strip bad', role: 'alert' }, el('span', {}, e.message), ...(e.status === 409 ? [button('Load new version', reload), ...(e.data.version ? [button('Overwrite', () => store(e.data.version))] : [])] : [])))
      }
      sync()
    }
    const code = editor({ path, text: d.text, readonly: !canEdit, onsave: () => store(), onchange: (text) => { d.text = text; sync() } })
    const remove = canEdit && path !== 'agent.yaml' ? iconButton('Delete file', 'trash', () => {
      note.replaceChildren(el('div', { class: 'strip warn' }, el('span', {}, `Move ${path} to the trash folder?`), button('Delete', async () => {
        try { await send('DELETE', filePath(id, path), { version: d.version }); drafts.delete(key(id, path)); open = null; await refresh(); await list(); go(link(id, 'code')) } catch (e) { note.replaceChildren(problemLine(id, e.message)) }
      }, { class: 'danger' }), button('Keep', () => note.replaceChildren())))
    }) : null
    open = { path, code, d, reload }
    pane.replaceChildren(el('div', { class: 'bar' }, el('span', { class: 'mono path' }, path), el('span', { class: 'grow' }), remove, canEdit ? save : el('span', { class: 'muted' }, 'Read only')), note, code.node)
    sync(); drawFiles()
    if (line) code.goto(Number(line))
  }
  const main = () => listed.find((f) => f.path === kindOf(agentOf(id)).file)?.path ?? 'agent.yaml'
  list().then(() => show(rest || main())).catch((e) => { if (view === mine) pane.replaceChildren(el('p', { class: 'empty' }, e.message)) })
  return {
    follow: (target) => { show(target || main()); return true },
    changed: async () => { // files may have changed outside this page
      await list()
      if (open && open.d.text === open.d.saved && view === mine) {
        const f = await get(filePath(id, open.path)).catch(() => null)
        if (f && f.version !== open.d.version && open.d.text === open.d.saved) { const at = open.code.node.scrollTop; await open.reload(); if (open) open.code.node.scrollTop = at }
      }
    },
  }
}

// ---------- runs ----------
function runsTab(mine, id, body, rest) {
  const rows = el('tbody'), bottom = el('section', { class: 'inspector', 'aria-label': 'Run', hidden: true })
  const table = el('table', {}, el('thead', {}, el('tr', {}, ['Time', 'Message', 'Result', 'Took', 'Tokens', 'Model'].map((h) => el('th', {}, h)))), rows)
  body.append(el('div', { class: 'scroll' }, table), bottom)
  let shown = '', chosen = rest
  const opened = new Set()
  const draw = async () => {
    const { runs: past } = await get(of(id, '/runs')), now = JSON.stringify([past, chosen])
    if (view !== mine || now === shown) return
    shown = now
    const focused = document.activeElement?.dataset?.run
    rows.replaceChildren(...past.map((r) => el('tr', { class: r.id === chosen ? 'picked' : '', onclick: () => go(link(id, 'runs', r.id)) },
      el('td', { class: 'num' }, clock(r.started)), el('td', { class: 'long' }, el('a', { href: link(id, 'runs', r.id), 'data-run': r.id, onclick: (e) => e.stopPropagation() }, r.message.trim() || '(empty)')), el('td', {}, mark(r.status)),
      el('td', { class: 'num' }, r.ended ? duration(r.ended - r.started) : '…'), el('td', { class: 'num' }, r.usage ? `${r.usage.input_tokens} / ${r.usage.output_tokens}` : '–'), el('td', { class: 'mono' }, r.model ?? '–'))),
    ...(past.length ? [] : [el('tr', {}, el('td', { colspan: 6, class: 'empty' }, 'No runs yet'))]))
    if (focused) rows.querySelector(`[data-run="${CSS.escape(focused)}"]`)?.focus()
  }
  let detail = ''
  const open = async (run) => {
    chosen = run
    if (!run) { bottom.hidden = true; return }
    const r = await get(of(id, `/runs/${encodeURIComponent(run)}`)), now = JSON.stringify(r)
    if (view !== mine || chosen !== run || now === detail) return
    detail = now
    const plain = !kindOf(agentOf(id)).picture, told = r.steps.filter((s) => s.work)
    const took = Math.max(0.001, (r.ended ?? Date.now() / 1000) - r.started), running = r.status === 'running'
    const steps = r.steps.map((s) => {
      const bar = el('span', { class: `bar-of ${s.state}` }), share = (n) => `${Math.min(100, Math.max(0, n * 100))}%`
      bar.style.marginLeft = share((s.started - r.started) / took); bar.style.width = share((s.seconds ?? 0) / took)
      const depth = s.path.split(':').length - 1, name = el('span', { class: 'who' }, s.name); name.style.paddingLeft = `${depth * 14}px`
      return el('li', {}, name, el('span', { class: 'track' }, bar), el('span', { class: 'num' }, s.seconds === undefined ? '…' : duration(s.seconds)), mark(s.state))
    })
    bottom.replaceChildren(el('div', { class: 'bar' }, el('h3', {}, clock(r.started)), mark(r.status), el('span', { class: 'grow' }), r.steps.length && !plain ? button('Show on graph', () => { mine.pinned = { steps: r.steps, state: r.status, started: r.started, seconds: took }; go(link(id)) }) : null, iconButton('Close run', 'x', () => go(link(id, 'runs')))),
      el('div', { class: 'body' }, prose('Message', r.message), steps.length ? [el('h4', {}, 'Steps'), el('ol', { class: 'timeline' }, steps)] : null,
        told.length ? el('div', { class: 'work' }, changedFiles(told, opened), el('h3', {}, 'What it did'), stepList(told, opened)) : null,
        running ? null : prose({ failed: 'Error', input_required: 'Question' }[r.status] ?? 'Reply', r.output)))
    bottom.hidden = false
  }
  const report = (e) => { if (view === mine) rows.replaceChildren(el('tr', {}, el('td', { colspan: 6, class: 'empty' }, e.message))) }
  draw().catch(report); open(rest).catch(report)
  return { refresh: () => { draw().catch(report) }, follow: (run) => { detail = ''; open(run).catch(report); shown = ''; draw().catch(report); return true } }
}

// ---------- settings ----------
function settingsTab(mine, id, body) {
  const sheet = el('div', { class: 'sheet' }); body.append(sheet)
  const load = async () => {
    const agent = agentOf(id), kind = kindOf(agent), [inside, file] = await Promise.all([look(id), get(filePath(id, 'agent.yaml'))])
    if (view !== mine) return
    const text = (value, props) => el('input', { value: value ?? '', disabled: !canEdit, ...props })
    const inputs = {
      name: text(agent.name === id ? '' : agent.name, { placeholder: id }), description: text(agent.description), model: text(agent.model, { class: 'mono' }), models: text(agent.models.join(', '), { class: 'mono' }),
      input: text(inside.input_setting, { class: 'mono', placeholder: inside.input ?? '' }), output: text(inside.output_setting, { class: 'mono', placeholder: inside.output ?? '', disabled: !canEdit || !kind.output }),
      ...Object.fromEntries(kind.settings.map(({ name, hint }) => [name, text(inside[name], { class: 'mono', placeholder: hint })])),
      env: text(inside.env.map((e) => e.name).join(', '), { class: 'mono' }),
    }
    // The program's own list, unless agent.yaml has one.
    const picker = inside.models?.length ? new ModelPicker({ empty: 'What the program chooses', disabled: !canEdit, changed: () => { inputs.model.value = picker.value; form.dispatchEvent(new Event('input')) } }) : null
    picker?.offer(inside.models, agent.model ?? '')
    const lists = ['models', 'env'], before = Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, i.value]))
    const problem = el('p', { class: 'note bad', role: 'alert', hidden: true }), save = el('button', { class: 'primary', disabled: true }, 'Save')
    const changed = () => Object.keys(inputs).filter((k) => inputs[k].value !== before[k])
    const form = el('form', { class: 'fields', autocomplete: 'off', oninput: () => { save.disabled = !changed().length }, onsubmit: async (e) => {
      e.preventDefault(); save.disabled = true
      const values = Object.fromEntries(changed().map((k) => [k, lists.includes(k) ? inputs[k].value.split(',').map((v) => v.trim()).filter(Boolean) : inputs[k].value]))
      try { await send('PUT', of(id, '/settings'), { version: file.version, values }); announce('Saved'); mine.form = null; await refresh(); mine.changed() } catch (error) { problem.textContent = error.message; problem.hidden = false; save.disabled = false }
    } }, el('div', { class: 'pair' }, field('Name', inputs.name), field('Description', inputs.description)), el('div', { class: 'pair' }, picker ? el('div', { class: 'field' }, el('span', {}, 'Default model'), picker.node) : field('Default model', inputs.model), field('Models to choose from', inputs.models, picker ? 'Empty: all that the program has' : null)),
    kind.input_label ? el('div', { class: 'pair' }, field(kind.input_label, inputs.input), field('Field the reply comes from', inputs.output)) : null, kind.settings.map(({ name, label }) => field(label, inputs[name])), field('Key variables', inputs.env), problem, canEdit ? el('div', { class: 'row' }, save) : null)
    mine.form = () => changed().length > 0
    sheet.replaceChildren(form,
      el('dl', { class: 'facts' }, el('dt', {}, 'Keys'), el('dd', {}, inside.env.length ? inside.env.map((e) => el('span', { class: `chip ${e.set ? 'set' : 'missing'}` }, el('span', { class: 'mono' }, e.name), e.set ? ' set' : ' not set')) : 'none'),
        el('dt', {}, 'Folder'), el('dd', { class: 'mono' }, `agents/${id}`), ...(kind.code ? [el('dt', {}, 'Entry'), el('dd', { class: 'mono' }, inside.entry || '–'), el('dt', {}, 'Packages'), el('dd', { class: 'mono' }, inside.packages ? inside.packages.map((p) => el('div', {}, p)) : 'those of agent-dock')] : [])),
      ...(canEdit ? [copying(agent), deleting(agent)] : []))
  }
  const copying = (agent) => {
    const name = naming(`${agent.name} copy`), problem = el('p', { class: 'note bad', role: 'alert', hidden: true })
    return el('form', { class: 'fields part', autocomplete: 'off', onsubmit: async (e) => {
      e.preventDefault()
      try { await send('POST', of(id, '/duplicate'), { id: name.id.value, name: name.title.value }); await refresh(); go(link(name.id.value)) } catch (error) { problem.textContent = error.message; problem.hidden = false }
    } }, el('h3', {}, 'Duplicate'), name.node, problem, el('div', { class: 'row' }, el('button', {}, 'Duplicate')))
  }
  const deleting = (agent) => {
    const typed = el('input', { 'aria-describedby': 'delete-note' }), problem = el('p', { class: 'note bad', role: 'alert', hidden: true }), remove = el('button', { class: 'danger', disabled: true }, 'Delete agent')
    return el('form', { class: 'fields part', autocomplete: 'off', oninput: () => { remove.disabled = typed.value !== agent.name }, onsubmit: async (e) => {
      e.preventDefault()
      try { await send('DELETE', of(id), { confirm: typed.value }); for (const k of [...drafts.keys()]) if (k.startsWith(`${id} `)) drafts.delete(k); chats.delete(id); looks.delete(id); announce(`${agent.name} deleted`); go('#/'); await refresh() } catch (error) { problem.textContent = error.message; problem.hidden = false }
    } }, el('h3', {}, 'Delete'), field(`Type ${agent.name}`, typed), el('small', { id: 'delete-note' }, 'The folder and its conversations move to the trash folder in the state folder.'), problem, el('div', { class: 'row' }, remove))
  }
  const report = (e) => { if (view === mine) sheet.replaceChildren(el('p', { class: 'empty' }, e.message)) }
  sheet.append(el('p', { class: 'empty' }, 'Loading…')); load().catch(report)
  return { changed: () => { if (!mine.form?.()) load().catch(report) } }
}

// ---------- everything that runs, and what went wrong ----------
function openActivity() {
  const working = el('tbody'), wrong = el('tbody'), seen = {}
  const table = (heads, rows) => el('table', {}, el('thead', {}, el('tr', {}, heads.map((h) => el('th', { class: h === 'Message' || h === 'Error' ? 'long' : '' }, h)))), rows)
  $('view').replaceChildren(el('header', {}, el('div', { class: 'bar' }, el('h2', {}, 'Activity'))), el('div', { class: 'tab activity' }, el('div', { class: 'scroll' }, el('h3', {}, 'Running'), table(['Agent', 'Message', 'State', 'Step', 'Time', ''], working), el('h3', {}, 'Errors'), table(['Time', 'Agent', 'Error'], wrong))))
  const fill = (body, data, row, width, empty) => {
    const now = JSON.stringify(data); if (seen[empty] === now) return
    seen[empty] = now; body.replaceChildren(...(data.length ? data.map(row) : [el('tr', {}, el('td', { colspan: width, class: 'empty' }, empty))]))
  }
  const who = (id) => (agentOf(id) ? el('a', { href: link(id) }, agentOf(id).name) : id)
  const mine = view = { refresh: async () => {
    fill(working, runs.map(({ steps, ...r }) => r), (r) => el('tr', {}, el('td', {}, who(r.agent)), el('td', { class: 'long' }, r.message), el('td', {}, mark(r.state === 'waiting' ? 'queued' : r.state)), el('td', {}, r.step ?? '–'), el('td', { class: 'num', 'data-since': r.started }),
      el('td', {}, r.state === 'stopping' ? null : button('Stop', async (e) => { e.target.disabled = true; try { await cancel(r.agent, r.task) } catch (error) { announce(error.message) } refresh() }, { class: 'danger', 'aria-label': `Stop ${agentOf(r.agent)?.name ?? r.agent}` }))), 6, 'Nothing is running')
    for (const n of working.querySelectorAll('[data-since]')) n.textContent = duration(Math.max(0, Date.now() / 1000 - n.dataset.since))
    const { errors } = await get('/errors').catch(() => ({ errors: [] }))
    if (view === mine) fill(wrong, errors, (e) => el('tr', {}, el('td', { class: 'num' }, clock(e.time)), el('td', {}, who(e.agent)), el('td', { class: 'long' }, e.message)), 3, 'No errors')
  } }
  view.refresh()
}

// ---------- shell ----------
function pane(name) {
  $('frame').dataset.pane = name
  for (const b of $('panes').children) b.setAttribute('aria-pressed', String(b.dataset.pane === name))
}
function collapse(shut) {
  $('frame').classList.toggle('no-chat', shut); kept.set('chat', shut ? 'shut' : 'open')
  $('show-chat')?.remove()
  if (shut && view?.id) showChatButton(true)
}
function showChatButton(focus) {
  $('show-chat')?.remove()
  const b = button('Chat', () => { collapse(false); chatOf(view.id).message.focus() }, { id: 'show-chat', icon: 'chat' })
  $('view').querySelector('header .bar').append(b); if (focus) b.focus()
}
function width(px) {
  const w = Math.round(Math.min(720, Math.max(280, px)))
  $('frame').style.setProperty('--chat', `${w}px`); $('divider').setAttribute('aria-valuenow', w); kept.set('width', w)
  return w
}

function route() {
  const [, kind, name, tab = 'graph', rest = ''] = location.hash.split('/').map((p) => { try { return decodeURIComponent(p) } catch { return p } })
  const agent = kind === 'a' ? agentOf(name) : null, id = agent ? name : kind, frame = $('frame')
  if (agent) openAgent(id, tabsOf(agent).some(([t]) => t === tab) ? tab : firstTab(agent), rest)
  else {
    view?.leave?.(); view = null
    if (id === 'new' && canEdit) $('view').replaceChildren(el('div', { class: 'tab settings' }, newAgent(starters, async (made, blank) => { await refresh(); go(link(made, blank ? 'code' : 'graph')) })))
    else if (id === 'activity') openActivity()
    else if (agents.length && !id) { location.replace(link(agents[0].id)); return }
    else if (id) { location.replace('#/'); return }
    else $('view').replaceChildren(el('p', { class: 'empty' }, 'No agents'))
  }
  frame.classList.toggle('alone', !agent)
  $('new').toggleAttribute('aria-current', id === 'new'); $('activity').toggleAttribute('aria-current', id === 'activity')
  if (agent && frame.classList.contains('no-chat')) showChatButton()
  document.title = `${agent?.name ?? { new: 'New agent', activity: 'Activity' }[id] ?? 'Agents'} · Agent dock`
  $('panes').children[2].disabled = !agent
  drawAgents()
}

async function start() {
  if (!await refresh() && !token.get()) return
  $('signin').hidden = true; $('frame').hidden = false
  route()
  clearInterval(timer)
  timer = setInterval(() => { if (!document.hidden) refresh() }, 2000)
}
function signOut(message = '') {
  session.epoch += 1; token.set(null); clearInterval(timer)
  view?.leave?.(); view = null; agents = []; runs = []
  chats.clear(); looks.clear(); drafts.clear(); forget()
  for (const id of ['view', 'chat-pane', 'agents']) $(id).replaceChildren()
  delete $('agents').dataset.now
  $('frame').hidden = true; $('signin').hidden = false
  $('signin-error').textContent = message; $('signin-error').hidden = !message
  $('key').value = ''; $('key').focus()
}
session.ended = signOut

$('new').append(icon('plus'), 'New')
$('panes').append(...[['agents', 'Agents', 'list'], ['main', 'Agent', 'graph'], ['chat', 'Chat', 'chat']].map(([p, label, i]) => button(label, () => { pane(p); $('chat-pane').hidden = false }, { 'data-pane': p, icon: i })))
pane('agents')
$('agents').addEventListener('click', (e) => { if (e.target.closest('a')) pane('main') })
for (const id of ['new', 'activity']) $(id).addEventListener('click', () => pane('main'))
$('filter').addEventListener('input', drawAgents)
$('signin-form').addEventListener('submit', (e) => { e.preventDefault(); token.set($('key').value.trim()); start() })
$('signout').addEventListener('click', () => signOut())
$('divider').addEventListener('pointerdown', (e) => {
  e.preventDefault(); $('divider').setPointerCapture(e.pointerId)
  const from = e.clientX, was = $('chat-pane').offsetWidth, move = (m) => width(was + from - m.clientX)
  $('divider').addEventListener('pointermove', move)
  $('divider').addEventListener('lostpointercapture', () => $('divider').removeEventListener('pointermove', move), { once: true })
})
$('divider').addEventListener('keydown', (e) => { const by = { ArrowLeft: 24, ArrowRight: -24 }[e.key]; if (by) { e.preventDefault(); width($('chat-pane').offsetWidth + by) } })
addEventListener('hashchange', route)
addEventListener('beforeunload', (e) => { if ([...drafts.values()].some((d) => d.text !== d.saved)) e.preventDefault() })
width(Number(kept.get('width')) || 380); $('frame').classList.toggle('no-chat', kept.get('chat') === 'shut')
token.get() ? start() : signOut()
