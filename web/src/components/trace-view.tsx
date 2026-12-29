// One run: its steps with the calls of models and tools in them, and what went in and out of the one that is chosen.
import {
  ArrowLeftIcon,
  BotIcon,
  BoxIcon,
  ChartNoAxesGanttIcon,
  CheckIcon,
  ChevronRightIcon,
  CopyIcon,
  ListTreeIcon,
  PencilIcon,
  PlayIcon,
  RotateCcwIcon,
  SparklesIcon,
  WorkflowIcon,
  WrenchIcon,
} from "lucide-react"
import { useEffect, useMemo, useState } from "react"

import { Files, Written } from "@/components/attachments"
import { Reply } from "@/components/markdown"
import { ObjectText } from "@/components/object-form"
import { State, StateIcon } from "@/components/state"
import { Block, ChangedFiles, Changes, Tries } from "@/components/steps"
import { Button } from "@/components/ui/button"
import { isCut, ValueEditor } from "@/components/value-editor"
import { get, messageOf, of } from "@/lib/api"
import { clock, duration, money, short, tokens, useNow } from "@/lib/format"
import { isChoice } from "@/lib/progress"
import { linkTo } from "@/lib/route"
import type { FoundWhole } from "@/lib/runs"
import type {
  Agent,
  RunFile,
  Step,
  TraceItem,
  TraceMessage,
  StateAfter,
  TraceOutline,
  TraceSide,
  TraceWhole,
  Usage,
} from "@/lib/types"
import { cn } from "@/lib/utils"

const traceOf = (agent: string, run: string, item?: string) =>
  of(
    agent,
    `/runs/${encodeURIComponent(run)}/trace${item ? `/${encodeURIComponent(item)}` : ""}`
  )

type Edits = Record<string, { is: unknown } | null>
type Placed = { item: TraceItem; depth: number; holds: boolean }

/** Each with those inside it below it, but not below a folded one. */
function inOrder(items: TraceItem[], folded: Set<string>) {
  const ids = new Set(items.map((s) => s.id))
  const inside = new Map<string, TraceItem[]>()
  for (const s of items) {
    const above = s.parent && ids.has(s.parent) ? s.parent : ""
    inside.set(above, [...(inside.get(above) ?? []), s])
  }
  const all: Placed[] = []
  const put = (above: string, depth: number) => {
    for (const item of inside.get(above) ?? []) {
      all.push({ item, depth, holds: inside.has(item.id) })
      if (!folded.has(item.id)) put(item.id, depth + 1)
    }
  }
  put("", 1)
  return all
}

/** What it is, as an icon in a colour of its own. */
const LOOKS = {
  run: [WorkflowIcon, "hue-5"],
  agent: [BotIcon, "hue-0"],
  step: [BoxIcon, "hue-2"],
  model: [SparklesIcon, "hue-1"],
  tool: [WrenchIcon, "hue-3"],
} as const
type Look = keyof typeof LOOKS

/** Frameworks tell of the tools of an agent as steps, on a path of their own. */
const lookOf = (item: TraceItem, models: Set<string | undefined>): Look =>
  item.kind !== "step"
    ? item.kind
    : item.path?.endsWith(" tools")
      ? "tool"
      : models.has(item.id)
        ? "agent"
        : "step"

function Tile({ look, small }: { look: Look; small?: boolean }) {
  const [Icon, hue] = LOOKS[look]
  return (
    <span
      aria-hidden
      className={cn(
        "grid shrink-0 place-items-center rounded-md",
        small ? "size-5 [&_svg]:size-3" : "size-6 [&_svg]:size-3.5",
        hue
      )}
    >
      <Icon />
    </span>
  )
}

