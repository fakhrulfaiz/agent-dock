import { CheckIcon, CopyIcon } from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { Button } from "@/components/ui/button"

/** Something to copy. */
export function Line({ text }: { text: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle")
  const preRef = useRef<HTMLPreElement>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current)
    },
    []
  )

  const selectFallback = () => {
    const el = preRef.current
    if (!el) return
    const range = document.createRange()
    range.selectNodeContents(el)
    const sel = window.getSelection()
    sel?.removeAllRanges()
    sel?.addRange(range)
  }

  return (
    <div className="grid gap-1">
      <div className="flex items-start gap-2 rounded-md bg-field p-2">
        <pre
          ref={preRef}
          className="min-w-0 flex-1 py-1 font-mono text-xs break-all whitespace-pre-wrap"
        >
          {text}
        </pre>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={state === "copied" ? "Copied" : "Copy"}
          title={state === "copied" ? "Copied" : "Copy"}
          onClick={async () => {
            if (timer.current) clearTimeout(timer.current)
            try {
              if (!navigator.clipboard?.writeText) throw new Error("unavailable")
              await navigator.clipboard.writeText(text)
              setState("copied")
            } catch {
              selectFallback()
              setState("failed")
            }
            timer.current = setTimeout(() => setState("idle"), 2000)
          }}
        >
          {state === "copied" ? <CheckIcon /> : <CopyIcon />}
        </Button>
      </div>
      <span role="status" className="sr-only">
        {state === "copied"
          ? "Copied"
          : state === "failed"
            ? "Could not copy automatically; text selected"
            : ""}
      </span>
      {state === "failed" && (
        <p className="text-xs text-muted-foreground">
          Selected — press Ctrl+C to copy
        </p>
      )}
    </div>
  )
}
