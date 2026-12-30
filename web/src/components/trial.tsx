// A try of an agent, or of a change that is not saved: the same message again, or all its tests.
import { ChevronRightIcon, DumbbellIcon, SquareIcon } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Files } from "@/components/attachments"
import { Reply } from "@/components/markdown"
import { State } from "@/components/state"
import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { get, messageOf, of, send } from "@/lib/api"
import { duration, money, tokens } from "@/lib/format"
import { lineOf } from "@/lib/objects"
import type {
  RunFile,
  Side,
  Trial,
  TrialResult,
  TrialTry,
  WholeRun,
} from "@/lib/types"

/** The latest try of an agent. It is asked for again while it goes on, and when `other` changes: something else that starts tries. */
export function useTrial(id: string, other?: unknown) {
  const [trial, setTrial] = useState<Trial | null>(null)
  const [problem, setProblem] = useState("")
  const going = trial?.running
  const look = useCallback(
    () =>
      get<{ trial: Trial | null }>(of(id, "/trial")).then(
        (found) => setTrial(found.trial),
        (error) => setProblem(messageOf(error))
      ),
    [id]
  )
  useEffect(() => {
    void look()
    if (!going) return
    const timer = setInterval(() => void look(), 1000)
    return () => clearInterval(timer)
  }, [look, going, other])
  const act = async (method: "POST" | "DELETE", body: object) => {
    setProblem("")
    try {
      await send(method, of(id, "/trial"), body)
    } catch (error) {
      setProblem(messageOf(error))
    }
    await look()
  }
  return {
    trial,
    problem,
    start: (what: {
      run?: string
      tests?: boolean
      changed?: boolean
      practice?: boolean
      sides?: Partial<Side>[]
      agents?: string[]
      times?: number
    }) => act("POST", what),
    stop: () => act("DELETE", {}),
  }
}

export const REAL =
  "A try is real: it costs tokens, and tools run again, except those that ask first."

export const StopTrial = ({ onStop }: { onStop: () => void }) => (
  <Button type="button" variant="outline" size="sm" onClick={onStop}>
    <SquareIcon /> Stop the try
  </Button>
)

/** What a run or a try ended with. */
function Outcome(props: {
  title: string
  state: string
  output: string
  about: string[]
  at: string // where its files are
  files: RunFile[]
}) {
  const { state, output } = props
  return (
    <section className="grid min-w-0 content-start gap-1.5 rounded-md bg-well p-2.5">
      <h4 className="flex flex-wrap items-center gap-x-2 text-xs font-medium text-muted-foreground">
        {props.title} <State state={state} />
      </h4>
      {output && (
        <div
          className={
            state === "failed"
              ? "text-sm wrap-anywhere text-destructive"
              : "text-sm"
          }
        >
          {state === "failed" ? output : <Reply text={output} />}
        </div>
      )}
      <Files agent={props.at} files={props.files} />
      <p className="text-xs text-muted-foreground tabular-nums">
        {props.about.filter(Boolean).join(", ")}
      </p>
    </section>
  )
}

/** The same answers of models and tools again, so it is free and no tool runs. */
export const PracticeButton = (props: {
  onClick: () => void
  disabled?: boolean
  label?: string
}) => (
  <Button
    type="button"
    variant="outline"
    size={props.label ? "default" : "icon-sm"}
    disabled={props.disabled}
    aria-label="Practice"
    title="Practice: the kept answers of models and tools again. Free, and no tool runs"
    onClick={props.onClick}
  >
    <DumbbellIcon /> {props.label}
  </Button>
)

/** The same message before and after a change, side by side where there is room. */
export function Compare(props: {
  agent: string
  before: WholeRun
  after: TrialResult
  title?: string
}) {
  const { agent, before, after } = props
  return (
    <div className="@container">
      <div className="grid grid-cols-[minmax(0,1fr)] gap-2 @md:grid-cols-2">
        <Outcome
          title="Before"
          at={agent}
          files={before.files
            .filter((f) => f.by === "agent")
            .map((f) => ({ ...f, run: before.id }))}
          state={before.status}
          output={before.output ?? ""}
          about={[
            before.ended === null
              ? ""
              : duration(before.ended - before.started),
            before.usage ? tokens(before.usage) : "",
          ]}
        />
        <Outcome
          title={props.title ?? "With the change"}
          at={`${agent}/trial`}
          files={after.given}
          state={after.state === "waiting" ? "starting" : after.state}
          output={after.output}
          about={aboutOf(after)}
        />
      </div>
      <Held result={after} />
      {after.practiced && (
        <Wrong
          result={
            after.state === "failed" // whose first reason is what it says
              ? {
                  ...after,
                  why: after.also[0] ?? "",
                  also: after.also.slice(1),
                }
              : after
          }
        />
      )}
    </div>
  )
}

