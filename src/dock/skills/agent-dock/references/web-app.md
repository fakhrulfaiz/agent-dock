# Web Apps & AG-UI (`serve:`, `shows:`, `page_tools:`)

## Existing web app (`serve:`)
```yaml
serve:
  command: "python app.py --port {port}"
  port_variable: PORT
```
- Must bind `127.0.0.1` only. Receives variables in `env`. Served under `/<id>/app/` when the person clicks **Start** in Settings (you never start it).
- Relative links and `/` links work; WebSockets must use relative URLs (`new URL("live", location.href)`).

## Static page when the person asks for one (`serve: {folder: ui}`)
Write `ui/index.html` with local CSS/JS (no CDN). Call the agent without a token:
```js
const conversation = crypto.randomUUID()
const res = await fetch(".dock/invoke", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ input: "...", conversation }),
})
const { state, output, question, problem } = await res.json()
```
Or stream over `.dock/ag-ui`. Always render agent output as text (`textContent`), never HTML.

## Sharing state & page tools with AG-UI
```yaml
shows:
  state: [plan]
  tools: [search]
page_tools:
  show_map: {about: Shows a place on the map, takes: {place: text}}
```
