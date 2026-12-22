// The form for a new agent. The service writes the files.
import { announce, el, iconButton, button, send } from './lib.js'

const TOOLS = [['current_time', 'Current time'], ['calculator', 'Calculator'], ['fetch_page', 'Fetch a web page']]
const PROVIDERS = { deepseek: ['DeepSeek', 'deepseek-chat', 'DEEPSEEK_API_KEY'], openai: ['OpenAI', 'gpt-4o-mini', 'OPENAI_API_KEY'], compatible: ['OpenAI-compatible', '', ''] }
export const idFrom = (name) => name.normalize('NFKD').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 63).replace(/-+$/, '')
export function field(label, input, note) { input.setAttribute('aria-label', label); return el('label', { class: 'field' }, el('span', {}, label), input, note ? el('small', {}, note) : null) }

// Name and id side by side; the id follows the name until it is typed.
export function naming(name = '') {
  const title = el('input', { value: name, required: true, maxlength: 200 }), id = el('input', { value: idFrom(name), required: true, class: 'mono', pattern: '[a-z0-9][a-z0-9\\-]{0,62}', maxlength: 63, title: 'Lower case letters, digits and -' })
  let typed = false
  title.addEventListener('input', () => { if (!typed) id.value = idFrom(title.value) })
  id.addEventListener('input', () => { typed = id.value !== '' })
  return { title, id, node: el('div', { class: 'pair' }, field('Name', title), field('Folder', id)) }
}

const draft = { kind: 'chat', forms: {} } // survives a look at another page
export function forget() { draft.kind = 'chat'; draft.forms = {} }

export function newAgent(starters, done) {
  const show = (kind) => {
    draft.kind = kind
    draft.forms[kind] ??= form(kind, (id) => { delete draft.forms[kind]; done(id, starters.find((s) => s.id === kind).blank) }, starters.find((s) => s.id === kind).choices)
    body.replaceChildren(draft.forms[kind])
    for (const b of kinds.children) b.setAttribute('aria-pressed', String(b.dataset.kind === kind))
  }
  const kinds = el('div', { class: 'segments', role: 'group', 'aria-label': 'Kind' }, starters.map(({ id, name }) => button(name, () => show(id), { 'data-kind': id })))
  const body = el('div')
  const node = el('div', { class: 'sheet new' }, el('h2', {}, 'New agent'), kinds, body)
  show(draft.kind)
  return node
}

function form(kind, done, choices) {
  const name = naming(), about = el('input', { maxlength: 500 })
  const parts = { chat, crew, coding }[kind]?.(choices) ?? { nodes: [], data: () => ({}) }
  const problem = el('p', { class: 'note bad', role: 'alert', hidden: true }), submit = el('button', { class: 'primary', type: 'submit' }, 'Create')
  const node = el('form', { class: 'fields', autocomplete: 'off' }, name.node, field('Description', about), parts.nodes, problem, el('div', { class: 'row' }, submit))
  node.addEventListener('submit', async (e) => {
    e.preventDefault()
    submit.disabled = true; problem.hidden = true
    try {
      const { id } = await send('POST', '/agents', { kind, id: name.id.value, name: name.title.value, description: about.value, ...parts.data() })
      announce(`${name.title.value} created`)
      done(id)
    } catch (error) { problem.textContent = error.message; problem.hidden = false; problem.scrollIntoView({ block: 'nearest' }) }
    submit.disabled = false
  })
  return node
}

function model() {
  const provider = el('select', {}, Object.entries(PROVIDERS).map(([id, [label]]) => el('option', { value: id }, label)))
  const name = el('input', { class: 'mono', required: true, value: 'deepseek-chat' }), key = el('input', { class: 'mono', required: true, value: 'DEEPSEEK_API_KEY', pattern: '[A-Za-z_][A-Za-z0-9_]*', title: 'The name of an environment variable, not the key itself' })
  const address = el('input', { class: 'mono', type: 'url', placeholder: 'http://127.0.0.1:11434/v1' }), where = field('Address', address)
  const change = () => {
    const [, m, k] = PROVIDERS[provider.value], other = provider.value === 'compatible'
    name.value = m; key.value = k; key.required = !other; address.required = other; where.hidden = !other
  }
  provider.addEventListener('change', change); where.hidden = true
  return {
    nodes: [el('div', { class: 'triple' }, field('Provider', provider), field('Model', name), field('Key variable', key)), where],
    data: () => ({ provider: provider.value, model: name.value, key: key.value, address: address.value }),
  }
}
function tools() {
  const boxes = TOOLS.map(([id, label]) => [id, el('input', { type: 'checkbox' }), label])
  return {
    node: el('fieldset', { class: 'checks' }, el('legend', {}, 'Tools'), boxes.map(([, box, label]) => el('label', {}, box, label))),
    data: () => boxes.filter(([, box]) => box.checked).map(([id]) => id),
  }
}