export function TraceView(props: {
  agent: Agent
  run: FoundWhole
  tick: number // asked again when it changes
  state: string
  steps: Step[]
  files: (RunFile & { run: string })[]
  onGraph?: (path: string) => void
  onAgain?: (step: Step) => void
  /** Goes on after a step, with other values in the state. */
  onFork?: (step: Step, state: Record<string, unknown>) => void
  held: boolean
}) {
  const { agent, run, tick, state, steps, files } = props
  const [trace, setTrace] = useState<TraceOutline | null>(null)
  const [problem, setProblem] = useState("")
  const [chosen, choose] = useState<string | null>(null) // "" is the run itself
  const [folded, setFolded] = useState<Set<string>>(new Set())
  const [timed, setTimed] = useState(false) // the steps along the time they took
  const [opened, setOpen] = useState<boolean | null>(null) // on a phone: the details, over the list
  useEffect(() => {
    let current = true
    get<TraceOutline>(traceOf(agent.id, run.id)).then(
      (one) => {
        if (!current) return
        setTrace(one)
        setProblem("")
      },
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [agent.id, run.id, tick])
  const items = trace?.items
  const rows = useMemo(() => inOrder(items ?? [], folded), [items, folded])
  const models = useMemo(
    () =>
      new Set(items?.filter((s) => s.kind === "model").map((s) => s.parent)),
    [items]
  )
  const live = run.status === "running"
  const now = useNow(live)
  const end =
    run.ended ??
    (live
      ? now
      : Math.max(
          run.started,
          ...(items ?? []).map((s) => s.started + (s.seconds ?? 0))
        ))
  const took = Math.max(0.001, end - run.started)
  // What went wrong is what a person looks for first.
  const wrong = items?.findLast((s) => s.state === "failed")?.id
  // At a pause that is the state, which the last step left.
  const rest =
    state === "input_required" && run.ask?.paused
      ? steps.findLast((s) => !s.parent && s.state === "done" && !isChoice(s))
          ?.id
      : undefined
  const open = opened ?? rest !== undefined
  const picked = chosen ?? (state === "failed" && wrong ? wrong : (rest ?? ""))
  const item = items?.find((s) => s.id === picked)
  const step = item?.kind === "step" && steps.find((s) => s.id === item.id)
  const fold = (id: string, shut: boolean) =>
    setFolded((all) => {
      const next = new Set(all)
      if (shut) next.add(id)
      else next.delete(id)
      return next
    })
  const pick = (id: string) => {
    choose(id)
    setOpen(true)
  }
  return (
    <div className="relative flex min-h-0 flex-1 border-t">
      <div className="flex min-h-0 w-full shrink-0 flex-col @3xl:w-[44%] @3xl:border-r">
        <div className="flex items-center gap-1 px-3 pt-2 text-xs text-muted-foreground">
          <span className="flex-1">
            {items ? `${items.length} steps and calls` : "Loading…"}
          </span>
          {[
            { on: false, label: "Steps", Icon: ListTreeIcon },
            { on: true, label: "Timeline", Icon: ChartNoAxesGanttIcon },
          ].map(({ on, label, Icon }) => (
            <Button
              key={label}
              variant={timed === on ? "secondary" : "ghost"}
              size="icon-sm"
              aria-label={label}
              title={label}
              aria-pressed={timed === on}
              onClick={() => setTimed(on)}
            >
              <Icon />
            </Button>
          ))}
        </div>
        <ol
          aria-label="Steps"
          className="min-h-0 flex-1 overflow-y-auto p-2 text-sm"
          onKeyDown={(e) => {
            const id = (document.activeElement as HTMLElement).dataset.id
            const holds = rows.find((r) => r.item.id === id)?.holds
            if (holds && (e.key === "ArrowLeft" || e.key === "ArrowRight"))
              return fold(id!, e.key === "ArrowLeft")
            const way = { ArrowDown: 1, ArrowUp: -1 }[e.key]
            if (!way) return
            e.preventDefault()
            const all = [
              ...e.currentTarget.querySelectorAll<HTMLElement>("[data-id]"),
            ]
            const next =
              all[all.findIndex((one) => one.dataset.id === id) + way]
            next?.focus()
            if (next) choose(next.dataset.id ?? "")
          }}
        >
          <Row
            id=""
            name={agent.name}
            look="run"
            state={state}
            depth={0}
            start={0}
            share={1}
            seconds={took}
            usage={run.usage ?? undefined}
            timed={timed}
            picked={!item}
            onPick={pick}
          />
          {rows.map(({ item: one, depth, holds }) => {
            const seconds =
              one.seconds ?? (live ? now - one.started : undefined)
            return (
              <Row
                key={one.id}
                id={one.id}
                name={one.name}
                about={one.about}
                look={lookOf(one, models)}
                state={one.state}
                depth={depth}
                start={(one.started - run.started) / took}
                share={(seconds ?? 0) / took}
                seconds={seconds}
                usage={one.usage}
                timed={timed}
                picked={one.id === picked}
                onPick={pick}
                folded={holds ? folded.has(one.id) : undefined}
                onFold={() => fold(one.id, !folded.has(one.id))}
              />
            )
          })}
          {problem && <li className="p-2 text-destructive">{problem}</li>}
        </ol>
      </div>
      <div
        className={cn(
          "min-h-0 min-w-0 flex-1 overflow-y-auto bg-card p-4 @max-3xl:absolute @max-3xl:inset-0 @max-3xl:z-20",
          open ? "@max-3xl:from-right" : "@max-3xl:hidden"
        )}
      >
        <Button
          variant="ghost"
          size="sm"
          className="mb-2 -ml-2 @3xl:hidden"
          onClick={() => setOpen(false)}
        >
          <ArrowLeftIcon /> Steps
        </Button>
        {item ? (
          <Item
            key={item.id}
            agent={agent.id}
            run={run.id}
            item={item}
            look={lookOf(item, models)}
            held={props.held}
            onFork={
              props.onFork &&
              step &&
              (step.again ?? !step.parent) &&
              step.state === "done"
                ? (changes) => props.onFork!(step, changes)
                : undefined
            }
            actions={
              step && (
                <>
                  {props.onGraph && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => props.onGraph!(step.path)}
                    >
                      Show on graph
                    </Button>
                  )}
                  {props.onAgain && (step.again ?? !step.parent) && (
                    <Button
                      variant="outline"
                      size="sm"
                      title="Runs from this step, in a new conversation"
                      disabled={props.held}
                      onClick={() => props.onAgain!(step)}
                    >
                      <RotateCcwIcon /> Run again from here
                    </Button>
                  )}
                </>
              )
            }
          />
        ) : (
          <Whole
            agent={agent}
            run={run}
            state={state}
            took={took}
            files={files}
            steps={steps}
            tick={trace?.state ? tick : null}
          />
        )}
      </div>
    </div>
  )
}

