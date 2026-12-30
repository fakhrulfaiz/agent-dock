const folder = document.getElementById('folder'), problem = document.getElementById('problem'), go = document.getElementById('go')
const show = (found) => {
  if (!found) return
  if (found.folder) folder.value = found.folder
  // A folder in OneDrive works, but thousands of small files of packages go through it.
  problem.textContent = found.problem ?? (/[\\/]OneDrive/i.test(folder.value) ? 'OneDrive would sync all installed packages, which is slow' : '')
}
window.setup.about().then(show)
document.getElementById('choose').onclick = async () => show(await window.setup.choose())
document.querySelector('form').onsubmit = async (event) => {
  event.preventDefault()
  go.disabled = true
  show(await window.setup.use(folder.value))
  go.disabled = false
}
