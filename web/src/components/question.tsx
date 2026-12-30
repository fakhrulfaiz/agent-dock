// A question of an agent: choices, several of them, own words, or a plan to accept.
import { useState } from "react"

import { Reply } from "@/components/markdown"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { Ask } from "@/lib/types"
import { cn } from "@/lib/utils"

/** Whether it is one that is answered here, and not by one press on a button. */
export const isForm = (ask: Ask) =>
  Boolean(ask.many || ask.own || ask.choices.some((c) => c.about))

export function QuestionForm(props: {
  ask: Ask
  disabled: boolean
  onAnswer: (given: number | string) => void
}) {
  const { ask, disabled } = props
  const [picked, setPicked] = useState<number[]>([])
  const [own, setOwn] = useState("")
  const words = own.trim()
  const chosen = [...picked].sort((a, b) => a - b)
  const names = chosen.map((i) => ask.choices[i].name)
  const numbers = chosen.map((i) => String(i + 1)) // a name with a comma would be read as two
  const ready = words || (ask.many && picked.length > 0)
  return (
    <form
      aria-label="Answer"
      className="grid gap-1.5"
      onSubmit={(e) => {
        e.preventDefault()
        if (disabled || !ready) return
        props.onAnswer(
          words ||
            (names.some((n) => n.includes(",")) ? numbers : names).join(", ")
        )
      }}
    >
      {ask.choices.map(({ name, about }, i) => (
        <button
          key={i}
          type="button"
          role={ask.many ? "checkbox" : undefined}
          aria-checked={ask.many ? picked.includes(i) : undefined}
          disabled={disabled}
          className={cn(
            "flex cursor-pointer items-start gap-2 rounded-md border bg-card px-3 py-2 text-left text-sm outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50",
            picked.includes(i) && "border-primary"
          )}
          onClick={() => {
            if (!ask.many) return props.onAnswer(i)
            setOwn("")
            setPicked(
              picked.includes(i)
                ? picked.filter((one) => one !== i)
                : [...picked, i]
            )
          }}
        >
          {ask.many && (
            <span
              aria-hidden
              className={cn(
                "mt-0.5 grid size-4 shrink-0 place-items-center rounded-sm border text-xs",
                picked.includes(i) &&
                  "border-primary bg-primary text-primary-foreground"
              )}
            >
              {picked.includes(i) && "✓"}
            </span>
          )}
          <span className="grid min-w-0 gap-0.5">
            <span className="font-medium wrap-anywhere">{name}</span>
            {about && (
              <span className="text-xs wrap-anywhere text-muted-foreground">
                {about}
              </span>
            )}
          </span>
        </button>
      ))}
      {(ask.own || ask.many) && (
        <div className="flex gap-2">
          {ask.own && (
            <Input
              aria-label="Your own answer"
              placeholder={ask.choices.length ? "Something else" : "Answer"}
              className="min-w-0 flex-1 bg-card"
              value={own}
              disabled={disabled}
              onChange={(e) => {
                setOwn(e.target.value)
                setPicked([])
              }}
            />
          )}
          <Button type="submit" disabled={disabled || !ready}>
            Answer
          </Button>
        </div>
      )}
    </form>
  )
}

export const PlanText = ({ text }: { text: string }) => (
  <div
    tabIndex={0}
    aria-label="Plan"
    className="max-h-[50svh] overflow-y-auto rounded-md bg-card p-3 text-sm"
  >
    <Reply text={text} />
  </div>
)
