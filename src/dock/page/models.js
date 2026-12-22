// A choice of one model, with a search, as a program may know hundreds.
import { el } from './lib.js'

let count = 0

export class ModelPicker {
  // `empty` is what no choice means; with it, no choice can be chosen again.
  constructor({ empty = null, changed = () => {}, disabled = false } = {}) {
    Object.assign(this, { empty, changed, models: [], value: '', at: 0, shown: [] })
    const id = `models-${++count}`
    this.open = el('button', { type: 'button', class: 'pick', 'aria-haspopup': 'listbox', 'aria-expanded': 'false', disabled, onclick: () => this.toggle() })
    this.search = el('input', { type: 'text', role: 'combobox', placeholder: 'Search models', 'aria-label': 'Search models', 'aria-controls': id, 'aria-expanded': 'true', 'aria-autocomplete': 'list', autocomplete: 'off', spellcheck: 'false' })
    this.list = el('ul', { role: 'listbox', id, 'aria-label': 'Models' })
    this.panel = el('div', { class: 'panel', hidden: true }, this.search, this.list)
    this.node = el('div', { class: 'picker' }, this.open, this.panel)
    this.search.addEventListener('input', (e) => { e.stopPropagation(); this.at = 0; this.draw() }) // not a change of the form around it
    this.search.addEventListener('keydown', (e) => this.key(e))
    this.list.addEventListener('mousedown', (e) => e.preventDefault()) // the search keeps the focus
    this.list.addEventListener('click', (e) => { const row = e.target.closest('[data-at]'); if (row) this.pick(this.shown[row.dataset.at]) })
    this.node.addEventListener('focusout', (e) => { if (!this.node.contains(e.relatedTarget)) this.close() })
    this.label()
  }

  // models: [{ id, name }]
  offer(models, value = this.value) {
    this.models = models; this.value = value
    this.label()
    if (!this.panel.hidden) this.draw()
  }

  label() {
    const text = this.models.find((m) => m.id === this.value)?.name ?? (this.value || this.empty || 'Model')
    this.open.replaceChildren(el('span', {}, text)); this.open.title = text; this.open.setAttribute('aria-label', `Model: ${text}`)
  }

  toggle() {
    if (!this.panel.hidden) { this.close(); return }
    this.panel.hidden = false; this.open.setAttribute('aria-expanded', 'true'); this.search.value = ''
    this.at = -1; this.draw(); this.search.focus()
  }

  close() { this.panel.hidden = true; this.open.setAttribute('aria-expanded', 'false') }

  pick(model) {
    if (!model) return
    this.value = model.id; this.label(); this.close(); this.open.focus(); this.changed()
  }

  key(e) {
    if (e.isComposing) return
    const move = { ArrowDown: 1, ArrowUp: -1 }[e.key]
    if (move) { this.at = Math.max(0, Math.min(this.shown.length - 1, this.at + move)); this.draw() }
    else if (e.key === 'Enter') this.pick(this.shown[this.at])
    else if (e.key === 'Escape') { this.close(); this.open.focus() }
    else return
    e.preventDefault()
  }

  draw() {
    const words = this.search.value.toLowerCase().split(/\s+/).filter(Boolean)
    const all = this.empty === null ? this.models : [{ id: '', name: this.empty }, ...this.models]
    this.shown = all.filter((m) => words.every((w) => `${m.name} ${m.id}`.toLowerCase().includes(w)))
    if (this.at < 0) this.at = Math.max(0, this.shown.findIndex((m) => m.id === this.value))
    this.list.replaceChildren(...this.shown.map((m, i) => el('li', { role: 'option', id: `${this.list.id}-${i}`, 'data-at': i, 'aria-selected': String(m.id === this.value), class: i === this.at ? 'at' : null },
      m.name, m.id && m.id !== m.name ? el('small', { class: 'mono' }, m.id) : null)), ...(this.shown.length ? [] : [el('li', { class: 'empty' }, 'No match')]))
    if (this.shown.length) this.search.setAttribute('aria-activedescendant', `${this.list.id}-${this.at}`); else this.search.removeAttribute('aria-activedescendant')
    this.list.children[this.at]?.scrollIntoView({ block: 'nearest' })
  }
}
