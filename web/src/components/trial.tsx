// A try of an agent, or of a change that is not saved: the same message again, or all its tests.
import { SquareIcon } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Files } from "@/components/attachments"
import { Reply } from "@/components/markdown"
import { State } from "@/components/state"
import { Button } from "@/components/ui/button"
import { get, messageOf, of, send } from "@/lib/api"
import { duration, tokens } from "@/lib/format"
import { lineOf } from "@/lib/objects"
import type { RunFile, Trial, TrialResult, WholeRun } from "@/lib/types"

/** The latest try of an agent. It is asked for again while it goes on. */
export function useTrial(id: string) {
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
  }, [look, going])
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
    start: (what: { run?: string; tests?: boolean; changed: boolean }) =>
      act("POST", what),
    stop: () => act("DELETE", {}),
  }
}

export const REAL =
  "A try is real: it asks the model, and what the agent's code sends or changes elsewhere happens again. Tools that ask you first are left out."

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
    <section className="grid min-w-0 content-start gap-1.5 rounded-md border bg-card p-2.5">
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

/** The same message before and after a change, side by side where there is room. */
export function Compare(props: {
  agent: string
  before: WholeRun
  after: TrialResult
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
          title="With the change"
          at={`${agent}/trial`}
          files={after.given}
          state={after.state === "waiting" ? "starting" : after.state}
          output={after.output}
          about={aboutOf(after)}
        />
      </div>
      <Held result={after} />
    </div>
  )
}

const aboutOf = (r: TrialResult) => [
  r.seconds === null ? "" : duration(r.seconds),
  r.usage ? tokens(r.usage) : "",
]

const Held = ({ result }: { result: TrialResult }) =>
  result.held.length > 0 && (
    <p className="mt-1.5 text-xs text-warn">
      Not used, because it asks you first: {result.held.join(", ")}
    </p>
  )

/** How the tests went, the ones that did not pass with the reason. */
export function TestResults(props: { agent: string; trial: Trial }) {
  const { agent, trial } = props
  const { results, running } = trial
  const passed = results.filter((r) => r.passed).length
  return (
    <div className="grid gap-2">
      <p role="status" className="text-sm font-medium">
        {running
          ? `Test ${results.filter((r) => r.passed !== null).length + 1} of ${results.length}…`
          : `${passed} of ${results.length} passed`}
        <span className="font-normal text-muted-foreground">
          {trial.changed
            ? ", with the change that is not saved"
            : trial.version !== null && `, version ${trial.version}`}
        </span>
      </p>
      <ul className="grid gap-1.5">
        {results.map((r, i) => (
          <li key={i} className="grid gap-0.5 text-sm">
            <span className="flex items-center gap-2">
              <State
                state={
                  r.passed === null
                    ? r.state === "running"
                      ? "running"
                      : "queued"
                    : r.passed
                      ? "passed"
                      : r.state === "cancelled"
                        ? "cancelled"
                        : "failed"
                }
              />
              <span className="min-w-0 truncate">{lineOf(r.message)}</span>
            </span>
            {r.why && r.state !== "cancelled" && (
              <span className="text-xs wrap-anywhere text-destructive">
                {r.why}
              </span>
            )}
            <Files agent={`${agent}/trial`} files={r.given} />
            <Held result={r} />
          </li>
        ))}
      </ul>
    </div>
  )
}
