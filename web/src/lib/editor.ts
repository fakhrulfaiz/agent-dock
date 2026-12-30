// The editor of Code: CodeMirror, with what agent-dock knows about the agent. It comes to the page only when Code is opened.
//
// It lives in a shadow root. There CodeMirror gives its styles to the browser as objects, which the content policy of the page allows;
// in the page itself it would write a <style> element, which the policy refuses. Colours come in as variables, see index.css.
import {
  autocompletion,
  closeBrackets,
  closeBracketsKeymap,
  completionKeymap,
  type CompletionContext,
} from "@codemirror/autocomplete"
import {
  defaultKeymap,
  history,
  historyKeymap,
  indentWithTab,
} from "@codemirror/commands"
import { python } from "@codemirror/lang-python"
import {
  bracketMatching,
  HighlightStyle,
  indentUnit,
  syntaxHighlighting,
} from "@codemirror/language"
import { lintGutter, setDiagnostics } from "@codemirror/lint"
import { unifiedMergeView } from "@codemirror/merge"
import { highlightSelectionMatches, searchKeymap } from "@codemirror/search"
import {
  Compartment,
  EditorSelection,
  EditorState,
  RangeSetBuilder,
  StateEffect,
  StateField,
  type StateEffectType,
} from "@codemirror/state"
import {
  Decoration,
  drawSelection,
  EditorView,
  highlightActiveLine,
  highlightActiveLineGutter,
  keymap,
  lineNumbers,
  showTooltip,
  ViewPlugin,
  WidgetType,
  type DecorationSet,
  type Tooltip,
  type ViewUpdate,
} from "@codemirror/view"
import { tags as t } from "@lezer/highlight"

import { languageOf, pieces } from "./colours"

/** A part of the picture whose code begins at a line. */
export type Spot = { line: number; name: string; open: () => void }
export type Mark = { line: number; words: string }
/** What can be written between quotes: the fields of the state, and the names of nodes. */
export type Known = { fields: string[]; nodes: string[] }

export type Hands = {
  onChange: (text: string) => void
  onSave: () => void
  onAsk?: (from: number, to: number, text: string) => void
}

// The names of index.css, as styles of the page do not reach in here. Fonts and variables do.
const MONO = '"JetBrains Mono Variable", ui-monospace, monospace'
const SANS = '"Inter Variable", system-ui, sans-serif'
const WORD = "light-dark(#7a33a8, #cfa3f0)"

