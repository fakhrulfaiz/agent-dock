// Code with colours, to read or to change: a text area over a coloured copy of its text.
import { memo, useEffect, useMemo, useRef } from "react"

import { languageOf, pieces } from "@/lib/colours"
import { cn } from "@/lib/utils"

const Ink = memo(function Ink({ text, path }: { text: string; path: string }) {
  const all = useMemo(() => pieces(text, languageOf(path)), [text, path])
  return all.map(([kind, piece], i) =>
    kind ? (
      <span key={i} className={`ink-${kind}`}>
        {piece}
      </span>
    ) : (
      piece
    )
  )
})

function Gutter({ from, count }: { from: number; count: number }) {
  return (
    <pre
      aria-hidden
      className="sticky left-0 z-10 shrink-0 border-r bg-board px-2 text-right text-muted-foreground select-none"
    >
      {Array.from({ length: count }, (_, i) => from + i).join("\n")}
    </pre>
  )
}

const FONT = "font-mono text-xs leading-5 [tab-size:4]"

export function Listing(props: {
  text: string
  path: string
  line?: number
  mark?: number // the line that failed
}) {
  const text = props.text.replace(/\n$/, "")
  return (
    <div
      role="region"
      aria-label="Source"
      tabIndex={0}
      className={cn(
        "relative flex overflow-x-auto rounded-md border bg-board py-1",
        FONT
      )}
    >
      {props.mark !== undefined && (
        <div
          aria-hidden
          className="absolute inset-x-0 h-5 bg-destructive/15"
          style={{
            top: `${(props.mark - (props.line ?? 1)) * 1.25 + 0.25}rem`,
          }}
        />
      )}
      <Gutter from={props.line ?? 1} count={text.split("\n").length} />
      <pre className="px-3">
        <Ink text={text} path={props.path} />
      </pre>
    </div>
  )
}

/** Types words as the person would, so Ctrl+Z takes them back. */
function type(area: HTMLTextAreaElement, words: string) {
  if (document.execCommand("insertText", false, words)) return
  area.setRangeText(words, area.selectionStart, area.selectionEnd, "end")
  area.dispatchEvent(new Event("input", { bubbles: true }))
}

export function Editor(props: {
  path: string
  text: string
  line: number | null
  readOnly: boolean
  onChange: (text: string) => void
  onSave: () => void
}) {
  const { path, text, line } = props
  const box = useRef<HTMLDivElement>(null)
  const area = useRef<HTMLTextAreaElement>(null)
  const leaving = useRef(false) // after Escape, Tab moves on as everywhere else
  const step = { python: "    ", go: "\t" }[languageOf(path)] ?? "  "

  useEffect(() => {
    if (!line || !area.current || !box.current) return
    const lines = area.current.value.split("\n")
    const from = lines
      .slice(0, line - 1)
      .reduce((sum, one) => sum + one.length + 1, 0)
    area.current.focus({ preventScroll: true })
    area.current.setSelectionRange(from, from + (lines[line - 1]?.length ?? 0))
    const height = box.current.clientHeight
    box.current.scrollTop = Math.max(0, (line - 1) * 20 - height / 3)
    box.current.scrollLeft = 0
  }, [line, path])

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    const on = e.currentTarget
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
      e.preventDefault()
      props.onSave()
      return
    }
    if (props.readOnly || e.ctrlKey || e.metaKey || e.altKey) return
    if (e.nativeEvent.isComposing) return
    if (e.key === "Escape") {
      leaving.current = true
      return
    }
    const { value, selectionStart: from, selectionEnd: to } = on
    const start = value.lastIndexOf("\n", from - 1) + 1
    if (e.key === "Tab" && !leaving.current) {
      e.preventDefault()
      const several = value.slice(from, to).includes("\n")
      if (!several && !e.shiftKey) return type(on, step)
      const old = value.slice(start, to)
      const back = new RegExp(`^ {1,${step.length}}`)
      const changed = old
        .split("\n")
        .map((l) => (e.shiftKey ? l.replace(back, "") : l && step + l))
        .join("\n")
      if (changed === old) return
      on.setSelectionRange(start, to)
      type(on, changed)
      on.setSelectionRange(
        several ? start : Math.max(start, from + changed.length - old.length),
        start + changed.length
      )
    } else if (e.key === "Enter") {
      const before = value.slice(start, from)
      const indent = before.match(/^[ \t]*/)![0]
      const deeper = step.length === 4 && /[:([{]\s*$/.test(before)
      e.preventDefault()
      type(on, `\n${indent}${deeper ? step : ""}`)
    }
    leaving.current = false
  }

  return (
    <div
      ref={box}
      className={cn(
        "flex min-h-0 flex-1 overflow-auto bg-board py-1 has-[textarea:focus-visible]:outline-2 has-[textarea:focus-visible]:-outline-offset-2 has-[textarea:focus-visible]:outline-ring",
        FONT
      )}
    >
      <Gutter from={1} count={text.split("\n").length} />
      <div className="relative h-max min-h-full min-w-max flex-1">
        <pre aria-hidden className="px-3">
          <Ink text={text} path={path} />
          {"\n"}
        </pre>
        <textarea
          ref={area}
          aria-label={path}
          value={text}
          readOnly={props.readOnly}
          wrap="off"
          spellCheck={false}
          autoCapitalize="off"
          autoComplete="off"
          onChange={(e) => props.onChange(e.target.value)}
          onKeyDown={onKeyDown}
          className="absolute inset-0 size-full resize-none overflow-hidden bg-transparent px-3 text-transparent caret-foreground outline-none selection:bg-primary/25"
        />
      </div>
    </div>
  )
}
