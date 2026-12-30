// The page keeps its token in this tab. In the app the window has it from the start, so nobody types it.
const { contextBridge, ipcRenderer } = require('electron')
const token = ipcRenderer.sendSync('agent-dock-token')
if (token) sessionStorage.setItem('agent-dock-token', token)
if (location.protocol === 'file:' && location.pathname.endsWith('/setup.html'))
  contextBridge.exposeInMainWorld('setup', {
    about: () => ipcRenderer.invoke('setup-about'),
    choose: () => ipcRenderer.invoke('setup-choose'),
    use: (folder) => ipcRenderer.invoke('setup-use', String(folder)),
  })
