import { XIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Quiet } from "@/components/form"
import { Reply } from "@/components/markdown"
import { State } from "@/components/state"
import { ChangedFiles, Steps } from "@/components/steps"
import { Button } from "@/components/ui/button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { get, messageOf, of } from "@/lib/api"
import { dock } from "@/lib/dock"
import { clock, duration } from "@/lib/format"
import { go, linkTo } from "@/lib/route"
import type { Agent, PastRun, RunState, Step } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

export function RunsTab({ agent, chosen }: { agent: Agent; chosen: string }) {
  const { tick } = useWatched(dock)
  const { id } = agent
  const [runs, setRuns] = useState<PastRun[] | null>(null)
  const [problem, setProblem] = useState("")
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
  if (!runs.length) return <Quiet>No runs yet</Quiet>
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-auto">
        <Table>
          <TableHeader>
            <TableRow>
              {["Time", "Message", "Result", "Took", "Tokens", "Model"].map(
                (name) => (
                  <TableHead key={name}>{name}</TableHead>
                )
              )}
            </TableRow>
          </TableHeader>
          <TableBody>
            {runs.map((r) => (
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
                    className="block truncate hover:underline"
                    onClick={(e) => e.stopPropagation()}
                  >
                    {r.message.trim() || "(empty)"}
                  </a>
                </TableCell>
                <TableCell>
                  <State state={r.status} />
                </TableCell>
                <TableCell className="tabular-nums">
                  {r.ended ? duration(r.ended - r.started) : "…"}
                </TableCell>
                <TableCell className="tabular-nums">
                  {r.usage
                    ? `${r.usage.input_tokens} / ${r.usage.output_tokens}`
                    : "–"}
                </TableCell>
                <TableCell className="font-mono text-xs">
                  {r.model ?? "–"}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      {chosen && <Run key={chosen} agent={agent} run={chosen} tick={tick} />}
    </div>
  )
}

function Run(props: { agent: Agent; run: string; tick: number }) {
  const { agent, run } = props
  const [found, setFound] = useState<(PastRun & { steps: Step[] }) | null>(null)
  const [problem, setProblem] = useState("")
  // Asked again only while it goes on.
  const turn = found && found.status !== "running" ? -1 : props.tick
  useEffect(() => {
    let current = true
    get<PastRun & { steps: Step[] }>(
      of(agent.id, `/runs/${encodeURIComponent(run)}`)
    ).then(
      (one) => current && setFound(one),
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [agent.id, run, turn])
  const close = () => go(linkTo(agent.id, "runs"))
  const told = found?.steps.filter((s) => s.work) ?? []
  const latest = Math.max(
    0,
    ...(found?.steps ?? []).map((s) => s.started + (s.seconds ?? 0))
  )
  const took = found
    ? Math.max(0.001, (found.ended ?? latest) - found.started)
    : 1
  return (
    <section
      aria-label="Run"
      className="flex max-h-[60%] shrink-0 flex-col border-t"
    >
      <header className="flex items-center gap-3 px-3 py-2">
        <h3 className="text-sm font-semibold">
          {found ? clock(found.started) : "Run"}
        </h3>
        {found && <State state={found.status} />}
        <span className="flex-1" />
        {found && found.steps.length > 0 && dock.kindOf(agent).picture && (
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              dock.pinned.set(agent.id, {
                steps: found.steps,
                state: found.status as RunState,
                started: found.started,
                seconds: took,
                turns: dock.chat(agent.id).turns.length,
              })
              go(linkTo(agent.id, "graph"))
            }}
          >
            Show on graph
          </Button>
        )}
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
          <Part title="Message">
            <p className="text-sm wrap-break-word whitespace-pre-wrap">
              {found.message}
            </p>
          </Part>
          {found.steps.length > 0 && (
            <Part title="Steps">
              <ol className="grid gap-1 text-xs">
                {found.steps.map((s) => (
                  <Bar key={s.id} step={s} from={found.started} took={took} />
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
          {found.status !== "running" && found.output && (
            <Part
              title={
                { failed: "Error", input_required: "Question" }[found.status] ??
                "Reply"
              }
            >
              <div className="text-sm">
                <Reply text={found.output} />
              </div>
            </Part>
          )}
        </div>
      )}
    </section>
  )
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

function Bar(props: { step: Step; from: number; took: number }) {
  const { step, from, took } = props
  const share = (n: number) => `${Math.min(100, Math.max(0, n * 100))}%`
  const depth = step.path.split(":").length - 1
  return (
    <li className="grid grid-cols-[minmax(0,11rem)_minmax(0,1fr)_4.5rem_9.5rem] items-center gap-2">
      <span className="truncate" style={{ paddingLeft: depth * 14 }}>
        {step.name}
      </span>
      <span className="h-2 rounded-full bg-muted">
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
      <State state={step.state} />
    </li>
  )
}