const BARS: Record<Look, string> = {
  run: "bg-muted-foreground/50",
  agent: "bg-[light-dark(#6f8ff0,#5f82ea)]",
  step: "bg-[light-dark(#3fa79c,#3f9f96)]",
  model: "bg-[light-dark(#a56be0,#a274dc)]",
  tool: "bg-[light-dark(#d58a3c,#cf8b46)]",
}

function Row(props: {
  id: string
  name: string
  about?: string
  look: Look
  state: string
  depth: number
  start: number
  share: number
  seconds?: number
  usage?: Usage
  timed: boolean
  picked: boolean
  onPick: (id: string) => void
  folded?: boolean // not set when nothing is inside
  onFold?: () => void
}) {
  const { id, name, about, look, state, picked, timed, usage, folded } = props
  const depth = Math.min(props.depth, 8)
  const start = Math.min(Math.max(0, props.start), 0.98)
  const percent = (n: number) => `${Math.min(100, Math.max(0, n * 100))}%`
  const failed = state === "failed"
  const time = props.seconds === undefined ? "–" : duration(props.seconds)
  return (
    <li
      className={cn(
        "relative flex items-stretch rounded-md hover:bg-muted",
        picked && "bg-accent text-accent-foreground hover:bg-accent"
      )}
    >
      {Array.from({ length: depth }, (_, i) => (
        <span
          key={i}
          aria-hidden
          className="ml-[1.1rem] w-0.5 shrink-0 bg-muted-foreground/20"
        />
      ))}
      {folded !== undefined && (
        <button
          type="button"
          tabIndex={-1}
          aria-label={folded ? `Unfold ${name}` : `Fold ${name}`}
          className="absolute inset-y-0 grid w-5 place-items-center text-muted-foreground hover:text-foreground"
          style={{ left: `${depth * 1.225}rem` }}
          onClick={props.onFold}
        >
          <ChevronRightIcon
            aria-hidden
            className={cn(
              "size-3.5 transition-transform",
              !folded && "rotate-90"
            )}
          />
        </button>
      )}
      <button
        type="button"
        data-id={id}
        aria-current={picked || undefined}
        className={cn(
          "flex min-h-9 min-w-0 flex-1 items-center gap-2 rounded-md py-1 pr-2 text-left @max-3xl:min-h-11",
          depth ? "pl-5.5" : "pl-1.5",
          timed && "pr-[calc(50%+0.5rem)]"
        )}
        title={[name, about].filter(Boolean).join(" · ")}
        onClick={() => props.onPick(id)}
      >
        <Tile look={look} />
        <span className={"min-w-0 flex-1"}>
          <span
            className={cn(
              "block truncate",
              look === "agent" || look === "run" ? "font-medium" : "",
              failed && "text-destructive"
            )}
          >
            {name}
          </span>
          {about && !timed && (
            <span className="block truncate text-xs text-muted-foreground">
              {about}
            </span>
          )}
        </span>
        {state !== "done" && state !== "completed" && (
          <StateIcon state={state} />
        )}
        {!timed && usage && (
          <span className="shrink-0 rounded-full bg-muted px-1.5 py-0.5 text-xs text-muted-foreground tabular-nums">
            {short.format(usage.input_tokens + usage.output_tokens)} tokens
          </span>
        )}
        {timed ? (
          <>
            <span
              aria-hidden
              className="absolute inset-y-2 right-20 left-1/2 rounded-sm bg-muted-foreground/8"
            >
              <span
                className={cn(
                  "absolute inset-y-0 min-w-1 rounded-sm",
                  failed ? "bg-destructive" : BARS[look],
                  state === "running" &&
                    "animate-pulse motion-reduce:animate-none"
                )}
                style={{
                  left: percent(start),
                  width: percent(Math.min(props.share, 1 - start)),
                }}
              />
            </span>
            <span className="absolute right-2 text-xs text-muted-foreground tabular-nums">
              {time}
            </span>
          </>
        ) : (
          <span className="w-17 shrink-0 text-right text-xs whitespace-nowrap text-muted-foreground tabular-nums">
            {time}
          </span>
        )}
      </button>
    </li>
  )
}

