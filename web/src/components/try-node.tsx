// One node of a graph by itself: the state it begins with, filled in by the person or taken from the run that is shown.
import { ChevronRightIcon, PlayIcon, SquareIcon, XIcon } from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { isCut, ValueEditor } from "@/components/value-editor"
import { cancelTask, get, messageOf, newId, of, rpc } from "@/lib/api"
import { dock } from "@/lib/dock"
import type {
  Agent,
  RunState,
  StateField,
  TraceOutline,
  TraceWhole,
  WholeRun,
} from "@/lib/types"
import { useWatched } from "@/lib/watched"

type Begun = {
  run: string
  step: string
  values: Record<string, unknown>
}
type Ended = {
  context: string
  state: RunState
  next: string[]
  unclear: string // why it is not known what comes next
  words: string // its question, or why it did not run
}

const whole = (text: unknown): Record<string, unknown> => {
  try {
    const value = typeof text === "string" ? JSON.parse(text) : null
    return value && typeof value === "object" && !Array.isArray(value)
      ? value
      : {}
  } catch {
    return {} // it was too long to be kept whole
  }
}

export function TryNode(props: {
  agent: Agent
  node: string
  takes: StateField[]
  reads: string[] // of those, as far as the code says
  shown: { run: string; step: string } | null // where it ran in the run that is shown
  nameOf: (node: string) => string
  onClose: () => void
}) {
  const { agent, node, takes, reads } = props
  const { runs } = useWatched(dock)
  // What it began with stays the same while other runs are shown, such as the one that this starts.
  const [shown] = useState(props.shown)
  const [begun, setBegun] = useState<Begun | null>(null)
  const [reading, setReading] = useState(shown !== null)
  const [edits, setEdits] = useState<Record<string, { is: unknown } | null>>({})
  const [context, setContext] = useState<string | null>(null) // while it runs
  const [ended, setEnded] = useState<Ended | null>(null)
  const here = useRef(true)
  useEffect(() => {
    here.current = true
    return () => {
      here.current = false
    }
  }, [])

  useEffect(() => {
    if (!shown) return
    let current = true
    const path = of(agent.id, `/runs/${encodeURIComponent(shown.run)}/trace`)
    Promise.all([
      get<TraceOutline>(path),
      get<TraceWhole>(`${path}/${encodeURIComponent(shown.step)}`),
    ])
      .then(
        ([{ run }, step]) =>
          current &&
          setBegun({
            run,
            step: shown.step,
            values: { ...step.state_before, ...whole(step.got) },
          }),
        () => {} // then it begins empty
      )
      .finally(() => current && setReading(false))
    return () => {
      current = false
    }
  }, [agent.id, shown])

  const run = async () => {
    const values = Object.fromEntries(
      takes.flatMap(({ name }) => {
        const edit = edits[name]
        if (edit) return [[name, edit.is]]
        const value = begun?.values[name]
        return value === undefined || isCut(value) ? [] : [[name, value]]
      })
    )
    const { model } = dock.chat(agent.id)
    const contextId = newId()
    setContext(contextId)
    setEnded(null)
    let end: Ended
    try {
      const response = await rpc(agent.id, "SendMessage", {
        message: {
          messageId: newId(),
          contextId,
          role: "ROLE_USER",
          parts: [{ text: `Only ${node}` }],
          metadata: {
            ...(model && { model }),
            only: {
              node,
              state: JSON.stringify(values),
              ...(begun && { from: { run: begun.run, step: begun.step } }),
            },
          },
        },
      })
      const { error } = await response.json()
      if (error) throw new Error(error.message)
      const found = await get<{ runs: WholeRun[] }>(
        of(agent.id, `/conversations/${contextId}`)
      )
      const last = found.runs.at(-1)
      if (!last) throw new Error("It did not start")
      const seconds = (last.ended ?? last.started) - last.started
      if (here.current) dock.pin(agent.id, last, seconds, node)
      const { next, unclear } = whole(last.output)
      end = {
        context: contextId,
        state: last.status as RunState,
        next: Array.isArray(next) ? next : [],
        unclear: typeof unclear === "string" ? unclear : "",
        words:
          last.status === "input_required" ||
          (last.status === "failed" &&
            !last.steps.some((s) => s.state === "failed"))
            ? (last.output ?? "")
            : "",
      }
    } catch (error) {
      end = {
        context: contextId,
        state: "failed",
        next: [],
        unclear: "",
        words: messageOf(error),
      }
    }
    if (!here.current) return
    setContext(null)
    setEnded(end)
  }
  const task = runs.find((r) => r.context === context)?.task

  const first = takes.filter((f) => reads.includes(f.name))
  const rest = takes.filter((f) => !reads.includes(f.name))
  const field = ({ name, type }: StateField) => {
    const value = begun?.values[name]
    const cut = value !== undefined && isCut(value)
    const none =
      type === "messages"
        ? [{ type: "human", content: "" }]
        : /^str\b/.test(type)
          ? ""
          : undefined
    return (
      <div key={name} className="grid gap-1">
        <div className="flex items-baseline gap-2 text-xs">
          <span className="font-mono">{name}</span>
          {type !== name && (
            <span className="min-w-0 truncate text-muted-foreground">
              {type}
            </span>
          )}
        </div>
        <ValueEditor
          label={name}
          type={type}
          placeholder={
            begun && (cut || !Object.keys(begun.values).length)
              ? "As it was"
              : undefined
          }
          value={edits[name]?.is ?? (cut ? none : (value ?? none))}
          onChange={(one) => setEdits((all) => ({ ...all, [name]: one }))}
        />
      </div>
    )
  }
  return (
    <section
      aria-label="Try this node alone"
      className="grid grid-cols-[minmax(0,1fr)] gap-3 rounded-lg bg-muted/50 p-3"
    >
      <div className="flex items-center gap-2">
        <h4 className="flex-1 text-sm font-medium">Try alone</h4>
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label="Close the try"
          title="Close"
          onClick={props.onClose}
        >
          <XIcon />
        </Button>
      </div>
      {!reading && (first.length ? first : rest).map(field)}
      {!reading && first.length > 0 && rest.length > 0 && (
        <Collapsible>
          <CollapsibleTrigger className="group/more flex min-h-6 items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
            <ChevronRightIcon className="size-3.5 transition-transform group-data-panel-open/more:rotate-90" />
            {rest.length === 1
              ? "1 other field"
              : `${rest.length} other fields`}
          </CollapsibleTrigger>
          <CollapsibleContent className="grid grid-cols-[minmax(0,1fr)] gap-3 pt-2">
            {rest.map(field)}
          </CollapsibleContent>
        </Collapsible>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {context ? (
          <Button
            size="sm"
            variant="destructive"
            disabled={!task}
            onClick={() => void cancelTask(agent.id, task!).catch(() => {})}
          >
            <SquareIcon /> Stop
          </Button>
        ) : (
          <Button
            size="sm"
            disabled={reading || Object.values(edits).includes(null)}
            title="Only this node. Its model and tools are the real ones"
            onClick={() => void run()}
          >
            <PlayIcon /> Run
          </Button>
        )}
        {ended && ended.next.length > 0 && (
          <span className="text-sm text-muted-foreground">
            Next would be {ended.next.map(props.nameOf).join(", ")}
          </span>
        )}
      </div>
      {ended?.unclear && (
        <p className="text-sm wrap-anywhere text-muted-foreground">
          What comes next could not be chosen: {ended.unclear}
        </p>
      )}
      {ended?.words &&
        (ended.state === "failed" ? (
          <p className="text-sm wrap-anywhere text-destructive">
            {ended.words}
          </p>
        ) : (
          <div className="grid justify-items-start gap-2">
            <p className="text-sm wrap-anywhere whitespace-pre-wrap">
              {ended.words}
            </p>
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                dock.resume(agent.id, ended.context)
                setEnded(null)
              }}
            >
              Answer in chat
            </Button>
          </div>
        ))}
    </section>
  )
}