const LOOK = EditorView.theme({
  "&": {
    height: "100%",
    fontSize: "0.75rem",
    color: "var(--foreground)",
    backgroundColor: "var(--board)",
  },
  "&.cm-focused": { outline: "2px solid var(--ring)", outlineOffset: "-2px" },
  ".cm-scroller": { fontFamily: MONO, lineHeight: "1.25rem" },
  ".cm-content": { padding: "0.25rem 0", caretColor: "var(--foreground)" },
  ".cm-line": { padding: "0 0.75rem" },
  ".cm-cursor": { borderLeftColor: "var(--foreground)" },
  ".cm-gutters": {
    backgroundColor: "var(--board)",
    color: "var(--muted-foreground)",
    borderRight: "1px solid var(--border)",
  },
  ".cm-activeLine, .cm-activeLineGutter": {
    backgroundColor: "color-mix(in oklab, var(--primary) 7%, transparent)",
  },
  "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground":
    {
      backgroundColor: "color-mix(in oklab, var(--primary) 25%, transparent)",
    },
  ".cm-selectionMatch, .cm-searchMatch": {
    backgroundColor: "color-mix(in oklab, var(--warn) 25%, transparent)",
  },
  ".cm-searchMatch-selected": {
    backgroundColor: "color-mix(in oklab, var(--warn) 50%, transparent)",
  },
  ".cm-matchingBracket, &.cm-focused .cm-matchingBracket": {
    backgroundColor: "color-mix(in oklab, var(--ok) 25%, transparent)",
  },
  ".cm-panels, .cm-tooltip": {
    backgroundColor: "var(--popover)",
    color: "var(--popover-foreground)",
    borderColor: "var(--border)",
    fontFamily: SANS,
  },
  ".cm-tooltip": { border: "1px solid var(--border)", borderRadius: "0.4rem" },
  ".cm-tooltip.cm-tooltip-autocomplete > ul": {
    fontFamily: MONO,
  },
  ".cm-tooltip-autocomplete ul li[aria-selected]": {
    backgroundColor: "var(--primary)",
    color: "var(--primary-foreground)",
  },
  ".cm-textfield, .cm-button": {
    fontSize: "0.75rem",
    color: "inherit",
    backgroundColor: "var(--card)",
    backgroundImage: "none",
    border: "1px solid var(--input)",
    borderRadius: "0.3rem",
  },
  ".cm-lintRange-error": {
    backgroundImage: "none",
    textDecoration: "underline wavy var(--destructive)",
  },
  ".cm-diagnostic-error": { borderLeftColor: "var(--destructive)" },
  ".cm-broken": {
    backgroundColor: "color-mix(in oklab, var(--destructive) 13%, transparent)",
  },
  ".ink-comment": { color: "var(--muted-foreground)" },
  ".ink-string": { color: "var(--ok)" },
  ".ink-word": { color: WORD },
  ".ink-number": { color: "var(--warn)" },
  ".ink-name": { color: "var(--primary)" },
  ".cm-spot, .cm-ask": {
    font: `500 0.6875rem ${SANS}`,
    color: "var(--primary)",
    backgroundColor: "color-mix(in oklab, var(--primary) 10%, transparent)",
    border: "0",
    borderRadius: "0.3rem",
    padding: "0 0.4rem",
    cursor: "pointer",
  },
  ".cm-above": { padding: "0 0.75rem", lineHeight: "1.25rem" },
  ".cm-ask": { padding: "0.3rem 0.5rem" },
  ".cm-spot:hover, .cm-ask:hover": { textDecoration: "underline" },
  "&.cm-merge-b .cm-changedLine, .cm-insertedLine": {
    backgroundColor: "color-mix(in oklab, var(--ok) 13%, transparent)",
  },
  "&.cm-merge-b .cm-changedText": {
    background: "color-mix(in oklab, var(--ok) 25%, transparent)",
  },
  ".cm-deletedChunk": {
    backgroundColor: "color-mix(in oklab, var(--destructive) 10%, transparent)",
    paddingLeft: "0.75rem",
  },
  ".cm-deletedChunk .cm-deletedText": {
    background: "color-mix(in oklab, var(--destructive) 22%, transparent)",
  },
})

const PYTHON = HighlightStyle.define([
  { tag: t.comment, color: "var(--muted-foreground)" },
  { tag: [t.string, t.special(t.string)], color: "var(--ok)" },
  {
    tag: [t.keyword, t.bool, t.null, t.operatorKeyword, t.self],
    color: WORD,
  },
  { tag: t.number, color: "var(--warn)" },
  {
    tag: [t.definition(t.function(t.variableName)), t.definition(t.className)],
    color: "var(--primary)",
  },
])

/** The colours of the other languages, as elsewhere on the page. */
const inked = (language: string) => {
  const kinds = new Map<string, Decoration>()
  const kindOf = (kind: string) => {
    if (!kinds.has(kind))
      kinds.set(kind, Decoration.mark({ class: `ink-${kind}` }))
    return kinds.get(kind)!
  }
  const all = (view: EditorView) => {
    const made = new RangeSetBuilder<Decoration>()
    let at = 0
    for (const [kind, piece] of pieces(view.state.doc.toString(), language)) {
      if (kind) made.add(at, at + piece.length, kindOf(kind))
      at += piece.length
    }
    return made.finish()
  }
  return ViewPlugin.fromClass(
    class {
      decorations: DecorationSet
      constructor(view: EditorView) {
        this.decorations = all(view)
      }
      update(change: ViewUpdate) {
        if (change.docChanged) this.decorations = all(change.view)
      }
    },
    { decorations: (plugin) => plugin.decorations }
  )
}

