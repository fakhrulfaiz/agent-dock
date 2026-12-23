import { CornerDownRightIcon, RotateCcwIcon, XIcon } from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { Problem, Quiet } from "@/components/form"
import { Files } from "@/components/attachments"
import { Reply } from "@/components/markdown"
import { ObjectText } from "@/components/object-form"
import { useRunActions } from "@/components/run-actions"
import { State } from "@/components/state"
import { ChangedFiles, Steps, Tries } from "@/components/steps"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { get, messageOf, of } from "@/lib/api"
import { again } from "@/lib/attachments"
import { dock } from "@/lib/dock"
import { clock, duration, money, tokens as tokensOf } from "@/lib/format"
import { go, linkTo } from "@/lib/route"
import { lineOf } from "@/lib/objects"
import type { Agent, PastRun, Step, WholeRun } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

const SHOWN = {
  all: "All",
  failed: "Failed",
  input_required: "Waiting for you",
} as const

/** The runs by conversation: the latest conversation first, and in each the first message first. */
function talks(runs: PastRun[]) {
  const found = new Map<string, PastRun[]>()
  for (const run of runs)
    found.set(run.context, [run, ...(found.get(run.context) ?? [])])
  return [...found.values()]
}

/** What became of a run. A question with a later message in its conversation has its answer. */
const resultOf = (run: PastRun, later: boolean) =>
  run.status === "input_required" && later ? "answered" : run.status

