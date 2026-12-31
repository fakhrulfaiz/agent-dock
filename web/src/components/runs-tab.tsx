import {
  ArrowLeftIcon,
  CornerDownRightIcon,
  MessageSquareIcon,
  RotateCcwIcon,
  WorkflowIcon,
} from "lucide-react"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"

import { Problem, Quiet } from "@/components/form"
import { HarnessPicture } from "@/components/harness-picture"
import { useRunActions } from "@/components/run-actions"
import { RunFilters } from "@/components/run-filters"
import { RunTotals } from "@/components/run-totals"
import { State } from "@/components/state"
import { TraceView } from "@/components/trace-view"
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
import { again } from "@/lib/attachments"
import { dock } from "@/lib/dock"
import { clock, duration, money, tokens as tokensOf } from "@/lib/format"
import { go, linkTo, useRoute } from "@/lib/route"
import {
  askedBy,
  filtersOf,
  Past,
  queryOf,
  sourceOf,
  type Filters,
  type FoundRun,
  type FoundWhole,
} from "@/lib/runs"
import { lineOf } from "@/lib/objects"
import type { Part } from "@/lib/harness"
import type { Agent, Step } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

/** The runs by conversation: the latest conversation first, and in each the first message first. */
function talks(runs: FoundRun[]) {
  const found = new Map<string, FoundRun[]>()
  for (const run of runs)
    found.set(run.context, [run, ...(found.get(run.context) ?? [])])
  return [...found.values()]
}