class SpotLabel extends WidgetType {
  spot: Spot
  constructor(spot: Spot) {
    super()
    this.spot = spot
  }
  eq(other: SpotLabel) {
    return other.spot.name === this.spot.name
  }
  toDOM() {
    const row = document.createElement("div")
    row.className = "cm-above"
    const button = document.createElement("button")
    button.type = "button"
    button.className = "cm-spot"
    button.textContent = this.spot.name
    button.title = `Show ${this.spot.name} on the picture`
    button.onclick = () => this.spot.open()
    row.append(button)
    return row
  }
  ignoreEvent() {
    return true
  }
}

const setSpots = StateEffect.define<Spot[]>()
const setBroken = StateEffect.define<number[]>()
const atLine = (state: EditorState, line: number) =>
  line >= 1 && line <= state.doc.lines ? state.doc.line(line) : null

/** Decorations that stay with their line while a person types above it. */
const staying = <T>(
  effect: StateEffectType<T>,
  make: (state: EditorState, value: T) => DecorationSet
) =>
  StateField.define<DecorationSet>({
    create: () => Decoration.none,
    update(now, change) {
      now = now.map(change.changes)
      for (const one of change.effects)
        if (one.is(effect)) now = make(change.state, one.value)
      return now
    },
    provide: (field) => EditorView.decorations.from(field),
  })

const SPOTS = staying<Spot[]>(setSpots, (state, spots) =>
  Decoration.set(
    spots.flatMap((spot) => {
      const line = atLine(state, spot.line)
      return line
        ? [
            Decoration.widget({
              widget: new SpotLabel(spot),
              block: true,
              side: -1,
            }).range(line.from),
          ]
        : []
    }),
    true
  )
)
const BROKEN = staying<number[]>(setBroken, (state, lines) =>
  Decoration.set(
    lines.flatMap((one) => {
      const line = atLine(state, one)
      return line
        ? [Decoration.line({ class: "cm-broken" }).range(line.from)]
        : []
    }),
    true
  )
)

/** A button beside what is selected. */
const asking = (hands: () => Hands) => {
  const find = (state: EditorState): Tooltip | null => {
    const { main } = state.selection
    if (main.empty || !state.sliceDoc(main.from, main.to).trim()) return null
    return {
      pos: main.from,
      above: true,
      create: (view) => {
        const dom = document.createElement("div")
        const button = document.createElement("button")
        button.type = "button"
        button.className = "cm-ask"
        button.textContent = "Ask about this"
        button.onmousedown = (event) => event.preventDefault() // the selection stays
        button.onclick = () => {
          const { from, to } = view.state.selection.main
          const last = view.state.doc.lineAt(to)
          // A selection of whole lines ends at the beginning of the next one.
          const end =
            to === last.from && to > from ? last.number - 1 : last.number
          const first = view.state.doc.lineAt(from)
          hands().onAsk?.(
            first.number,
            end,
            view.state.sliceDoc(first.from, view.state.doc.line(end).to)
          )
        }
        dom.append(button)
        return { dom }
      },
    }
  }
  return StateField.define<Tooltip | null>({
    create: find,
    update: (now, change) =>
      change.docChanged || change.selection ? find(change.state) : now,
    provide: (field) => showTooltip.from(field),
  })
}

