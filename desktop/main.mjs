import { app, BrowserWindow, dialog, ipcMain, Menu, nativeImage, shell, Tray } from 'electron'
import { existsSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { start } from './service.mjs'
import * as workspaces from './workspace.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const data = join(process.env.LOCALAPPDATA ?? app.getPath('appData'), 'agent-dock')
const icon = join(here, 'assets', 'icon.png')
const background = process.argv.includes('--background')
const program = app.isPackaged ? dirname(process.execPath) : here
const examples = join(process.resourcesPath, 'examples')
let service = null, window = null, tray = null, leaving = false, choosing = null, changing = false

app.setPath('userData', join(data, 'window'))
app.setAppUserModelId('dev.agentdock.desktop')
if (!app.requestSingleInstanceLock()) app.exit(0)
else {
  app.on('second-instance', show)
  app.on('window-all-closed', () => {}) // it goes on in the tray
  app.on('before-quit', (event) => {
    if (leaving) return
    event.preventDefault()
    leaving = true
    void Promise.resolve(service?.stop()).finally(() => app.quit())
  })
  ipcMain.on('agent-dock-token', (event) => {
    const from = event.senderFrame
    event.returnValue = service && from && from === event.sender.mainFrame && URL.canParse(from.url) && new URL(from.url).origin === service.address ? service.key : null
  })
  // The page that asks where the agents are. Only that page may.
  const setup = (event) => choosing && event.senderFrame === window?.webContents.mainFrame && event.senderFrame.url.startsWith('file:') && event.senderFrame.url.endsWith('/setup.html')
  ipcMain.handle('setup-about', (event) => setup(event) ? { folder: choosing.folder, problem: choosing.problem } : null)
  ipcMain.handle('setup-choose', async (event) => {
    if (!setup(event)) return null
    const folder = await pick()
    return folder && { folder, problem: workspaces.hindrance(folder, { data, program }) }
  })
  ipcMain.handle('setup-use', (event, folder) => {
    if (!setup(event)) return null
    const problem = workspaces.hindrance(folder, { data, program })
    if (problem) return { problem }
    try {
      workspaces.begin(folder, examples)
      workspaces.use(data, folder)
    } catch (error) { return { problem: `The folder could not be made: ${error.code ?? error.message}` } }
    choosing.done()
    return { problem: null }
  })
  app.whenReady().then(run)
}

async function run() {
  Menu.setApplicationMenu(null)
  tray = new Tray(nativeImage.createFromPath(icon).resize({ width: 16, height: 16 }))
  tray.setToolTip('Agent dock')
  tray.on('click', show)
  menu()
  const found = workspaces.current(data)
  if (!background && found && !found.missing) show()
  await begin()
}

async function pick() {
  const { canceled, filePaths: [folder] } = await dialog.showOpenDialog(window ?? undefined, { title: 'Where to keep your agents', defaultPath: choosing?.folder ?? workspaces.current(data)?.folder, properties: ['openDirectory', 'createDirectory'] })
  return canceled || !folder ? null : workspaces.placeIn(folder)
}

/** The folder with the agents. Asks for it at the first start, and when it is gone, such as on a drive that is not connected. */
async function chosen() {
  for (;;) {
    const found = workspaces.current(data)
    if (found && !found.missing) return found
    await new Promise((done) => {
      choosing = { folder: found?.folder ?? workspaces.USUAL, problem: found ? `${found.folder} is not there` : null, done }
      if (window) load()
      show()
    })
    choosing = null
    load()
  }
}

function load() {
  if (!window) return
  if (service && !choosing) void window.loadURL(`${service.address}/`)
  else void window.loadFile(join(here, choosing ? 'setup.html' : 'starting.html'))
}

async function change() {
  if (changing || choosing || leaving) return
  changing = true
  try {
    const now = workspaces.current(data), folder = await pick()
    if (!folder || !now || folder.toLowerCase() === now.folder.toLowerCase()) return
    const say = (message, detail) => dialog.showMessageBox({ type: 'warning', title: 'Agent dock', message, detail })
    const problem = workspaces.hindrance(folder, { data, program })
    if (problem) return void await say('This folder cannot be used', problem)
    const full = workspaces.hasAgents(folder)
    const buttons = full ? ['Open', 'Cancel'] : ['Move my agents', 'Start with examples', 'Cancel']
    const { response } = await dialog.showMessageBox({ type: 'question', title: 'Agent dock', message: full ? 'Open the agents in this folder?' : 'Move your agents to this folder?', detail: `${folder}\n\nAnything that is running stops.`, buttons, defaultId: 0, cancelId: buttons.length - 1 })
    if (response === buttons.length - 1) return
    const old = service
    service = null
    load()
    await old?.stop()
    try {
      if (!full && response === 0) {
        const left = workspaces.move(data, now.folder, folder)
        if (left.length) await say('Your agents were moved', `Another program uses some of the old files, so they are still in ${now.folder}`)
      } else {
        if (!full) workspaces.begin(folder, examples)
        workspaces.use(data, folder)
      }
    } catch (error) { await say('Nothing was changed', error.message) }
    await begin()
  } finally { changing = false }
}

async function begin() {
  try {
    const workspace = await chosen()
    service = await start({ resources: process.resourcesPath, data, workspace, ended: (why) => { service = null; void failed(why) } })
    if (leaving) return void service.stop()
    load()
    // For a look from outside, such as a test of the build.
    if (process.argv.includes('--quit-when-ready')) setTimeout(() => app.quit(), 4000)
  } catch (error) {
    await failed(error.message)
  }
}

async function failed(why) {
  if (leaving) return
  const { response } = await dialog.showMessageBox({ type: 'error', title: 'Agent dock', message: 'Agent dock is not running', detail: why, buttons: ['Start again', 'Open the log', 'Quit'], defaultId: 0, cancelId: 2 })
  if (response === 0) return begin()
  if (response === 1) await shell.openPath(join(data, 'service.log'))
  app.quit()
}

function menu() {
  const starts = app.getLoginItemSettings({ args: ['--background'] }).openAtLogin
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: 'Open', click: show },
    { label: 'Open in browser', click: () => service && shell.openExternal(service.address) },
    { label: 'Agents folder', click: () => { const found = workspaces.current(data); if (found) void shell.openPath(found.folder) } },
    { label: 'Change agents folder…', click: () => void change() },
    { label: 'Log', click: () => existsSync(join(data, 'service.log')) && shell.openPath(join(data, 'service.log')) },
    { type: 'separator' },
    { label: 'Start with Windows', type: 'checkbox', checked: starts, click: ({ checked }) => app.setLoginItemSettings({ openAtLogin: checked, args: ['--background'] }) },
    { type: 'separator' },
    { label: 'Quit', click: () => app.quit() },
  ]))
}

