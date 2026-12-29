// What models and tools answer when a test is practiced. A person can make one up, or have a tool fail.
import {
  ChevronRightIcon,
  CircleXIcon,
  SparklesIcon,
  WrenchIcon,
} from "lucide-react"
import { useEffect, useState } from "react"

import { Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { Textarea } from "@/components/ui/textarea"
import { get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import type { KeptAnswer } from "@/lib/types"
import { cn } from "@/lib/utils"

export function PracticeAnswers(props: { agent: string; file: string }) {
  const [open, setOpen] = useState(false)
  return (
    <Collapsible
      open={open}
      onOpenChange={setOpen}
      className="min-w-0 sm:col-span-2"
    >
      <CollapsibleTrigger className="group flex min-h-6 items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ChevronRightIcon
          aria-hidden
          className="size-4 transition-transform group-data-panel-open:rotate-90 motion-reduce:transition-none"
        />
        Practice answers
      </CollapsibleTrigger>
      <CollapsibleContent>{open && <Answers {...props} />}</CollapsibleContent>
    </Collapsible>
  )
}

function Answers(props: { agent: string; file: string }) {
  const { agent, file } = props
  const path = of(agent, "/tests/practice")
  const [answers, setAnswers] = useState<KeptAnswer[]>([])
  const [typed, setTyped] = useState(false)
  const [problem, setProblem] = useState("")
  useEffect(() => {
    let current = true
    get<{ answers: KeptAnswer[] }>(
      `${path}?file=${encodeURIComponent(file)}`
    ).then(
      (found) => current && setAnswers(found.answers),
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [path, file])
  const change = (at: number, some: Partial<KeptAnswer>) => {
    setTyped(true)
    setAnswers(answers.map((a, i) => (i === at ? { ...a, ...some } : a)))
  }
  const save = async () => {
    try {
      const saved = await send<{ answers: KeptAnswer[] }>("PUT", path, {
        file,
        answers,
      })
      setAnswers(saved.answers)
      setTyped(false)
      setProblem("")
    } catch (error) {
      setProblem(messageOf(error))
    }
  }
  return (
    <div className="mt-1 grid grid-cols-[minmax(0,1fr)] gap-2">
      <ol className="grid grid-cols-[minmax(0,1fr)] gap-1">
        {answers.map((a, i) => (
          <Answer key={i} answer={a} onChange={(some) => change(i, some)} />
        ))}
      </ol>
      <Problem>{problem}</Problem>
      {typed && (
        <Button
          type="button"
          size="sm"
          className="justify-self-start"
          onClick={() => void save()}
        >
          Save the answers
        </Button>
      )}
    </div>
  )
}

/** One of them: a line, and its text once it is opened. */
function Answer(props: {
  answer: KeptAnswer
  onChange: (some: Partial<KeptAnswer>) => void
}) {
  const { answer, onChange } = props
  const { gave } = answer
  const text = typeof gave === "string" ? gave : (gave.text ?? "")
  const calls = typeof gave === "string" ? [] : (gave.calls ?? [])
  const Icon = answer.kind === "model" ? SparklesIcon : WrenchIcon
  return (
    <li>
      <Collapsible className="rounded-lg bg-card">
        <div className="flex items-center gap-1 pr-1">
          <CollapsibleTrigger className="flex min-h-8 min-w-0 flex-1 items-center gap-2 px-2.5 text-left text-sm">
            <Icon
              aria-hidden
              className="size-3.5 shrink-0 text-muted-foreground"
            />
            <span className="max-w-[40%] shrink-0 truncate">{answer.name}</span>
            <span
              className={cn(
                "min-w-0 flex-1 truncate text-xs",
                answer.failed ? "text-destructive" : "text-muted-foreground"
              )}
            >
              {text || calls.map((c) => c.name).join(", ")}
            </span>
          </CollapsibleTrigger>
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            disabled={!dock.canEdit}
            aria-pressed={!!answer.failed}
            aria-label={`${answer.name} fails`}
            title={answer.failed ? "It fails. Press to undo" : "Have it fail"}
            className={
              answer.failed ? "text-destructive" : "text-muted-foreground"
            }
            onClick={() => onChange({ failed: !answer.failed })}
          >
            <CircleXIcon />
          </Button>
        </div>
        <CollapsibleContent className="grid grid-cols-[minmax(0,1fr)] gap-1.5 px-2.5 pb-2.5">
          {(answer.after || answer.got) && (
            <p className="line-clamp-3 text-xs wrap-anywhere text-muted-foreground">
              {answer.after || answer.got}
            </p>
          )}
          {calls.map((c, i) => (
            <p key={i} className="font-mono text-xs wrap-anywhere">
              {c.name}({JSON.stringify(c.arguments)})
            </p>
          ))}
          <Textarea
            aria-label={`What ${answer.name} answers`}
            rows={2}
            readOnly={!dock.canEdit}
            className="max-h-60 min-h-0"
            value={text}
            onChange={(e) =>
              onChange({
                gave:
                  typeof gave === "string"
                    ? e.target.value
                    : { ...gave, text: e.target.value },
              })
            }
          />
        </CollapsibleContent>
      </Collapsible>
    </li>
  )
}