/** Numbers with what they are, side by side. */
function Facts(props: { all: [string, React.ReactNode][] }) {
  return (
    <dl className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
      {props.all.map(
        ([name, value]) =>
          value && (
            <div key={name} className="min-w-0">
              <dt className="text-xs text-muted-foreground">{name}</dt>
              <dd className="wrap-anywhere tabular-nums">{value}</dd>
            </div>
          )
      )}
    </dl>
  )
}

const Head = (props: {
  look: Look
  name: string
  state: string
  children?: React.ReactNode
}) => (
  <header className="flex flex-wrap items-center gap-2">
    <Tile look={props.look} />
    <h4 className="min-w-0 text-base font-semibold wrap-anywhere">
      {props.name}
    </h4>
    <State state={props.state} pill />
    <span className="flex-1" />
    {props.children}
  </header>
)

/** The run itself: the message, what came of it, and the files. */
function Whole(props: {
  agent: Agent
  run: FoundWhole
  state: string
  took: number
  files: (RunFile & { run: string })[]
  steps: Step[]
  tick: number | null // the state is asked for again when it changes; null: there is none
}) {
  const { agent, run, files, tick } = props
  const [end, setEnd] = useState<StateAfter | null>(null)
  useEffect(() => {
    if (tick === null) return
    let current = true
    get<{ state: StateAfter | null }>(
      of(agent.id, `/runs/${encodeURIComponent(run.id)}/state`)
    ).then(
      (one) => current && setEnd(one.state),
      () => {} // the rest is still of use
    )
    return () => {
      current = false
    }
  }, [agent.id, run.id, tick])
  const by = (who: string) => files.filter((f) => f.by === who)
  const asks = run.status === "input_required"
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
      <Head look="run" name={agent.name} state={props.state} />
      <Facts
        all={[
          ["Time", duration(props.took)],
          ["Tokens", run.usage && tokens(run.usage).replace(" tokens", "")],
          ["Cost", run.spent?.cost && money(run.spent.cost)],
          ["Model", run.model],
        ]}
      />
      <Part title="Message" copies={run.kept ? run.message : undefined}>
        {run.kept ? (
          <ObjectText text={run.message}>
            <p className="text-sm wrap-break-word whitespace-pre-wrap">
              {run.message}
            </p>
          </ObjectText>
        ) : (
          <p className="text-sm text-muted-foreground">
            Not kept, as this is an older run
          </p>
        )}
        <Files agent={agent.id} files={by("person")} />
      </Part>
      {(asks || run.status === "completed") && run.output && (
        <Part title={asks ? "Question" : "Reply"} copies={run.output}>
          <div className="text-sm">
            <ObjectText
              text={agent.returns.length || run.origin?.only ? run.output : ""}
            >
              <Reply text={run.output} />
            </ObjectText>
          </div>
        </Part>
      )}
      {by("agent").length > 0 && (
        <Part title="Files it gave">
          <Files agent={agent.id} files={by("agent")} />
        </Part>
      )}
      <Written agent={agent.id} files={by("code")} />
      {end && <StatePart of={end} />}
      <ChangedFiles steps={props.steps} />
    </div>
  )
}

