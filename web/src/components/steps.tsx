// What an agent did, step by step, with the changes to files and the output of commands.
import { useState } from "react"

import { Reply } from "@/components/markdown"
import { State, StateIcon } from "@/components/state"
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceDescription,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from "@/components/ui/trace"
import { duration } from "@/lib/format"
import type { Change, PlanEntry, Step } from "@/lib/types"
import { cn } from "@/lib/utils"

const lineColor = (line: string) =>
  line.startsWith("@@")
    ? "text-muted-foreground"
    : { "+": "bg-ok/12 text-ok", "-": "bg-bad-wash text-destructive" }[line[0]]

function Counts({ added, removed }: { added: number; removed: number }) {
  return (
    <span className="flex gap-1.5 font-mono text-xs">
      {added > 0 && <span className="text-ok">+{added}</span>}
      {removed > 0 && <span className="text-destructive">−{removed}</span>}
    </span>
  )
}

export function Diff({ change }: { change: Change }) {
  const words =
    change.text === null
      ? "Too large to show"
      : change.text === ""
        ? change.new
          ? "An empty file"
          : "Only spaces at the end or line endings change"
        : null
  return (
    <div className="overflow-hidden rounded-md bg-well text-foreground">
      <div className="flex items-center gap-2 border-b bg-muted px-2 py-1">
        <span className="min-w-0 truncate font-mono text-xs">
          {change.path}
        </span>
        {change.new && (
          <span className="text-xs text-muted-foreground">new</span>
        )}
        <Counts {...change} />
      </div>
      {words ? (
        <p className="px-2 py-1 text-xs text-muted-foreground">{words}</p>
      ) : (
        <pre
          tabIndex={0}
          aria-label={`Change of ${change.path}`}
          className="max-h-80 overflow-auto py-1 text-xs leading-5"
        >
          <code className="block w-max min-w-full">
            {change.text!.split("\n").map((line, i) => (
              <span key={i} className={cn("block px-2", lineColor(line))}>
                {line || " "}
              </span>
            ))}
          </code>
        </pre>
      )}
      {change.cut ? <Cut>{change.cut} more lines are not shown</Cut> : null}
    </div>
  )
}

const Cut = ({ children }: { children: React.ReactNode }) => (
  <p className="px-2 py-1 text-xs text-muted-foreground">{children}</p>
)