function chat() {
  const prompt = el('textarea', { rows: 9, required: true }), engine = model(), kit = tools()
  return { nodes: [field('Prompt', prompt), engine.nodes, kit.node], data: () => ({ prompt: prompt.value, tools: kit.data(), ...engine.data() }) }
}

function coding(programs) {
  const program = el('select', {}, programs.map(({ id, name }) => el('option', { value: id }, name))), folder = el('input', { class: 'mono', maxlength: 1000 })
  const accept = el('input', { type: 'checkbox' }), asked = el('span'), risk = el('fieldset', { class: 'checks' }, el('label', {}, accept, asked))
  const change = () => {
    const { name, asks } = programs[program.selectedIndex]
    asked.textContent = `${name} changes files and runs commands without asking. I accept that`
    risk.hidden = asks; accept.required = !asks; accept.checked = false
  }
  program.addEventListener('change', change); change()
  return {
    nodes: [el('div', { class: 'pair' }, field('Program', program), field('Folder it works in', folder, 'Empty: a new folder of its own')), risk],
    data: () => ({ program: program.value, folder: folder.value, accept: accept.checked }),
  }
}

// Rows that can be added, removed and moved. make(changed) gives { nodes, data, first }.
function rows(label, make, changed) {
  const items = [], list = el('ol', { class: 'rows' })
  const redraw = (focus) => {
    list.replaceChildren(...items.map((it) => it.node))
    items.forEach((it, i) => {
      it.title.textContent = `${label} ${i + 1}`
      it.up.disabled = i === 0; it.down.disabled = i === items.length - 1; it.remove.disabled = items.length === 1
    })
    changed(); focus?.focus()
  }
  const move = (it, by) => { const i = items.indexOf(it); items.splice(i, 1); items.splice(i + by, 0, it); redraw(by < 0 ? (it.up.disabled || items.indexOf(it) === 0 ? it.down : it.up) : items.indexOf(it) === items.length - 1 ? it.up : it.down) }
  const add = (focus) => {
    const it = make(changed)
    it.title = el('h4')
    it.up = iconButton(`Move ${label.toLowerCase()} up`, 'up', () => move(it, -1)); it.down = iconButton(`Move ${label.toLowerCase()} down`, 'down', () => move(it, 1))
    it.remove = iconButton(`Remove ${label.toLowerCase()}`, 'x', () => { const i = items.indexOf(it); items.splice(i, 1); redraw(items[Math.min(i, items.length - 1)].first) })
    it.node = el('li', {}, el('div', { class: 'row' }, it.title, el('span', { class: 'grow' }), it.up, it.down, it.remove), it.nodes)
    items.push(it); redraw(focus ? it.first : null)
  }
  add()
  return { items, node: el('section', {}, el('h3', {}, `${label}s`), list, button(`Add ${label.toLowerCase()}`, () => add(true), { icon: 'plus' })) }
}

function crew() {
  const engine = model()
  let jobs
  const members = rows('Member', (changed) => {
    const role = el('input', { required: true, oninput: () => changed() }), goal = el('input', { required: true }), backstory = el('textarea', { rows: 2, required: true }), kit = tools()
    return { first: role, role, nodes: [el('div', { class: 'pair' }, field('Role', role), field('Goal', goal)), field('Backstory', backstory), kit.node], data: () => ({ role: role.value, goal: goal.value, backstory: backstory.value, tools: kit.data() }) }
  }, () => jobs?.names())
  jobs = rows('Task', () => {
    const description = el('textarea', { rows: 3, required: true, value: jobs ? '' : '{message}' }), expected = el('textarea', { rows: 1, required: true })
    const job = { first: description, member: members.items[0], who: el('select', {}), nodes: null }
    job.who.addEventListener('change', () => { job.member = members.items[job.who.selectedIndex] })
    job.nodes = [field('Description', description, jobs ? null : '{message} is what the person writes'), el('div', { class: 'pair' }, field('Expected output', expected), field('Done by', job.who))]
    job.data = () => ({ description: description.value, expected_output: expected.value, member: members.items.indexOf(job.member) })
    return job
  }, () => jobs?.names())
  // The choice follows the member, also when members are renamed or moved.
  jobs.names = () => {
    for (const job of jobs.items) {
      if (!members.items.includes(job.member)) [job.member] = members.items
      job.who.replaceChildren(...members.items.map((m, i) => el('option', {}, m.role.value.trim() || `Member ${i + 1}`)))
      job.who.selectedIndex = members.items.indexOf(job.member)
    }
  }
  jobs.names()
  return { nodes: [engine.nodes, members.node, jobs.node], data: () => ({ ...engine.data(), members: members.items.map((m) => m.data()), tasks: jobs.items.map((t) => t.data()) }) }
}
