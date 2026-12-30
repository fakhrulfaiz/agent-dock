// Starts agent-dock's service with the Python, uv and git that the app brings. The service ends by itself when its input closes, however the app ends.
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { cpSync, createWriteStream, existsSync, mkdirSync, readFileSync, renameSync, statSync, writeFileSync } from 'node:fs'
import { createServer, connect } from 'node:net'
import { homedir } from 'node:os'
import { delimiter, join } from 'node:path'

export const AGENTS = join(homedir(), 'agent-dock', 'agents')

/** The same place as `uv run start.py`, so `dock` in a terminal finds it too. */
export function token() {
  const folder = join(process.env.APPDATA ?? join(homedir(), 'AppData', 'Roaming'), 'agent-dock')
  const file = join(folder, 'token')
  if (existsSync(file)) return readFileSync(file, 'utf8').trim()
  mkdirSync(folder, { recursive: true })
  const made = randomBytes(32).toString('hex')
  writeFileSync(file, `${made}\n`, { mode: 0o600, flag: 'wx' })
  return made
}

/** Somebody may answer there without a program on Windows holding the port, such as one inside WSL. So it asks before it tries. */
async function free(port) {
  const answered = await new Promise((resolve) => {
    const one = connect({ port, host: '127.0.0.1' })
    one.setTimeout(700)
    one.once('connect', () => { one.destroy(); resolve(true) })
    for (const none of ['error', 'timeout']) one.once(none, () => { one.destroy(); resolve(false) })
  })
  return !answered && new Promise((resolve) => {
    const server = createServer().once('error', () => resolve(false))
    server.listen(port, '127.0.0.1', () => server.close(() => resolve(true)))
  })
}

/** Two ports beside each other: the page, and the web apps of agents. The one of last time first, so that addresses stay. */
async function ports(settings) {
  let kept
  try { kept = JSON.parse(readFileSync(settings, 'utf8')).port } catch { /* the first start */ }
  for (const port of [...(Number.isInteger(kept) ? [kept] : []), ...Array.from({ length: 50 }, (_, n) => 8790 + 10 * n)]) {
    if (await free(port) && await free(port + 1)) {
      writeFileSync(settings, JSON.stringify({ port }))
      return port
    }
  }
  throw new Error('No free port was found')
}

/** Resolves when it answers. `ended` is called when it stops without being asked. */
export async function start({ resources, data, ended }) {
  mkdirSync(data, { recursive: true })
  if (!existsSync(AGENTS)) {
    mkdirSync(join(AGENTS, '..'), { recursive: true })
    cpSync(join(resources, 'examples'), AGENTS, { recursive: true })
  }
  const port = await ports(join(data, 'settings.json')), key = token()
  const python = join(resources, 'python', 'python.exe')
  const env = Object.fromEntries(Object.entries(process.env).filter(([name]) => !/^(PYTHON|VIRTUAL_ENV|ELECTRON_|UV_|PATH$)/i.test(name)))
  const path = Object.entries(process.env).find(([name]) => name.toUpperCase() === 'PATH')?.[1] ?? ''
  // Their own git first: it has their sign-ins.
  Object.assign(env, {
    PATH: [join(resources, 'uv'), path, join(resources, 'git', 'cmd')].join(delimiter),
    UV_PYTHON: python, PYTHONUTF8: '1',
    DOCK_TOKEN: key, DOCK_EDIT: '1', DOCK_HOST: '127.0.0.1', DOCK_PORT: String(port), DOCK_WEB_PORT: String(port + 1),
    DOCK_AGENTS_DIR: AGENTS, DOCK_STATE_DIR: join(data, 'state'),
  })
  const file = join(data, 'service.log')
  if (existsSync(file) && statSync(file).size > 5_000_000) renameSync(file, `${file}.old`)
  const log = createWriteStream(file, { flags: 'a' })
  const child = spawn(python, ['-m', 'dock', 'serve', '--until-input-ends'], { cwd: data, env, stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true })
  child.stdout.pipe(log, { end: false })
  child.stderr.pipe(log, { end: false })
  child.stdin.on('error', () => {})
  let over = null, asked = false
  const gone = new Promise((resolve) => {
    child.once('error', (error) => { over = error.message; resolve() })
    child.once('exit', (code) => { over ??= `It ended with code ${code}`; resolve() })
  })
  const address = `http://127.0.0.1:${port}`
  for (const until = Date.now() + 120_000; ;) {
    if (over) throw new Error(over)
    if (await fetch(`${address}/healthz`, { signal: AbortSignal.timeout(2000) }).then((r) => r.ok, () => false)) break
    if (Date.now() > until) { child.kill(); throw new Error('It did not answer within two minutes') }
    await new Promise((resolve) => setTimeout(resolve, 250))
  }
  void gone.then(() => asked || ended(over))
  return {
    address, key,
    async stop() {
      asked = true
      child.stdin.end()
      await Promise.race([gone, new Promise((resolve) => setTimeout(resolve, 15_000))])
      if (!over) child.kill()
    },
  }
}