/** "research: Paris, food": the name, and what tells it from others at the same time. */
/** Without the folder that a command goes to first, which is always the same one. */
const short = (name: string) =>
  name.replace(/^cd\s+("[^"]*"|'[^']*'|[^\s;&|]+)\s*(&&|;|\n)\s*(?=\S)/, "")
const fullName = (s: Step) =>
  s.about ? `${s.name}: ${s.about}` : short(s.name)

/** The tries before the last one. Why the last one failed is the error of the run. */
const earlier = (step: Step) =>
  (step.tries ?? []).slice(0, step.state === "failed" ? -1 : undefined)

export const Tries = ({ step }: { step: Step }) =>
  earlier(step).length ? (
    <ol className="grid gap-1 text-xs">
      {earlier(step).map((words, i) => (
        <li key={i} className="wrap-anywhere text-muted-foreground">
          Try {i + 1} failed: {words}
        </li>
      ))}
    </ol>
  ) : null

export function Changes({ step }: { step?: Step }) {
  const { changes = [], more } = step?.work ?? {}
  return (
    <>
      {changes.map((change, i) => (
        <Diff key={i} change={change} />
      ))}
      {more ? <Cut>{more} more files are not shown</Cut> : null}
    </>
  )
}

export const Block = ({ children }: { children: string }) => (
  <pre
    tabIndex={0}
    className="max-h-60 overflow-auto rounded-md bg-muted p-2 text-xs whitespace-pre-wrap text-foreground"
  >
    {children}
  </pre>
)

const Kept = (props: { title: string; children: string }) => (
  <div className="grid gap-1">
    <span className="text-xs text-muted-foreground">{props.title}</span>
    <Block>{props.children}</Block>
  </div>
)

/** The steps of a subagent, which are inside the step that began it. */
const INSIDE = "tool:inside"
export const isInside = (s: Step) => s.path === INSIDE

function StepRow(props: { step: Step; name: string; all: Step[] }) {
  const { step, name, all } = props
  const { work } = step
  const inside = all.filter((s) => isInside(s) && s.parent === step.id)
  const subagent = inside.length > 0 || work?.said !== undefined
  // It is open while the subagent works, unless a person closes it.
  const [open, setOpen] = useState<boolean | null>(null)
  // A long one is cut off in the line, so it can be opened.
  const command =
    work?.command && (work.command !== step.name || work.command.length > 40)
  const line = (
    <TraceLine
      status={
        step.state === "running"
          ? "running"
          : step.state === "failed"
            ? "error"
            : undefined
      }
    >
      <TraceIcon>
        <StateIcon key={step.state} state={step.state} pops />
      </TraceIcon>
      <TraceTitle className={cn(work?.command && "font-mono text-xs")}>
        {name}
      </TraceTitle>
      {step.state === "refused" && <State state="refused" />}
      {subagent && (
        <TraceDescription className="text-xs">
          subagent
          {inside.length > 0 &&
            ` · ${inside.length} ${inside.length === 1 ? "step" : "steps"}`}
        </TraceDescription>
      )}
      {step.seconds !== undefined && (
        <TraceDescription className="text-xs">
          {duration(step.seconds)}
        </TraceDescription>
      )}
      {earlier(step).length > 0 && (
        <TraceDescription className="text-xs text-warn">
          try {earlier(step).length + 1}
        </TraceDescription>
      )}
    </TraceLine>
  )
  if (
    !subagent &&
    !command &&
    !work?.output &&
    !work?.changes?.length &&
    !work?.more &&
    !step.got &&
    !step.gave &&
    !earlier(step).length
  )
    return <div>{line}</div>
  return (
    <TraceCollapsible
      open={open ?? (subagent && step.state === "running")}
      onOpenChange={setOpen}
    >
      <TraceCollapsibleTrigger>{line}</TraceCollapsibleTrigger>
      <TraceCollapsibleContent className="grid grid-cols-[minmax(0,1fr)] gap-2">
        <Tries step={step} />
        {step.got && <Kept title="In">{step.got}</Kept>}
        {step.gave && <Kept title="Out">{step.gave}</Kept>}
        {command && <Block>{work.command!}</Block>}
        <Changes step={step} />
        {inside.length > 0 && <Steps steps={inside} all={all} />}
        {/* What it said last is mostly what it gives back. */}
        {work?.said && (
          <div className="max-h-80 overflow-y-auto text-sm">
            <Reply text={work.said} />
          </div>
        )}
        {work?.output && !(subagent && work.said?.includes(work.output)) && (
          <Block>{work.output}</Block>
        )}
        {work?.output_cut && <Cut>The rest of the output is not shown</Cut>}
      </TraceCollapsibleContent>
    </TraceCollapsible>
  )
}

/** `all`: with those of subagents, which show inside of theirs. */
export function Steps(props: { steps: Step[]; all?: Step[] }) {
  const all = props.all ?? props.steps
  const known = new Set(all.map((s) => s.id))
  const steps = props.all
    ? props.steps
    : all.filter((s) => !isInside(s) || !known.has(s.parent ?? ""))
  // Steps with one name that ran at the same time get a number, to tell them apart.
  const names = new Map<string, number>()
  for (const s of steps) names.set(s.name, (names.get(s.name) ?? 0) + 1)
  const count = new Map<string, number>()
  return (
    <Trace className="gap-1.5" aria-label="Steps">
      {steps.map((s) => {
        const number = (count.get(s.name) ?? 0) + 1
        count.set(s.name, number)
        const many = names.get(s.name)! > 1 && !s.work && !s.about
        return (
          <StepRow
            key={s.id}
            step={s}
            all={all}
            name={many ? `${s.name} ${number}` : fullName(s)}
          />
        )
      })}
    </Trace>
  )
}

export function Plan({ entries }: { entries: PlanEntry[] }) {
  return (
    <ol className="grid gap-1 text-sm" aria-label="Plan">
      {entries.map((e, i) => (
        <li key={i} className="flex items-start gap-2">
          <span className="mt-1 size-3.5 shrink-0">
            {e.state === "running" || e.state === "done" ? (
              <StateIcon state={e.state} />
            ) : (
              <span className="block size-3.5 rounded-full border" />
            )}
          </span>
          <span className={cn(e.state === "done" && "text-muted-foreground")}>
            {e.text}
            <span className="sr-only">
              {{ running: " (now)", done: " (done)" }[e.state] ?? ""}
            </span>
          </span>
        </li>
      ))}
    </ol>
  )
}

/** The files that steps changed, each with all its changes. Only what was really done counts. */
export function ChangedFiles({ steps }: { steps: Step[] }) {
  const files = new Map<string, Change[]>()
  for (const s of steps) {
    if (s.state !== "done") continue
    for (const c of s.work?.changes ?? [])
      files.set(c.path, [...(files.get(c.path) ?? []), c])
  }
  if (!files.size) return null
  const sum = (list: Change[], key: "added" | "removed") =>
    list.reduce((total, c) => total + c[key], 0)
  return (
    <section className="grid gap-2">
      <h3 className="text-sm font-semibold">Changed files</h3>
      {[...files].map(([path, list]) => (
        <TraceCollapsible key={path}>
          <TraceCollapsibleTrigger>
            <TraceLine>
              <TraceTitle className="font-mono text-xs">{path}</TraceTitle>
              {list[0].new && <TraceDescription>new</TraceDescription>}
              <Counts
                added={sum(list, "added")}
                removed={sum(list, "removed")}
              />
            </TraceLine>
          </TraceCollapsibleTrigger>
          <TraceCollapsibleContent className="grid gap-2">
            {list.map((change, i) => (
              <Diff key={i} change={change} />
            ))}
          </TraceCollapsibleContent>
        </TraceCollapsible>
      ))}
    </section>
  )
}
