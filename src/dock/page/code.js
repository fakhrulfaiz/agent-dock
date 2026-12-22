// A small code editor: line numbers, colours, indenting. A text area over a coloured copy of its text.
import { el } from './lib.js'

const WORDS = {
  python: 'False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda match case nonlocal not or pass raise return try while with yield',
  yaml: 'true false null', toml: 'true false',
}
const LANGUAGES = { py: 'python', yaml: 'yaml', yml: 'yaml', toml: 'toml' }
export const languageOf = (path) => LANGUAGES[path.split('.').pop()] ?? ''
const patterns = {}
function pattern(language) {
  return patterns[language] ??= new RegExp([
    '(?<comment>#[^\\n]*)',
    '(?<string>"""[^]*?(?:"""|(?![^]))|\'\'\'[^]*?(?:\'\'\'|(?![^]))|"(?:\\\\.|[^"\\\\\\n])*"?|\'(?:\\\\.|[^\'\\\\\\n])*\'?)',
    ...(language === 'python' ? ['(?<name>(?<=\\b(?:def|class)\\s+)\\w+|@[\\w.]+)'] : ['(?<name>(?<=^\\s*(?:- )?)[\\w.-]+(?=\\s*[:=])|^\\[.*\\]$)']),
    `(?<word>\\b(?:${WORDS[language].split(' ').join('|')})\\b)`, '(?<number>\\b\\d[\\w.]*\\b)',
  ].join('|'), 'gm')
}
export function coloured(text, language) {
  const out = document.createDocumentFragment()
  if (!language || text.length > 100_000) { out.append(text); return out }
  let at = 0
  for (const match of text.matchAll(pattern(language))) {
    out.append(text.slice(at, match.index), el('span', { class: `c-${Object.keys(match.groups).find((k) => match.groups[k] !== undefined)}` }, match[0]))
    at = match.index + match[0].length
  }
  out.append(text.slice(at))
  return out
}
const numbers = (from, count) => Array.from({ length: count }, (_, i) => from + i).join('\n')
export function listing(text, path, line = 1) {
  const body = text.replace(/\n$/, '')
  return el('div', { class: 'code', tabindex: 0, role: 'region', 'aria-label': 'Source' }, el('pre', { class: 'gutter', 'aria-hidden': 'true' }, numbers(line, body.split('\n').length)), el('pre', { class: 'ink' }, coloured(body, languageOf(path))))
}

export function editor({ path, text, readonly, onchange, onsave }) {
  const language = languageOf(path)
  const gutter = el('pre', { class: 'gutter', 'aria-hidden': 'true' }), ink = el('pre', { class: 'ink', 'aria-hidden': 'true' })
  const area = el('textarea', { spellcheck: 'false', autocapitalize: 'off', autocomplete: 'off', wrap: 'off', readonly, 'aria-label': path })
  const node = el('div', { class: 'code edit' }, gutter, el('div', { class: 'stage' }, ink, area))
  let leaving = false // after Escape, Tab moves on as everywhere else
  const paint = () => {
    ink.replaceChildren(coloured(area.value, language), '\n')
    const count = area.value.split('\n').length
    if (gutter.dataset.count !== String(count)) { gutter.dataset.count = count; gutter.textContent = numbers(1, count) }
  }
  const type = (words) => { if (!document.execCommand('insertText', false, words)) { area.setRangeText(words, area.selectionStart, area.selectionEnd, 'end'); area.dispatchEvent(new Event('input')) } }
  area.value = text
  area.addEventListener('input', () => { paint(); onchange?.(area.value) })
  area.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); onsave?.(); return }
    if (readonly || e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return
    if (e.key === 'Escape') { leaving = true; return }
    const { value, selectionStart: from, selectionEnd: to } = area, start = value.lastIndexOf('\n', from - 1) + 1
    const step = language === 'python' ? '    ' : '  '
    if (e.key === 'Tab' && !leaving) {
      e.preventDefault()
      const several = value.slice(from, to).includes('\n')
      if (!several && !e.shiftKey) return type(step)
      const old = value.slice(start, to), changed = old.split('\n').map((l) => (e.shiftKey ? l.replace(new RegExp(`^ {1,${step.length}}`), '') : l && step + l)).join('\n')
      area.setSelectionRange(start, to); type(changed)
      area.setSelectionRange(several ? start : Math.max(start, from + changed.length - old.length), start + changed.length)
    } else if (e.key === 'Enter') {
      const line = value.slice(start, from), indent = line.match(/^[ \t]*/)[0]
      e.preventDefault(); type(`\n${indent}${language === 'python' && /[:([{]\s*$/.test(line) ? step : ''}`)
    }
    leaving = false
  })
  paint()
  return {
    node, area,
    get text() { return area.value },
    goto(line) {
      const lines = area.value.split('\n'), from = lines.slice(0, line - 1).join('\n').length + (line > 1 ? 1 : 0)
      area.focus({ preventScroll: true }); area.setSelectionRange(from, from + (lines[line - 1]?.length ?? 0))
      node.scrollTop = Math.max(0, (line - 1) * 20 - node.clientHeight / 3); node.scrollLeft = 0
    },
  }
}