/** Names between quotes, where the code before says what belongs there. */
const names = (known: () => Known) => (context: CompletionContext) => {
  const field = context.matchBefore(/\bstate(?:\[|\.get\()["'][\w]*/)
  const node =
    field ??
    context.matchBefore(/(?:\badd_\w*edges?\([^()\n]*|\bgoto=)["'][\w ]*/)
  if (!node) return null
  const { fields, nodes } = known()
  const options = (field ? fields : nodes).map((label) => ({
    label,
    type: field ? "property" : "function",
  }))
  const from = node.from + node.text.search(/[\w ]*$/)
  return options.length ? { from, options, validFor: /^[\w ]*$/ } : null
}

export class CodeEditor {
  view: EditorView
  private hands: Hands
  private known: Known = { fields: [], nodes: [] }
  private base = new Compartment()
  private lock = new Compartment()
  private marks: Mark[] = []

  constructor(
    host: HTMLElement,
    path: string,
    text: string,
    readOnly: boolean,
    hands: Hands
  ) {
    this.hands = hands
    const root = host.shadowRoot ?? host.attachShadow({ mode: "open" })
    const language = languageOf(path)
    const ours = [{ autocomplete: names(() => this.known) }] // one for good, as its answers belong to it
    const step = { python: "    ", go: "\t" }[language] ?? "  "
    this.view = new EditorView({
      parent: root,
      root,
      state: EditorState.create({
        doc: text,
        extensions: [
          LOOK,
          lineNumbers(),
          lintGutter(),
          history(),
          drawSelection(),
          highlightActiveLine(),
          highlightActiveLineGutter(),
          highlightSelectionMatches(),
          bracketMatching(),
          closeBrackets(),
          indentUnit.of(step),
          EditorState.tabSize.of(4),
          SPOTS,
          BROKEN,
          language === "python"
            ? [
                python(),
                syntaxHighlighting(PYTHON),
                autocompletion({ activateOnTyping: true }),
                EditorState.languageData.of(() => ours),
              ]
            : inked(language),
          this.base.of([]),
          this.lock.of(EditorState.readOnly.of(readOnly)),
          hands.onAsk ? asking(() => this.hands) : [],
          keymap.of([
            {
              key: "Mod-s",
              preventDefault: true,
              run: () => {
                this.hands.onSave()
                return true
              },
            },
            ...closeBracketsKeymap,
            ...completionKeymap,
            ...searchKeymap,
            ...historyKeymap,
            ...defaultKeymap,
            indentWithTab, // Escape, then Tab, moves on as everywhere else
          ]),
          EditorView.contentAttributes.of({
            "aria-label": path,
            spellcheck: "false",
            autocapitalize: "off",
          }),
          EditorView.updateListener.of((change) => {
            if (change.docChanged) this.hands.onChange(this.text)
          }),
        ],
      }),
    })
  }

  get text() {
    return this.view.state.doc.toString()
  }

  take(hands: Hands) {
    this.hands = hands
  }

  /** The text of the file when it changed elsewhere. What did not change keeps its place. */
  put(text: string) {
    const now = this.text
    if (text === now) return
    let from = 0
    while (from < text.length && text[from] === now[from]) from++
    let end = 0
    while (
      end < Math.min(text.length, now.length) - from &&
      text[text.length - 1 - end] === now[now.length - 1 - end]
    )
      end++
    this.view.dispatch({
      changes: {
        from,
        to: now.length - end,
        insert: text.slice(from, text.length - end),
      },
    })
  }

  /** Puts text where the cursor is. */
  insert(text: string) {
    this.view.dispatch(this.view.state.replaceSelection(text))
    this.view.focus()
  }

  goTo(number: number) {
    const line = atLine(this.view.state, number)
    if (!line) return
    this.view.dispatch({
      selection: EditorSelection.cursor(line.from),
      effects: EditorView.scrollIntoView(line.from, { y: "center" }),
    })
    this.view.focus()
  }

  readOnly(value: boolean) {
    this.view.dispatch({
      effects: this.lock.reconfigure(EditorState.readOnly.of(value)),
    })
  }

  /** Shows what is different from this text, or stops that. */
  against(saved: string | null) {
    this.view.dispatch({
      effects: this.base.reconfigure(
        saved === null
          ? []
          : unifiedMergeView({
              original: saved,
              mergeControls: false,
              syntaxHighlightDeletions: false,
            })
      ),
    })
  }

  show(marks: Mark[], spots: Spot[], known: Known) {
    this.known = known
    const { state } = this.view
    const same = JSON.stringify(marks) === JSON.stringify(this.marks)
    this.marks = marks
    this.view.dispatch({ effects: setSpots.of(spots) })
    if (same) return // they moved with what was typed
    this.view.dispatch(
      setDiagnostics(
        state,
        marks.flatMap(({ line: number, words }) => {
          const line = atLine(state, number)
          if (!line) return []
          const from = line.from + line.text.search(/\S|$/)
          return [
            { from, to: line.to, severity: "error" as const, message: words },
          ]
        })
      )
    )
    this.view.dispatch({ effects: setBroken.of(marks.map((m) => m.line)) })
  }

  close() {
    this.view.destroy()
  }
}