export function RunsTab({ agent, chosen }: { agent: Agent; chosen: string }) {
  const { tick } = useWatched(dock)
  const { id } = agent
  const { query } = useRoute()
  const [store] = useState(() => new Past(id))
  const past = useWatched(store)
  const table = useRef<HTMLDivElement>(null)
  const filters = useMemo(() => filtersOf(query), [query])
  // The same text until something else is asked, or a day begins.
  const { asked, days } = askedBy(filters)
  useEffect(() => store.look({ asked, days }), [store, asked, days, tick])
  const link = (run?: string) => linkTo(id, "runs", run) + queryOf(filters)
  const change = useCallback(
    (to: Filters, quiet?: boolean) =>
      go(linkTo(id, "runs", chosen || undefined) + queryOf(to), quiet),
    [id, chosen]
  )
  const { runs, sums } = past
  if (!runs || !sums) return <Quiet>{past.problem || "Loading…"}</Quiet>
  if (!sums.choices.status.length)
    return <Quiet>No runs yet. Each message to {agent.name} shows here.</Quiet>

  const groups = talks(runs)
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
  return (
    <div
      className="relative h-full min-h-0"
      onKeyDown={(e) => {
        if (e.key !== "Escape" || !chosen) return
        const row = table.current?.querySelector<HTMLElement>(
          '[data-state="selected"] a'
        )
        go(link())
        requestAnimationFrame(() => row?.focus())
      }}
    >
      <div inert={!!chosen} className="flex h-full min-h-0 flex-col">
        <RunFilters
          filters={filters}
          choices={sums.choices}
          onChange={change}
        />
        <div
          ref={table}
          aria-busy={past.stale}
          className={cn(
            "min-h-0 flex-1 overflow-auto transition-opacity",
            past.stale && "opacity-60"
          )}
        >
          {past.problem && (
            <div className="px-3 pt-3">
              <Problem>{past.problem}</Problem>
            </div>
          )}
          <RunTotals sums={sums} time={filters.time} />
          {runs.length > 0 && (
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
                  key={group[0].context}
                  className="border-b last:border-b-0 [&_tr]:border-0"
                >
                  {group.map((r, i) => (
                    <TableRow
                      key={r.id}
                      data-state={r.id === chosen ? "selected" : undefined}
                      className="cursor-pointer"
                      onClick={() => go(link(r.id))}
                    >
                      <TableCell className="tabular-nums">
                        {clock(r.started)}
                      </TableCell>
                      <TableCell className="w-full max-w-0 min-w-52">
                        <a
                          href={link(r.id)}
                          title={wordsOf(r)}
                          className={cn(
                            "flex min-h-6 items-center gap-1.5 hover:underline",
                            i > 0 && "pl-4"
                          )}
                          onClick={(e) => e.stopPropagation()}
                        >
                          {r.follows && (
                            <CornerDownRightIcon
                              aria-label="In the same conversation"
                              className="size-3.5 shrink-0 text-muted-foreground"
                            />
                          )}
                          <span
                            className={cn(
                              "truncate",
                              !r.kept && "text-muted-foreground"
                            )}
                          >
                            {wordsOf(r)}
                          </span>
                          {/^(app|agent):/.test(r.source) && (
                            <span className="max-w-2/5 shrink-0 truncate text-xs text-muted-foreground">
                              from {sourceOf(r.source, r.source_name)}
                            </span>
                          )}
                        </a>
                      </TableCell>
                      <TableCell>
                        <State state={r.state} />
                      </TableCell>
                      <TableCell className="tabular-nums">
                        {r.took
                          ? duration(r.took)
                          : r.status === "running"
                            ? "…"
                            : "–"}
                      </TableCell>
                      {tokens && (
                        <TableCell className="tabular-nums">
                          {r.usage
                            ? tokensOf(r.usage).replace(" tokens", "")
                            : "–"}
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
          )}
          {past.more && <Older past={past} />}
          {!runs.length && (
            <div className="flex items-center gap-3 p-4 text-sm text-muted-foreground">
              No run matches
              <Button variant="outline" size="sm" onClick={() => change({})}>
                Clear the filters
              </Button>
            </div>
          )}
        </div>
      </div>
      {chosen && (
        <Run
          key={chosen}
          agent={agent}
          run={chosen}
          tick={tick}
          state={runs.find((r) => r.id === chosen)?.state}
          onClose={() => go(link())}
        />
      )}
    </div>
  )
}

/** The message in one line, or what is left of an older run. */
function wordsOf(run: FoundRun) {
  if (run.kept) return lineOf(run.message).trim() || "(empty)"
  return run.output ? `Reply: ${lineOf(run.output).trim()}` : "(not kept)"
}

/** Loads more when a person gets near the end of the list. */
function Older({ past }: { past: Past }) {
  const button = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    const seen = new IntersectionObserver(
      ([entry]) => entry.isIntersecting && past.older(),
      { rootMargin: "300px" }
    )
    seen.observe(button.current!)
    return () => seen.disconnect()
  }, [past, past.runs])
  return (
    <div className="flex justify-center p-3">
      <Button
        ref={button}
        variant="ghost"
        size="sm"
        onClick={() => past.older()}
      >
        Show older
      </Button>
    </div>
  )
}

function Run(props: {
  agent: Agent
  run: string
  tick: number
  state?: string // as the list has it, which is asked for more often
  onClose: () => void
}) {
  const { agent, run } = props
  const { runs } = useWatched(dock)
  const chat = useWatched(dock.chat(agent.id))
  const [found, setFound] = useState<FoundWhole | null>(null)
  const [problem, setProblem] = useState("")
  const backRef = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    backRef.current?.focus()
  }, [run])
  const [harnessParts, setHarnessParts] = useState<Part[] | null>(null)
  useEffect(() => {
    if (agent.framework !== "deepagents") return
    let current = true
    get<{ parts: Part[] }>(of(agent.id, "/harness")).then(
      (res) => current && setHarnessParts(res.parts),
      () => current && setHarnessParts(null)
    )
    return () => {
      current = false
    }
  }, [agent.id, agent.framework])
  // Asked again only while it goes on.
  const turn = found && found.status !== "running" ? -1 : props.tick
  useEffect(() => {
    let current = true
    get<FoundWhole>(of(agent.id, `/runs/${encodeURIComponent(run)}`)).then(
      (one) => current && setFound(one),
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [agent.id, run, turn])
  const state = props.state ?? found?.state ?? ""
  // The steps of a run that goes on are only in the list of what runs now.
  const files = (found?.files ?? []).map((f) => ({ ...f, run: found!.id }))
  const steps =
    (found?.status === "running" &&
      runs.find((r) => r.task === found.task)?.steps) ||
    (found?.steps ?? [])
  const latest = Math.max(0, ...steps.map((s) => s.started + (s.seconds ?? 0)))
  const took = found
    ? Math.max(0.001, (found.ended ?? latest) - found.started)
    : 1
  const picture = dock.hasPicture(agent)
  const show = (picked: string | null) => {
    dock.pin(agent.id, { ...found!, steps }, took, picked)
    go(linkTo(agent.id, "graph"))
  }
  const again_ = (step: Step, changes?: Record<string, unknown>) =>
    void chat.again(found!, step, changes).then(
      () => {
        dock.showChat(true)
        go(linkTo(agent.id))
      },
      (error) => setProblem(messageOf(error))
    )
  const waits = state === "input_required"
  const held = chat.busy || chat.loading
  const rewinds = dock.kindOf(agent).again && found?.status !== "running"
  const actions = useRunActions(agent, found?.kept ? found : null)
  const where =
    found?.where && `${found.where.file}:${Math.round(found.where.line)}`
  return (
    <section
      aria-label="Run"
      className="from-right @container absolute inset-0 z-10 flex flex-col bg-card"
    >
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
        <Button
          ref={backRef}
          variant="ghost"
          size="icon-sm"
          aria-label="Back to all runs"
          title="All runs"
          onClick={props.onClose}
        >
          <ArrowLeftIcon />
        </Button>
        <h3 className="text-sm font-semibold">
          {found ? clock(found.started) : "Run"}
        </h3>
        {found && <State state={state} />}
        {found?.version && (
          <a
            className="text-xs text-muted-foreground underline-offset-3 hover:underline"
            href={linkTo(agent.id, "versions", String(found.version))}
          >
            Version {found.version}
          </a>
        )}
        {found?.source.startsWith("app:") && (
          <span className="text-xs text-muted-foreground">
            From {sourceOf(found.source, found.source_name)}
          </span>
        )}
        {found?.caller && (
          <a
            className="text-xs text-muted-foreground underline-offset-3 hover:underline"
            href={linkTo(found.caller.agent, "runs", found.caller.run)}
          >
            Asked by {found.caller.name}
          </a>
        )}
        {found?.origin?.run && (
          <a
            className="text-xs text-muted-foreground underline-offset-3 hover:underline"
            href={linkTo(agent.id, "runs", found.origin.run)}
          >
            {found.origin.only
              ? `With the state before ${found.origin.step} in an earlier run`
              : found.origin.changed
                ? `After step ${found.origin.step} of an earlier run, with ${found.origin.changed.join(", ")} changed`
                : `From step ${found.origin.step} of an earlier run`}
          </a>
        )}
        <span className="flex-1" />
        <div className="order-last flex basis-full flex-wrap items-center gap-1.5 @3xl:order-none @3xl:basis-auto">
          {actions.buttons}
          {found && steps.length > 0 && picture && (
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Show on graph"
              title="Show on graph"
              onClick={() => show(null)}
            >
              <WorkflowIcon />
            </Button>
          )}
          {found && (found.kept || waits) && found.context !== chat.context && (
            <Button
              variant={waits ? "outline" : "ghost"}
              size={waits ? "sm" : "icon-sm"}
              disabled={held}
              aria-label={waits ? "Answer" : "Open conversation"}
              title="Go on in the chat"
              onClick={() => dock.resume(agent.id, found.context)}
            >
              {waits ? "Answer" : <MessageSquareIcon />}
            </Button>
          )}
          {found?.kept && found.status !== "running" && (
            <Button
              variant="ghost"
              size="icon-sm"
              disabled={held}
              aria-label="Run again"
              title="Run again, in a new conversation"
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
              <RotateCcwIcon />
            </Button>
          )}
        </div>
      </header>
      {problem && !found && <Quiet>{problem}</Quiet>}
      {!problem && !found && <Quiet>Loading…</Quiet>}
      {found && (
        <div className="grid gap-2 px-3 empty:hidden">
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
        </div>
      )}
      {found && harnessParts && steps.length > 0 && (
        <div className="px-3 pb-2">
          <HarnessPicture
            agent={agent}
            parts={harnessParts}
            steps={steps}
            onPick={() => go(linkTo(agent.id, "harness"))}
          />
        </div>
      )}
      {found && (
        <TraceView
          agent={agent}
          run={found}
          tick={turn}
          state={state}
          steps={steps}
          files={files}
          onGraph={picture ? show : undefined}
          held={held}
          onAgain={rewinds ? (step) => again_(step) : undefined}
          onFork={
            rewinds && dock.look(agent.id)?.inside?.abilities?.includes("fork")
              ? again_
              : undefined
          }
        />
      )}
    </section>
  )
}
