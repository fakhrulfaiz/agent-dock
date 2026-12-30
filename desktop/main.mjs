import { app, BrowserWindow, dialog, ipcMain, Menu, nativeImage, shell, Tray } from 'electron'
import { existsSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { AGENTS, start } from './service.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const data = join(process.env.LOCALAPPDATA ?? app.getPath('appData'), 'agent-dock')
const icon = join(here, 'assets', 'icon.png')
const background = process.argv.includes('--background')
let service = null, window = null, tray = null, leaving = false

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
  app.whenReady().then(run)
}

async function run() {
  Menu.setApplicationMenu(null)
  tray = new Tray(nativeImage.createFromPath(icon).resize({ width: 16, height: 16 }))
  tray.setToolTip('Agent dock')
  tray.on('click', show)
  menu()
  if (!background) show()
  await begin()
}

async function begin() {
  try {
    service = await start({ resources: process.resourcesPath, data, ended: (why) => { service = null; void failed(why) } })
    if (leaving) return void service.stop()
    if (window) void window.loadURL(`${service.address}/`)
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
    { label: 'Agents folder', click: () => shell.openPath(AGENTS) },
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
  void window.loadURL(service ? `${service.address}/` : `file://${join(here, 'starting.html').replaceAll('\\', '/')}`)
}