function show() {
  if (window) {
    if (window.isMinimized()) window.restore()
    window.show()
    return window.focus()
  }
  window = new BrowserWindow({
    width: 1360, height: 900, minWidth: 420, minHeight: 500, icon, title: 'Agent dock', backgroundColor: '#dfe6f7',
    webPreferences: { preload: join(here, 'preload.cjs'), contextIsolation: true, sandbox: true, nodeIntegration: false },
  })
  window.on('close', (event) => {
    if (leaving) return
    event.preventDefault()
    window.hide()
  })
  window.on('closed', () => { window = null })
  const page = window.webContents
  const ours = (url) => !!service && URL.canParse(url) && new URL(url).origin === service.address
  const outside = (url) => { if (/^https?:/.test(url) || url.startsWith('mailto:')) void shell.openExternal(url) }
  page.on('will-navigate', (event, url) => { if (!ours(url)) { event.preventDefault(); outside(url) } })
  // The page opens an empty window first and sets its address later. That one belongs in the browser as well.
  page.setWindowOpenHandler(({ url }) => {
    if (url === 'about:blank' || url === '') return { action: 'allow', overrideBrowserWindowOptions: { show: false, webPreferences: { preload: undefined, sandbox: true, contextIsolation: true } } }
    outside(url)
    return { action: 'deny' }
  })
  page.on('did-create-window', (child) => {
    const take = (event, url) => { event.preventDefault(); outside(url); setImmediate(() => child.isDestroyed() || child.destroy()) }
    child.webContents.on('will-navigate', take)
    child.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  })
  page.on('before-input-event', (event, input) => {
    if (input.type === 'keyDown' && (input.key === 'F5' || input.control && input.key.toLowerCase() === 'r')) page.reload()
  })
  page.session.setPermissionRequestHandler((_, permission, answer) => answer(['clipboard-sanitized-write', 'fullscreen', 'notifications'].includes(permission)))
  load()
}
