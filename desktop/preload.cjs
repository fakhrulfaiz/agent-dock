// The page keeps its token in this tab. In the app the window has it from the start, so nobody types it.
const { ipcRenderer } = require('electron')
const token = ipcRenderer.sendSync('agent-dock-token')
if (token) sessionStorage.setItem('agent-dock-token', token)