/** One with its texts, asked for again when it has more. */
function useItem(agent: string, run: string, id: string, version: string) {
  const [found, setFound] = useState<TraceWhole | null>(null)
  const [problem, setProblem] = useState("")
  useEffect(() => {
    let current = true
    get<TraceWhole>(traceOf(agent, run, id)).then(
      (one) => current && setFound(one),
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [agent, run, id, version])
  return { found, problem }
}

function Item(props: {
  agent: string
  run: string
  item: TraceItem & { has: string[] }
  look: Look
  actions: React.ReactNode
  held: boolean
  onFork?: (state: Record<string, unknown>) => void
}) {
  const { item } = props
  const { found, problem } = useItem(
    props.agent,
    props.run,
    item.id,
    `${item.state} ${item.has.join()}`
  )
  const { work } = found ?? {}
  const nothing =
    found && !found.got && !found.gave && !work && !found.tries?.length
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
      <Head look={props.look} name={item.name} state={item.state}>
        {props.actions}
      </Head>
      {item.about && (
        <p className="text-sm wrap-anywhere text-muted-foreground">
          {item.about}
        </p>
      )}
      <Facts
        all={[
          ["Time", item.seconds !== undefined && duration(item.seconds)],
          ["Began", clock(item.started)],
          ["Tokens", item.usage && tokens(item.usage).replace(" tokens", "")],
          ["Cost", item.cost && money(item.cost)],
        ]}
      />
      {problem && <p className="text-sm text-destructive">{problem}</p>}
      {found && <Tries step={found as Step} />}
      <InOut
        got={found?.got}
        gave={found?.gave}
        failed={item.state === "failed"}
      />
      {found?.state_after && (
        <StatePart
          of={found.state_after}
          held={props.held}
          onFork={props.onFork}
        />
      )}
      {work?.command && (
        <Part title="Command" copies={work.command}>
          <Block>{work.command}</Block>
        </Part>
      )}
      {work && <Changes step={found as Step} />}
      {work?.output && (
        <Part title="Output" copies={work.output}>
          <Block>{work.output}</Block>
        </Part>
      )}
      {nothing && item.state !== "running" && (
        <p className="text-sm text-muted-foreground">Nothing was kept of it</p>
      )}
    </div>
  )
}

function InOut(props: { got?: TraceSide; gave?: TraceSide; failed?: boolean }) {
  const { got, gave, failed } = props
  return (
    <>
      {got && (
        <Part title="Input" copies={copyOf(got)} raw={rawOf(got)}>
          <Side of={got} />
        </Part>
      )}
      {gave && (
        <Part
          title={failed && typeof gave === "string" ? "Error" : "Output"}
          copies={copyOf(gave)}
          raw={rawOf(gave)}
        >
          <Side of={gave} />
        </Part>
      )}
    </>
  )
}

/** What went in and out of a step, for the panel of the graph. */
export function StepInOut(props: { agent: string; run: string; step: string }) {
  const { agent, run, step } = props
  const { found } = useItem(agent, run, step, "")
  const [outline, setOutline] = useState<TraceOutline | null>(null)
  useEffect(() => {
    let current = true
    get<TraceOutline>(traceOf(agent, run)).then(
      (one) => current && setOutline(one),
      () => {} // the graph is still of use
    )
    return () => {
      current = false
    }
  }, [agent, run])
  if (!found?.got && !found?.gave) return null
  return (
    <div className="mt-1 grid grid-cols-[minmax(0,1fr)] gap-3">
      <InOut got={found.got} gave={found.gave} />
      {found.state_after && <StatePart of={found.state_after} />}
      {outline && (
        <a
          className="text-xs text-primary hover:underline"
          href={linkTo(agent, "runs", outline.run)}
        >
          All steps of this run
        </a>
      )}
    </div>
  )
}

const copyOf = (side: TraceSide) =>
  typeof side === "string" ? side : JSON.stringify(side, null, 2)

/** The same as it was sent, when it is shown in another way. */
const rawOf = (side: TraceSide) => {
  if (typeof side !== "string") return copyOf(side)
  const value = parsed(side)
  return value === undefined ? undefined : JSON.stringify(value, null, 2)
}

function Side({ of: side }: { of: TraceSide }) {
  if (typeof side !== "string") return <Messages all={side} />
  const value = parsed(side)
  return value === undefined ? <Long text={side} /> : <Data value={value} />
}

const ROLES: Record<string, [string, string]> = {
  system: ["Instructions", "hue-2"],
  developer: ["Instructions", "hue-2"],
  user: ["User", "hue-0"],
  assistant: ["Model", "hue-1"],
  tool: ["Tool result", "hue-3"],
}

const Messages = (props: { all: TraceMessage[] }) => (
  <ol className="grid grid-cols-[minmax(0,1fr)] gap-4">
    {props.all.map((one, i) => (
      <Message key={i} message={one} />
    ))}
  </ol>
)

const LANGCHAIN: Record<string, string> = { human: "user", ai: "assistant" }

/** The messages in the state of a graph, or in what a function was given. */
function messagesIn(value: object): TraceMessage[] | null {
  if (!Array.isArray(value) || !value.length) return null
  const found = value.map((one): TraceMessage | null => {
    const role = one?.role ?? one?.type
    if (typeof role !== "string" || typeof one.content !== "string") return null
    const calls = Array.isArray(one.tool_calls) ? one.tool_calls : []
    return {
      role: LANGCHAIN[role] ?? role,
      text: one.content,
      name: typeof one.name === "string" ? one.name : undefined,
      calls: calls.map((c: Record<string, unknown>) => ({
        name: String(c.name ?? "tool"),
        arguments: c.args ?? c.function,
      })),
    }
  })
  return found.every((one) => one !== null) ? found : null
}

function Message({ message }: { message: TraceMessage }) {
  const { role, text, name, calls, skipped } = message
  if (skipped)
    return (
      <li className="text-center text-xs text-muted-foreground">
        {skipped} more messages were not kept
      </li>
    )
  return (
    <li className="grid grid-cols-[minmax(0,1fr)] justify-items-start gap-1.5">
      <span className="flex max-w-full items-center gap-2 text-xs">
        <span
          className={cn(
            "rounded-md px-1.5 py-0.5 font-medium",
            ROLES[role]?.[1] ?? "bg-muted text-muted-foreground"
          )}
        >
          {ROLES[role]?.[0] ?? role}
        </span>
        {name && <span className="truncate font-mono">{name}</span>}
      </span>
      {text && <Long text={text} />}
      {calls?.map((call, i) => (
        <div
          key={i}
          className="grid w-full grid-cols-[minmax(0,1fr)] gap-2 rounded-md bg-muted p-2 text-sm"
        >
          <span className="flex items-center gap-2 font-mono text-xs font-medium">
            <Tile look="tool" small />
            {call.name}
          </span>
          <Data value={call.arguments} />
        </div>
      ))}
    </li>
  )
}

const LONG = 900

/** A text, of which a long one shows only its beginning at first. */
function Long(props: { text: string }) {
  const text = props.text.replace(/^\s*\n|\s+$/g, "")
  const [all, setAll] = useState(false)
  const cut = !all && (text.length > LONG || text.split("\n").length > 16)
  return (
    <div className="w-full">
      <p
        className={cn(
          "text-sm wrap-anywhere whitespace-pre-wrap",
          cut && "line-clamp-[12]"
        )}
      >
        {text}
      </p>
      {cut && (
        <button
          type="button"
          className="mt-1 min-h-6 text-xs text-primary hover:underline"
          onClick={() => setAll(true)}
        >
          Show all
        </button>
      )}
    </div>
  )
}

/** The object or list in a text. Undefined when it is only text. */
function parsed(text: string): unknown {
  if (!/^\s*[[{]/.test(text)) return undefined
  try {
    return JSON.parse(text)
  } catch {
    return undefined
  }
}

/** Data as names with their values, and what is deeper folded. */
function Data(props: {
  value: unknown
  depth?: number
  before?: number // how many of the list are shown elsewhere
}) {
  const { value, depth = 0, before = 0 } = props

  if (value === null || typeof value !== "object") {
    const text = String(value ?? "–")
    return <Long text={text} />
  }
  const talk = messagesIn(value)
  if (talk) return <Messages all={talk} />
  const entries = Object.entries(value)
  if (!entries.length)
    return (
      <span className="text-sm text-muted-foreground">
        {Array.isArray(value) ? "Empty list" : "Empty"}
      </span>
    )
  const list = (
    <dl className="grid grid-cols-[fit-content(9rem)_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm">
      {entries.map(([name, one]) => (
        <div key={name} className="contents">
          <dt className="wrap-anywhere text-muted-foreground">
            {Array.isArray(value) ? before + Number(name) + 1 : name}
          </dt>
          <dd className="min-w-0">
            <Data value={one} depth={depth + 1} />
          </dd>
        </div>
      ))}
    </dl>
  )
  if (depth < 2) return list
  return (
    <details>
      <summary className="cursor-pointer text-sm text-muted-foreground">
        {entries.length} {Array.isArray(value) ? "in a list" : "fields"}
      </summary>
      {list}
    </details>
  )
}

/** The state after a step: what the step changed first, the rest folded. At the end of a run all of it. */
function StatePart(props: {
  of: StateAfter
  held?: boolean
  onFork?: (state: Record<string, unknown>) => void
}) {
  const { values, changed, cut } = props.of
  // What a person changes: a value, or nothing while what is typed is none.
  const [edits, setEdits] = useState<Edits | null>(null)
  const names = Object.keys(values)
  const news = names.filter((name) => name in changed)
  const rest = names.filter((name) => !(name in changed))
  const json = JSON.stringify(values, null, 2)
  const after = news.length > 0
  return (
    <Part
      title="State"
      copies={edits ? undefined : json}
      raw={edits ? undefined : json}
      extra={
        props.onFork &&
        !cut &&
        !edits && (
          <Button
            variant="ghost"
            size="xs"
            title="Change it, and go on from here"
            onClick={() => setEdits({})}
          >
            <PencilIcon /> Edit
          </Button>
        )
      }
    >
      <div className="grid grid-cols-[minmax(0,1fr)] gap-1.5">
        {news.map((name) => (
          <StateField
            key={name}
            name={name}
            value={values[name]}
            added={changed[name]}
            isNew
            edits={edits}
            onEdit={setEdits}
          />
        ))}
        {rest.map((name) => (
          <StateField
            key={name}
            name={name}
            value={values[name]}
            isOpen={!after && rest.length < 4}
            edits={edits}
            onEdit={setEdits}
          />
        ))}
        {cut && (
          <p className="text-xs text-muted-foreground">
            It became too large, so the rest was not kept
          </p>
        )}
        {edits && (
          <div className="flex items-center gap-2 pt-1.5">
            <Button
              size="sm"
              disabled={
                props.held ||
                !Object.keys(edits).length ||
                Object.values(edits).includes(null)
              }
              title="In a new conversation. This run stays as it is"
              onClick={() =>
                props.onFork!(
                  Object.fromEntries(
                    Object.entries(edits).map(([name, one]) => [name, one!.is])
                  )
                )
              }
            >
              <PlayIcon /> Continue from here
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setEdits(null)}>
              Cancel
            </Button>
          </div>
        )}
      </div>
    </Part>
  )
}

/** One field. Of a list that grew, what came last is seen and the rest is folded. */
function StateField(props: {
  name: string
  value: unknown
  added?: number | null
  isNew?: boolean
  isOpen?: boolean
  edits: Edits | null
  onEdit: (edits: Edits) => void
}) {
  const { name, value, added, isNew, edits } = props
  const edited = edits && name in edits
  const [open, setOpen] = useState(isNew || props.isOpen || false)
  const list = Array.isArray(value) ? value : null
  const earlier = added && list ? list.length - added : 0
  const size = list
    ? `${list.length}`
    : typeof value === "string"
      ? value.replace(/\s+/g, " ").slice(0, 120)
      : value === null || typeof value !== "object"
        ? String(value ?? "–")
        : `${Object.keys(value).length} fields`
  return (
    <div className="min-w-0 rounded-md bg-card">
      <button
        type="button"
        aria-expanded={open}
        className="flex min-h-8 w-full items-center gap-2 px-2 text-left text-sm @max-3xl:min-h-11"
        onClick={() => setOpen(!open)}
      >
        <ChevronRightIcon
          aria-hidden
          className={cn(
            "size-3.5 shrink-0 text-muted-foreground transition-transform",
            open && "rotate-90"
          )}
        />
        <span className="shrink-0 font-mono text-xs">{name}</span>
        {!open && (
          <span className="min-w-0 truncate text-xs text-muted-foreground">
            {size}
          </span>
        )}
        <span className="flex-1" />
        {edited && (
          <span className="shrink-0 text-xs text-primary">Edited</span>
        )}
        {isNew && !edits && (
          <span className="shrink-0 text-xs text-ok tabular-nums">
            {added ? `+${added}` : "Changed"}
          </span>
        )}
      </button>
      {open && edits && (
        <div className="px-2 pb-2 pl-7.5">
          {isCut(value) ? (
            <p className="text-xs text-muted-foreground">
              Too long to be kept whole, so it cannot be changed here
            </p>
          ) : (
            <ValueEditor
              label={name}
              value={edited ? (edits[name]?.is ?? value) : value}
              onChange={(one) => props.onEdit({ ...edits, [name]: one })}
            />
          )}
        </div>
      )}
      {open && !edits && (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-2 px-2 pb-2 pl-7.5">
          {earlier > 0 && (
            <details>
              <summary className="cursor-pointer text-xs text-muted-foreground">
                {earlier} earlier
              </summary>
              <div className="pt-2">
                <Data value={list!.slice(0, earlier)} depth={1} />
              </div>
            </details>
          )}
          <Data
            value={earlier > 0 ? list!.slice(earlier) : value}
            depth={1}
            before={Math.max(0, earlier)}
          />
        </div>
      )}
    </div>
  )
}

/** One side of a step, which can be folded, and shown as it was sent. */
function Part(props: {
  title: string
  copies?: string
  raw?: string
  extra?: React.ReactNode
  children: React.ReactNode
}) {
  const [shut, setShut] = useState(false)
  const [raw, setRaw] = useState(false)
  return (
    <section className="min-w-0 overflow-hidden rounded-lg bg-well">
      <div className="flex min-h-9 items-center gap-1 bg-muted pr-1.5">
        <button
          type="button"
          aria-expanded={!shut}
          className="flex min-h-9 flex-1 items-center gap-1.5 px-2.5 text-left text-sm font-medium"
          onClick={() => setShut(!shut)}
        >
          <ChevronRightIcon
            aria-hidden
            className={cn(
              "size-3.5 text-muted-foreground transition-transform",
              !shut && "rotate-90"
            )}
          />
          {props.title}
        </button>
        {props.raw && !shut && (
          <Button
            variant={raw ? "secondary" : "ghost"}
            size="xs"
            aria-pressed={raw}
            title="As it was sent"
            onClick={() => setRaw(!raw)}
          >
            JSON
          </Button>
        )}
        {!shut && props.extra}
        {props.copies && <Copy text={props.copies} />}
      </div>
      {!shut && (
        <div className="p-3">
          {raw && props.raw ? (
            <pre className="max-h-120 overflow-auto font-mono text-xs leading-5 wrap-anywhere whitespace-pre-wrap">
              {props.raw}
            </pre>
          ) : (
            props.children
          )}
        </div>
      )}
    </section>
  )
}

function Copy({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <Button
      variant="ghost"
      size="icon-xs"
      aria-label={copied ? "Copied" : "Copy"}
      title="Copy"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text)
          setCopied(true)
          setTimeout(() => setCopied(false), 1500)
        } catch {
          // The text can still be selected.
        }
      }}
    >
      {copied ? <CheckIcon /> : <CopyIcon />}
    </Button>
  )
}