const aboutOf = (r: TrialTry) => [
  r.seconds === null ? "" : duration(r.seconds),
  r.usage ? tokens(r.usage) : "",
  r.cost ? money(r.cost) : "",
  r.played ? `${r.played.used} of ${r.played.of} kept answers used` : "",
]

const Held = ({ result }: { result: TrialTry }) =>
  result.held.length > 0 && (
    <p className="mt-1.5 text-xs text-warn">
      Not used, because it asks you first: {result.held.join(", ")}
    </p>
  )

export const stateOf = (r: TrialTry) =>
  r.passed === null
    ? r.state === "running"
      ? "running"
      : "queued"
    : r.passed
      ? "passed"
      : r.state === "cancelled"
        ? "cancelled"
        : "failed"

/** Passed or failed, and how often when it was sent several times. */
export const Mark = ({ result }: { result: TrialResult }) => (
  <span className="inline-flex shrink-0 items-center gap-1.5">
    <State state={stateOf(result)} />
    {result.tries.length > 0 && (
      <span className="text-xs text-muted-foreground tabular-nums">
        {result.good} of {result.tries.length}
      </span>
    )}
  </span>
)

/** Why it did not pass, what was left out, and every reply once somebody opens it. */
export function Findings(props: { agent: string; result: TrialResult }) {
  const { agent, result } = props
  const { tries } = result
  const over = (tries.length ? tries : [result]).filter(
    (r) => r.passed !== null && r.state !== "cancelled"
  )
  return (
    <>
      <Wrong result={result} />
      {!tries.length && <Files agent={`${agent}/trial`} files={result.given} />}
      <Held result={result} />
      {over.length > 0 && (
        <Collapsible>
          <CollapsibleTrigger className="group flex min-h-6 items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
            <ChevronRightIcon
              aria-hidden
              className="size-3.5 transition-transform group-data-panel-open:rotate-90 motion-reduce:transition-none"
            />
            {over.length > 1 ? `${over.length} replies` : "Reply"}
          </CollapsibleTrigger>
          <CollapsibleContent>
            <ol className="mt-1 grid gap-2">
              {over.map((r, i) => (
                <li
                  key={i}
                  className="grid min-w-0 gap-1 rounded-md bg-well p-2.5"
                >
                  <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground tabular-nums">
                    {tries.length > 0 && <State state={stateOf(r)} />}
                    {aboutOf(r).filter(Boolean).join(", ")}
                  </p>
                  {tries.length > 0 && <Wrong result={r} />}
                  {r.state !== "failed" && r.output && (
                    <div className="text-sm">
                      <Reply text={r.output} />
                    </div>
                  )}
                  {r.judged?.reason && r.judged.good && (
                    <p className="text-xs wrap-anywhere text-muted-foreground">
                      The judge says yes: {r.judged.reason}
                    </p>
                  )}
                  {tries.length > 0 && (
                    <Files agent={`${agent}/trial`} files={r.given} />
                  )}
                </li>
              ))}
            </ol>
          </CollapsibleContent>
        </Collapsible>
      )}
    </>
  )
}

const Wrong = ({ result }: { result: TrialTry }) =>
  result.why &&
  result.state !== "cancelled" && (
    <div className="text-xs wrap-anywhere text-destructive">
      <p>{result.why}</p>
      {result.also.length > 0 && (
        <ul className="ml-4 list-disc">
          {result.also.map((why) => (
            <li key={why}>{why}</li>
          ))}
        </ul>
      )}
    </div>
  )

/** How the tests went, the ones that did not pass with the reason. */
export function TestResults(props: { agent: string; trial: Trial }) {
  const { agent, trial } = props
  const { results, running } = trial
  const passed = results.filter((r) => r.passed).length
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-2">
      <p role="status" className="text-sm font-medium">
        {running ? (
          <Progress trial={trial} />
        ) : (
          `${passed} of ${results.length} passed`
        )}
        <span className="font-normal text-muted-foreground">
          {results[0]?.practiced && ", practice"}
          {trial.changed
            ? ", with the change that is not saved"
            : trial.version !== null && `, version ${trial.version}`}
        </span>
      </p>
      <ul className="grid grid-cols-[minmax(0,1fr)] gap-2.5">
        {results.map((r, i) => (
          <li
            key={i}
            className="grid grid-cols-[minmax(0,1fr)] gap-0.5 text-sm"
          >
            <span className="flex items-center gap-2">
              <Mark result={r} />
              <span className="min-w-0 truncate">{lineOf(r.message)}</span>
            </span>
            <Findings agent={agent} result={r} />
          </li>
        ))}
      </ul>
    </div>
  )
}

export const Progress = ({ trial }: { trial: Trial }) =>
  `Message ${Math.min(trial.sent + 1, trial.messages)} of ${trial.messages}…`
