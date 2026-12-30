// The folder with a person's agents. Each one has conversations, runs and keys of its own, which stay in the app's data and not in the folder.
import { createHash, randomBytes } from 'node:crypto'
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, realpathSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, isAbsolute, join, relative, resolve, sep } from 'node:path'

export const USUAL = join(homedir(), 'agent-dock', 'agents')
const same = (path) => (process.platform === 'win32' ? path.toLowerCase() : path)
const inside = (path, folder) => { const way = relative(same(folder), same(path)); return way === '' || (way !== '..' && !way.startsWith(`..${sep}`) && !isAbsolute(way)) }
const real = (path) => { try { return realpathSync(path) } catch { return resolve(path) } }
const names = (folder) => { try { return readdirSync(folder) } catch { return [] } }

export function readSettings(data) {
  try {
    const found = JSON.parse(readFileSync(join(data, 'settings.json'), 'utf8'))
    return found && typeof found === 'object' ? found : {}
  } catch { return {} }
}

export function keep(data, change) {
  mkdirSync(data, { recursive: true })
  const partial = join(data, 'settings.json.new')
  writeFileSync(partial, JSON.stringify({ ...readSettings(data), ...change }, null, 2))
  renameSync(partial, join(data, 'settings.json'))
}

export const hasAgents = (folder) => names(folder).some((name) => existsSync(join(folder, name, 'agent.yaml')))

/** Where agents would be when a person chooses `folder`: in it, or in a folder of ours when it has other things. */
export function placeIn(folder) {
  const at = resolve(folder)
  return names(at).length === 0 || hasAgents(at) ? at : join(at, 'agent-dock')
}

/** Why it cannot be used, or null. */
export function hindrance(folder, { data, program }) {
  if (typeof folder !== 'string' || !isAbsolute(folder)) return 'Choose a folder'
  if (/^[\\/]{2}/.test(folder)) return 'Choose a folder on a drive of this computer, not one on the network or in WSL'
  const at = real(folder)
  if (inside(at, real(data)) || inside(at, real(program))) return 'This folder belongs to Agent dock itself'
  try {
    if (existsSync(at) && !statSync(at).isDirectory()) return 'This is not a folder'
    let there = at // the nearest folder that exists; nothing is made, as this is only a look
    while (!existsSync(there)) {
      if (dirname(there) === there) return 'There is no such drive'
      there = dirname(there)
    }
    const probe = join(there, `.agent-dock-${randomBytes(4).toString('hex')}`)
    writeFileSync(probe, '', { flag: 'wx' })
    rmSync(probe)
  } catch { return 'Agent dock may not write there' }
  return null
}

/** The one in use: { folder, state }, `missing` when it is not there now, or null when nobody has chosen yet. */
export function current(data) {
  const { workspace, states = {} } = readSettings(data)
  if (typeof workspace === 'string') return { folder: workspace, state: stateOf(data, workspace, states), missing: !existsSync(workspace) }
  // The first version had one folder and did not ask.
  if (existsSync(join(data, 'state')) && existsSync(USUAL)) {
    use(data, USUAL, join(data, 'state'))
    return current(data)
  }
  return null
}

function stateOf(data, folder, states) {
  return states[same(folder)] ?? join(data, 'workspaces', createHash('sha256').update(same(folder)).digest('hex').slice(0, 12))
}

/** `state`: where its conversations are already. */
export function use(data, folder, state) {
  const { states = {} } = readSettings(data)
  keep(data, { workspace: folder, states: { ...states, [same(folder)]: state ?? stateOf(data, folder, states) } })
}

/** Fills an empty one with the examples. */
export function begin(folder, examples) {
  mkdirSync(folder, { recursive: true })
  if (names(folder).length === 0) cpSync(examples, folder, { recursive: true })
}

const heavy = (path) => /[\\/]\.venv$/.test(path)

/** Moves everything into an empty folder, with its conversations. Nothing is removed before all of it is there. The service must have stopped. */
export function move(data, from, to) {
  const { states = {} } = readSettings(data), state = stateOf(data, from, states)
  if (inside(real(to), real(from)) || inside(real(from), real(to))) throw new Error('Choose a folder that is not inside the one you have now')
  if (names(to).length) throw new Error('This folder is not empty')
  mkdirSync(to, { recursive: true })
  const all = names(from)
  try {
    // Packages are installed again: their programs know the folder they were made in.
    for (const name of all) cpSync(join(from, name), join(to, name), { recursive: true, preserveTimestamps: true, verbatimSymlinks: true, filter: (path) => !heavy(path) })
  } catch (error) {
    for (const name of all) rmSync(join(to, name), { recursive: true, force: true })
    throw error
  }
  const { [same(from)]: _, ...others } = states
  keep(data, { workspace: to, states: { ...others, [same(to)]: state } })
  const left = []
  for (const name of all) {
    try { rmSync(join(from, name), { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }) } catch { left.push(name) }
  }
  return left // what another program holds
}
