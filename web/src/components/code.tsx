// Pieces of code with colours, to read. What changes code is in code-editor.tsx.
import { memo, useMemo } from "react"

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
