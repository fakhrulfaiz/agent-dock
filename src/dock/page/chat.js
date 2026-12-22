// The conversation with the open agent.
import { ModelPicker } from './models.js'
import { announce, cancel, duration, el, icon, iconButton, mark, newId, rpc } from './lib.js'

async function* events(response) {
  if (!response.headers.get('content-type')?.includes('event-stream')) { yield await response.json(); return }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) return
    buffer += value
    const lines = buffer.split('\n')
    buffer = lines.pop()
    for (const line of lines) if (line.startsWith('data:')) yield JSON.parse(line.slice(5))
  }
}

export class Chat {
  constructor(agent, page) {
    this.agent = agent
    this.page = page // { changed(chat), code(where), collapse() }
    this.log = el('div', { class: 'log', role: 'log' })
    this.message = el('textarea', { rows: 2, placeholder: 'Message', 'aria-label': 'Message' })
    this.model = new ModelPicker()
    this.known = { models: [], model: null } // what the agent's program says it has
    this.stop = el('button', { type: 'button', class: 'danger', onclick: () => this.cancel() }, icon('stop'), 'Stop')
    this.submit = el('button', { type: 'submit', class: 'primary' }, 'Send')
    this.fresh = iconButton('New conversation', 'plus', () => this.restart())
    this.scroll = el('div', { class: 'scroll' }, this.log)
    const form = el('form', { onsubmit: (e) => { e.preventDefault(); this.send() } }, this.message, el('div', { class: 'row' }, this.model.node, el('span', { class: 'grow' }), this.stop, this.submit))
    this.message.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); this.send() } })
    this.node = el('div', { class: 'chat' }, el('div', { class: 'bar' }, el('h2', {}, 'Chat'), el('span', { class: 'grow' }), this.fresh, iconButton('Hide chat', 'x', () => page.collapse(), { id: 'hide-chat' })), this.scroll, form)
    this.context = newId()
    this.busy = this.stopping = false
    this.task = null
    this.run = null // the latest run: { steps, state, started, seconds }
    this.update(agent)
  }

  update(agent) {
    this.agent = agent
    const { models: offered, model: usual } = agent.models.length ? { models: [] } : this.known
    const names = new Map(offered.map((m) => [m.id, m.name])), ids = [...new Set([agent.model, ...agent.models, ...names.keys()].filter(Boolean))]
    const of = ids.join('\n')
    if (this.of !== of) {
      this.of = of
      this.model.offer(ids.map((id) => ({ id, name: names.get(id) ?? id })), ids.includes(this.model.value) ? this.model.value : agent.model ?? usual ?? ids[0] ?? '')
    }
    this.model.node.hidden = ids.length < 2
    this.stop.hidden = !this.busy
    this.stop.disabled = !this.task || this.stopping
    this.submit.hidden = this.busy
    this.fresh.disabled = this.busy
  }

  offer(models, model) {
    this.known = { models: models ?? [], model }
    this.update(this.agent)
  }

  // Keeps the end in view while it grows, unless the person scrolled up.
  add(change) {
    const { scroll } = this, atEnd = scroll.scrollTop + scroll.clientHeight >= scroll.scrollHeight - 40
    change()
    if (atEnd) scroll.scrollTop = scroll.scrollHeight
  }

  restart() {
    this.context = newId(); this.run = null
    this.log.replaceChildren(); this.message.focus(); this.page.changed(this)
  }

  async cancel() {
    this.stopping = true; this.update(this.agent); this.message.focus()
    try { await cancel(this.agent.id, this.task) } catch (e) { this.stopping = false; this.update(this.agent); this.say(e.message, 'bad') }
  }

  say(words, kind, turn = this.log.lastChild) { this.add(() => turn?.append(el('p', { class: `text ${kind}` }, words))) }

  async send() {
    const text = this.message.value.trim()
    if (!text || this.busy) return
    const { agent } = this, steps = el('ol', { class: 'steps', 'aria-label': 'Steps' }), answer = el('div', { class: 'text' }), end = el('div', { class: 'end' })
    const turn = el('div', { class: 'turn' }, steps, answer), chips = new Map()
    const run = this.run = { steps: [], state: 'running', started: Date.now() / 1000 }
    this.message.value = ''; this.message.focus()
    Object.assign(this, { busy: true, task: null, stopping: false })
    this.log.append(el('div', { class: 'text said' }, text), turn)
    this.scroll.scrollTop = this.scroll.scrollHeight
    this.update(agent); this.page.changed(this)
    let usage
    try {
      const metadata = this.model.node.hidden ? undefined : { model: this.model.value }
      const message = { messageId: newId(), contextId: this.context, role: 'ROLE_USER', parts: [{ text }], metadata }
      for await (const { result, error } of events(await rpc(agent.id, 'SendStreamingMessage', { message }))) {
        if (error) throw new Error(error.message)
        if (result.task) { this.task = result.task.id; this.update(this.agent) }
        if (result.artifactUpdate) this.add(() => {
          if (!result.artifactUpdate.append) answer.replaceChildren()
          answer.append(document.createTextNode(result.artifactUpdate.artifact.parts.map((p) => p.text ?? '').join('')))
        })
        if (!result.statusUpdate) continue
        const { status, metadata: meta } = result.statusUpdate
        if (meta?.node) {
          const known = run.steps.find((s) => s.id === meta.node.id)
          if (known) Object.assign(known, meta.node)
          else if (meta.node.name) run.steps.push({ ...meta.node, since: Date.now() / 1000 }) // by this clock, for the running time
          if (meta.step) this.add(() => { const chip = el('li', { class: 'running' }, meta.step); chips.set(meta.node.id, chip); steps.append(chip) })
          else if (meta.node.state !== 'running') chips.get(meta.node.id)?.setAttribute('class', meta.node.state)
          this.page.changed(this)
        }
        const state = status.state.replace('TASK_STATE_', '').toLowerCase()
        if (state === 'submitted' || state === 'working') continue
        const words = (status.message?.parts ?? []).map((p) => p.text ?? '').join('')
        run.state = { canceled: 'cancelled', rejected: 'failed' }[state] ?? state
        usage = meta?.usage
        if (state === 'input_required') { this.say(words, 'question', turn); announce(words) }
        if (run.state === 'failed') {
          this.say(words || 'Failed', 'bad', turn); announce(words)
          if (meta?.where) this.add(() => turn.lastChild.append(' ', this.page.place(meta.where)))
        }
        if (state === 'completed') announce(answer.textContent)
        break
      }
      if (run.state === 'running') throw new Error('The connection was lost')
    } catch (e) { run.state = 'failed'; this.say(e.message, 'bad', turn) }
    run.seconds = Date.now() / 1000 - run.started
    for (const s of run.steps) if (s.state === 'running') Object.assign(s, { state: { cancelled: 'stopped', failed: 'failed', input_required: 'waiting' }[run.state] ?? 'done', seconds: Date.now() / 1000 - s.since })
    for (const chip of chips.values()) if (chip.className === 'running') chip.className = { cancelled: 'stopped', input_required: 'waiting' }[run.state] ?? 'failed'
    this.add(() => turn.append(end))
    end.append(run.state === 'cancelled' ? 'Stopped · ' : '', duration(run.seconds), usage ? ` · ${usage.input_tokens} tokens in, ${usage.output_tokens} out` : '')
    Object.assign(this, { busy: false, task: null })
    this.update(this.agent); this.page.changed(this, true)
  }
}