export function RunsTab({ agent, chosen }: { agent: Agent; chosen: string }) {
  const { tick } = useWatched(dock)
  const { id } = agent
  const [runs, setRuns] = useState<PastRun[] | null>(null)
  const [problem, setProblem] = useState("")
  const [only, setOnly] = useState<keyof typeof SHOWN>("all")
  const [words, setWords] = useState("")
  const table = useRef<HTMLDivElement>(null)
  useEffect(() => {
    let current = true
    get<{ runs: PastRun[] }>(of(id, "/runs")).then(
      (found) => {
        if (!current) return
        setRuns(found.runs)
        setProblem("")
      },
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [id, tick])
  if (!runs) return <Quiet>{problem || "Loading…"}</Quiet>
  if (!runs.length)
    return <Quiet>No runs yet. Each message to {agent.name} shows here.</Quiet>

  const wanted = words.trim().toLowerCase()
  const whole = only === "all" && !wanted
  const groups = talks(runs)
    .map((group) =>
      group
        .map((run, i) => ({
          run,
          result: resultOf(run, i < group.length - 1),
          follows: i > 0,
        }))
        .filter(
          ({ run, result }) =>
            (only === "all" || result === only) &&
            run.message.toLowerCase().includes(wanted)
        )
    )
    .filter((group) => group.length)
  const tokens = runs.some((r) => r.usage)
  const costs = runs.some((r) => r.spent?.cost)
  const models = runs.some((r) => r.model)
  const heads = [
    "Time",
    "Message",
    "Result",
    "Took",
    ...(tokens ? ["Tokens"] : []),
    ...(costs ? ["Cost"] : []),
    ...(models ? ["Model"] : []),
  ]
  const latest = groups[0]?.at(-1)?.run
  return (
    <div
      className="flex h-full min-h-0 flex-col"
      onKeyDown={(e) => {
        if (e.key !== "Escape" || !chosen) return
        go(linkTo(id, "runs"))
        table.current
          ?.querySelector<HTMLElement>('[data-state="selected"] a')
          ?.focus()
      }}
    >
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b px-3 py-2">
        <div role="group" aria-label="Result" className="flex gap-1">
          {Object.entries(SHOWN).map(([key, label]) => (
            <Button
              key={key}
              size="xs"
              variant={key === only ? "secondary" : "ghost"}
              aria-pressed={key === only}
              onClick={() => setOnly(key as keyof typeof SHOWN)}
            >
              {label}
            </Button>
          ))}
        </div>
        <Input
          aria-label="Search messages"
          placeholder="Search messages"
          className="ml-auto h-7 max-w-52 bg-card"
          value={words}
          onChange={(e) => setWords(e.target.value)}
        />
      </div>
      <div ref={table} className="min-h-0 flex-1 overflow-auto">
        <Table>
          <TableHeader>
            <TableRow>
              {heads.map((name) => (
                <TableHead key={name}>{name}</TableHead>
              ))}
            </TableRow>
          </TableHeader>
          {groups.map((group) => (
            <TableBody
              key={group[0].run.context}
              className="border-b last:border-b-0 [&_tr]:border-0"
            >
              {group.map(({ run: r, result, follows }) => (
                <TableRow
                  key={r.id}
                  data-state={r.id === chosen ? "selected" : undefined}
                  className="cursor-pointer"
                  onClick={() => go(linkTo(id, "runs", r.id))}
                >
                  <TableCell className="tabular-nums">
                    {clock(r.started)}
                  </TableCell>
                  <TableCell className="w-full max-w-0 min-w-40">
                    <a
                      href={linkTo(id, "runs", r.id)}
                      title={lineOf(r.message)}
                      className={cn(
                        "flex min-h-6 items-center gap-1.5 hover:underline",
                        follows && whole && "pl-4"
                      )}
                      onClick={(e) => e.stopPropagation()}
                    >
                      {follows && (
                        <CornerDownRightIcon
                          aria-label="In the same conversation"
                          className="size-3.5 shrink-0 text-muted-foreground"
                        />
                      )}
                      <span className="truncate">
                        {lineOf(r.message).trim() || "(empty)"}
                      </span>
                      {r.caller && (
                        <span className="shrink-0 text-xs text-muted-foreground">
                          from {r.caller.name}
                        </span>
                      )}
                    </a>
                  </TableCell>
                  <TableCell>
                    <State state={result} />
                  </TableCell>
                  <TableCell className="tabular-nums">
                    {r.ended
                      ? duration(r.ended - r.started)
                      : r.status === "running"
                        ? "…"
                        : "–"}
                  </TableCell>
                  {tokens && (
                    <TableCell className="tabular-nums">
                      {r.usage ? tokensOf(r.usage) : "–"}
                    </TableCell>
                  )}
                  {costs && (
                    <TableCell className="tabular-nums">
                      {r.spent?.cost ? money(r.spent.cost) : "–"}
                    </TableCell>
                  )}
                  {models && (
                    <TableCell className="font-mono text-xs">
                      {r.model ?? "–"}
                    </TableCell>
                  )}
                </TableRow>
              ))}
            </TableBody>
          ))}
        </Table>
        {!latest && <Quiet>No run matches</Quiet>}
      </div>
      {chosen && (
        <Run
          key={chosen}
          agent={agent}
          run={chosen}
          tick={tick}
          answered={groups.some((g) =>
            g.some(
              ({ run, result }) => run.id === chosen && result === "answered"
            )
          )}
        />
      )}
    </div>
  )
}

function Run(props: {
  agent: Agent
  run: string
  tick: number
  answered: boolean
}) {
  const { agent, run } = props
  const { runs } = useWatched(dock)
  const chat = useWatched(dock.chat(agent.id))
  const [found, setFound] = useState<WholeRun | null>(null)
  const [problem, setProblem] = useState("")
  // Asked again only while it goes on.
  const turn = found && found.status !== "running" ? -1 : props.tick
  useEffect(() => {
    let current = true
    get<WholeRun>(of(agent.id, `/runs/${encodeURIComponent(run)}`)).then(
      (one) => current && setFound(one),
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [agent.id, run, turn])
  const close = () => go(linkTo(agent.id, "runs"))
  // The steps of a run that goes on are only in the list of what runs now.
  const files = (found?.files ?? []).map((f) => ({ ...f, run: found!.id }))
  const steps =
    (found?.status === "running" &&
      runs.find((r) => r.task === found.task)?.steps) ||
    (found?.steps ?? [])
  const told = steps.filter((s) => s.work || s.got || s.gave)
  const latest = Math.max(0, ...steps.map((s) => s.started + (s.seconds ?? 0)))
  const took = found
    ? Math.max(0.001, (found.ended ?? latest) - found.started)
    : 1
  const picture = dock.hasPicture(agent)
  const show = (picked: string | null) => {
    dock.pin(agent.id, { ...found!, steps }, took, picked)
    go(linkTo(agent.id, "graph"))
  }
  const held = chat.busy || chat.loading
  const rewinds = dock.kindOf(agent).again && found?.status !== "running"
  const actions = useRunActions(agent, found)
  const where =
    found?.where && `${found.where.file}:${Math.round(found.where.line)}`
  return (
    <section
      aria-label="Run"
      className="from-below @container flex max-h-[60%] shrink-0 flex-col border-t bg-card"
    >
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
        <h3 className="text-sm font-semibold">
          {found ? clock(found.started) : "Run"}
        </h3>
        {found && <State state={props.answered ? "answered" : found.status} />}
        {found?.version && (
          <a
            className="text-xs text-muted-foreground underline-offset-3 hover:underline"
            href={linkTo(agent.id, "versions", String(found.version))}
          >
            Version {found.version}
          </a>
        )}
        {found?.caller && (
          <a
            className="text-xs text-muted-foreground underline-offset-3 hover:underline"
            href={linkTo(found.caller.agent, "runs", found.caller.run)}
          >
            Asked by {found.caller.name}
          </a>
        )}
        {found?.origin && (
          <a
            className="text-xs text-muted-foreground underline-offset-3 hover:underline"
            href={linkTo(agent.id, "runs", found.origin.run)}
          >
            From step {found.origin.step} of an earlier run
          </a>
        )}
        <span className="flex-1" />
        <div className="order-last flex basis-full flex-wrap gap-2 @3xl:order-none @3xl:basis-auto">
          {actions.buttons}
          {found && steps.length > 0 && picture && (
            <Button variant="outline" size="sm" onClick={() => show(null)}>
              Show on graph
            </Button>
          )}
          {found && found.context !== chat.context && (
            <Button
              variant="outline"
              size="sm"
              disabled={held}
              title="Opens its messages in the chat, to go on from there"
              onClick={() => dock.resume(agent.id, found.context)}
            >
              {found.status === "input_required" && !props.answered
                ? "Answer"
                : "Open conversation"}
            </Button>
          )}
          {found && found.status !== "running" && (
            <Button
              variant="outline"
              size="sm"
              disabled={held}
              title="Sends the same message in a new conversation"
              onClick={async () => {
                const sent = files.filter((f) => f.by === "person")
                let same: File[]
                try {
                  same = await again(agent.id, sent)
                } catch (error) {
                  setProblem(messageOf(error))
                  return
                }
                chat.restart()
                void chat.send(found.message, found.model, same)
                dock.showChat(true)
                go(linkTo(agent.id))
              }}
            >
              Run again
            </Button>
          )}
        </div>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Close run"
          onClick={close}
        >
          <XIcon />
        </Button>
      </header>
      {problem && !found && <Quiet>{problem}</Quiet>}
      {found && (
        <div className="grid min-h-0 grid-cols-[minmax(0,1fr)] gap-4 overflow-y-auto px-3 pb-4">
          <Problem>{problem}</Problem>
          {actions.form}
          {found.status === "failed" && found.output && (
            <p className="rounded-md bg-bad-wash p-2 text-sm wrap-anywhere text-destructive">
              {found.output}{" "}
              {where && (
                <a
                  className="underline underline-offset-3"
                  href={linkTo(agent.id, "code", where)}
                >
                  {where}
                </a>
              )}
            </p>
          )}
          <Part title="Message">
            <ObjectText text={found.message}>
              <p className="text-sm wrap-break-word whitespace-pre-wrap">
                {found.message}
              </p>
            </ObjectText>
            <Files
              agent={agent.id}
              files={files.filter((f) => f.by === "person")}
            />
          </Part>
          {steps.length > 0 && (
            <Part title="Steps">
              <ol className="@container grid gap-0.5 text-xs">
                {inOrder(steps).map(({ step, depth }) => (
                  <Bar
                    key={step.id}
                    step={step}
                    depth={depth}
                    from={found.started}
                    took={took}
                    onOpen={picture ? () => show(step.path) : undefined}
                    held={held}
                    onAgain={
                      rewinds && (step.again ?? !step.parent)
                        ? () =>
                            chat.again(found, step).then(
                              () => {
                                dock.showChat(true)
                                go(linkTo(agent.id))
                              },
                              (error) => setProblem(messageOf(error))
                            )
                        : undefined
                    }
                  />
                ))}
              </ol>
            </Part>
          )}
          <ChangedFiles steps={told} />
          {told.length > 0 && (
            <Part title="What it did">
              <Steps steps={told} />
            </Part>
          )}
          {files.some((f) => f.by === "agent") && (
            <Part title="Files it gave">
              <Files
                agent={agent.id}
                files={files.filter((f) => f.by === "agent")}
              />
            </Part>
          )}
          {["completed", "input_required"].includes(found.status) &&
            found.output && (
              <Part
                title={found.status === "input_required" ? "Question" : "Reply"}
              >
                <div className="text-sm">
                  <ObjectText text={agent.returns.length ? found.output : ""}>
                    <Reply text={found.output} />
                  </ObjectText>
                </div>
              </Part>
            )}
        </div>
      )}
    </section>
  )
}

/** Each step with those inside it below it. */
function inOrder(steps: Step[]) {
  const ids = new Set(steps.map((s) => s.id))
  const inside = new Map<string, Step[]>()
  for (const s of steps) {
    const above = s.parent && ids.has(s.parent) ? s.parent : ""
    inside.set(above, [...(inside.get(above) ?? []), s])
  }
  const all: { step: Step; depth: number }[] = []
  const put = (above: string, depth: number) => {
    for (const step of inside.get(above) ?? []) {
      all.push({ step, depth })
      put(step.id, depth + 1)
    }
  }
  put("", 0)
  return all
}

const Part = (props: { title: string; children: React.ReactNode }) => (
  <section>
    <h4 className="mb-1 text-xs font-medium text-muted-foreground">
      {props.title}
    </h4>
    {props.children}
  </section>
)

const COLORS: Record<string, string> = {
  running: "bg-primary",
  done: "bg-ok",
  waiting: "bg-warn",
  failed: "bg-destructive",
}

function Bar(props: {
  step: Step
  depth: number
  from: number
  took: number
  onOpen?: () => void
  onAgain?: () => void
  held: boolean
}) {
  const { step, from, took } = props
  const share = (n: number) => `${Math.min(100, Math.max(0, n * 100))}%`
  const name = (
    <span className="truncate">
      {step.name}
      {step.about && (
        <span className="text-muted-foreground"> · {step.about}</span>
      )}
    </span>
  )
  return (
    <li>
      <div className="grid min-h-6 grid-cols-[minmax(0,1fr)_4rem_7.5rem] items-center gap-2 @lg:grid-cols-[minmax(0,14rem)_minmax(0,1fr)_4rem_7.5rem]">
        <span
          className="flex min-w-0"
          style={{ paddingLeft: props.depth * 14 }}
          title={[step.name, step.about].filter(Boolean).join(" · ")}
        >
          {props.onOpen ? (
            <button
              type="button"
              className="flex min-h-6 min-w-0 items-center text-left hover:underline"
              onClick={props.onOpen}
            >
              {name}
            </button>
          ) : (
            name
          )}
        </span>
        <span className="hidden h-2 rounded-full bg-muted @lg:block">
          <span
            className={cn(
              "block h-full min-w-0.5 rounded-full",
              COLORS[step.state] ?? "bg-muted-foreground"
            )}
            style={{
              marginLeft: share((step.started - from) / took),
              width: share((step.seconds ?? 0) / took),
            }}
          />
        </span>
        <span className="text-right tabular-nums">
          {step.seconds === undefined ? "…" : duration(step.seconds)}
        </span>
        <span className="flex items-center justify-between gap-1">
          <State state={step.state} />
          {props.onAgain && (
            <Button
              variant="ghost"
              size="icon-xs"
              aria-label={`Run again from ${step.name}`}
              title="Runs this step and those after it again, in a new conversation. The steps before it do not run"
              disabled={props.held}
              onClick={props.onAgain}
            >
              <RotateCcwIcon />
            </Button>
          )}
        </span>
      </div>
      <div style={{ paddingLeft: props.depth * 14 }}>
        <Tries step={step} />
      </div>
    </li>
  )
}
