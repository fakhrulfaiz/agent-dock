// Small helpers. Text from agents only ever goes in as text nodes.
const KEY = 'agent-dock-token'
const SVG = 'http://www.w3.org/2000/svg'

export const $ = (id) => document.getElementById(id)
export const token = {
  get() { try { return sessionStorage.getItem(KEY) } catch { return null } },
  set(v) { try { v ? sessionStorage.setItem(KEY, v) : sessionStorage.removeItem(KEY) } catch {} },
}
export const kept = { // small preferences of this browser
  get(name) { try { return localStorage.getItem(`agent-dock-${name}`) } catch { return null } },
  set(name, v) { try { localStorage.setItem(`agent-dock-${name}`, v) } catch {} },
}

function fill(node, props, children) {
  for (const [k, v] of Object.entries(props ?? {})) {
    if (v === undefined || v === null || v === false) continue
    if (k === 'class') node.setAttribute('class', v)
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v)
    else if (k === 'value' || k === 'checked' || k === 'disabled') node[k] = v
    else node.setAttribute(k, v === true ? '' : v)
  }
  for (const c of children.flat(Infinity)) if (c !== null && c !== undefined && c !== false) node.append(c instanceof Node ? c : document.createTextNode(String(c)))
  return node
}
export const el = (tag, props, ...children) => fill(document.createElement(tag), props, children)
export const svg = (tag, props, ...children) => fill(document.createElementNS(SVG, tag), props, children)

const ICONS = {
  plus: 'M8 3v10M3 8h10', x: 'M4 4l8 8M12 4l-8 8', check: 'M3.5 8.5l3 3 6-7', up: 'M8 13V3M4 7l4-4 4 4', down: 'M8 3v10M4 9l4 4 4-4',
  question: 'M5.8 6a2.2 2.2 0 1 1 3.3 1.9c-.8.5-1.1.9-1.1 1.8M8 12.2v.1', stop: 'M5 5h6v6H5z', play: 'M5 3.5l7 4.5-7 4.5z',
  function: 'M6 3C4.5 3 5 7.8 3 8c2 .2 1.5 5 3 5M10 3c1.5 0 1 4.8 3 5-2 .2-1.5 5-3 5', tools: 'M10 2.8a3 3 0 0 0-3.3 4L2.8 10.7a1.7 1.7 0 1 0 2.5 2.5L9.2 9.3a3 3 0 0 0 4-3.3l-1.9 1.5-1.7-.6-.6-1.7z',
  graph: 'M8 5v2.5M8 7.5H4.5V10M8 7.5h3.5V10M6.5 2h3v3h-3zM3 10h3v3H3zM10 10h3v3h-3z', chain: 'M3 8h3M10 8h3M6 5.5h4v5H6z', step: 'M4 4h8v8H4z',
  person: 'M8 8a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM3 13.5c.4-2.3 2.5-3.5 5-3.5s4.6 1.2 5 3.5', task: 'M4 2.5h8v11H4zM6 6h4M6 8.5h4', chat: 'M3 3.5h10v7H7L4.5 13v-2.5H3z',
  list: 'M3 4h10M3 8h10M3 12h10', file: 'M4 2h5l3 3v9H4zM9 2v3h3', pulse: 'M2 8h3l2-4 2.5 8 1.5-4H14', trash: 'M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.5 9h6l.5-9',
}
export const icon = (name) => svg('svg', { class: 'icon', viewBox: '0 0 16 16', 'aria-hidden': 'true' }, svg('path', { d: ICONS[name] }))
export const iconPath = (name) => ICONS[name]
export const button = (label, onclick, props = {}) => el('button', { type: 'button', onclick, ...props }, props.icon ? icon(props.icon) : null, props.bare ? null : label)
export const iconButton = (label, name, onclick, props = {}) => el('button', { type: 'button', class: 'quiet square', 'aria-label': label, title: label, onclick, ...props }, icon(name))

export const STATES = {
  ready: 'Ready', needs_key: 'Needs a key', failed: 'Failed', running: 'Running', waiting: 'Waiting for an answer', queued: 'Queued', stopping: 'Stopping',
  done: 'Done', stopped: 'Stopped', refused: 'Refused', completed: 'Done', input_required: 'Asked', cancelled: 'Stopped',
}
export const mark = (state) => el('span', { class: `state ${state}` }, STATES[state] ?? state)

export function duration(seconds) {
  if (seconds < 0.1) return `${Math.max(1, Math.round(seconds * 1000))} ms`
  if (seconds < 60) return `${seconds.toFixed(1)} s`
  return `${Math.floor(seconds / 60)} min ${Math.floor(seconds % 60)} s`
}
export function clock(seconds) {
  const at = new Date(seconds * 1000)
  const today = at.toDateString() === new Date().toDateString()
  return at.toLocaleString(undefined, { ...(today ? {} : { month: 'short', day: 'numeric' }), hour: '2-digit', minute: '2-digit', second: '2-digit' })
}
export const newId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('')
export function announce(text) { $('said').textContent = text }

// ---------- requests ----------
export class ApiError extends Error { constructor(message, status, data = {}) { super(message); this.status = status; this.data = data } }
export const session = { epoch: 0, ended: () => {} } // epoch grows at sign-out: answers to earlier requests are then dropped

export async function request(path, { method = 'GET', body } = {}) {
  const at = session.epoch
  let response
  try {
    response = await fetch(path, {
      method, body: body && JSON.stringify(body),
      headers: { authorization: `Bearer ${token.get()}`, 'a2a-version': '1.0', ...(body ? { 'content-type': 'application/json' } : {}) },
    })
  } catch { throw new ApiError('The service does not answer', 0) }
  if (at !== session.epoch) throw new ApiError('Signed out', 401)
  if (response.status === 401) { session.ended('That token was not accepted'); throw new ApiError('Signed out', 401) }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    throw new ApiError(data.error || `The service answered ${response.status}`, response.status, data)
  }
  return response
}
export const get = async (path) => (await request(path)).json()
export const send = async (method, path, body) => (await request(path, { method, body })).json()
export const of = (id, rest = '') => `/agents/${encodeURIComponent(id)}${rest}`
export const filePath = (id, path) => of(id, `/files/${path.split('/').map(encodeURIComponent).join('/')}`)
export const rpc = (id, method, params) => request(of(id, '/a2a'), { method: 'POST', body: { jsonrpc: '2.0', id: 1, method, params } })
export async function cancel(id, task) {
  const { error } = await (await rpc(id, 'CancelTask', { id: task })).json()
  if (error) throw new ApiError(error.message, 200)
}
