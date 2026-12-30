// Changes a piece of code. The editor itself is in lib/editor.ts, which comes only when this is shown.
import { useEffect, useRef, useState } from "react"

import { Quiet } from "@/components/form"
import type { CodeEditor, Known, Mark, Spot } from "@/lib/editor"
import { cn } from "@/lib/utils"

const NONE: never[] = []
const NOTHING: Known = { fields: NONE, nodes: NONE }

export function Editor(props: {
  path: string
  text: string
  line?: number | null
  readOnly?: boolean
  against?: string | null // the text it is compared with, when a person wants to see that
  marks?: Mark[]
  spots?: Spot[]
  known?: Known
  className?: string
  onChange: (text: string) => void
  onSave: () => void
  onReady?: (editor: CodeEditor | null) => void
  onAsk?: (from: number, to: number, text: string) => void
}) {
  const { path, text, line, readOnly = false, against = null } = props
  const { marks = NONE, spots = NONE, known = NOTHING } = props
  const host = useRef<HTMLDivElement>(null)
  const first = useRef(props)
  const [editor, setEditor] = useState<CodeEditor | null>(null)
  const [problem, setProblem] = useState("")

  useEffect(() => {
    first.current = props
    editor?.take(props)
  })
  useEffect(() => {
    let made: CodeEditor | null = null
    let gone = false
    import("@/lib/editor").then(
      ({ CodeEditor }) => {
        if (gone || !host.current) return
        const { text, readOnly = false } = first.current
        made = new CodeEditor(host.current, path, text, readOnly, first.current)
        setEditor(made)
        first.current.onReady?.(made)
      },
      () => setProblem("The editor could not be loaded. Load the page again")
    )
    return () => {
      gone = true
      made?.close()
      first.current.onReady?.(null)
      setEditor(null)
    }
  }, [path])
  useEffect(() => editor?.put(text), [editor, text])
  useEffect(() => editor?.readOnly(readOnly), [editor, readOnly])
  useEffect(() => editor?.against(against), [editor, against])
  useEffect(
    () => editor?.show(marks, spots, known),
    [editor, marks, spots, known]
  )
  useEffect(() => {
    if (line) editor?.goTo(line)
  }, [editor, line])

  return (
    <>
      {!editor && <Quiet>{problem || "Loading…"}</Quiet>}
      <div
        ref={host}
        className={cn("min-h-0 flex-1 bg-board", props.className)}
        hidden={!editor}
      />
    </>
  )
}
