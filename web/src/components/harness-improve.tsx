// Improve a harness: a change to how it works, one to what it knows, and both, each on the same tests.
import { SquareIcon, XIcon } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Field, Problem } from "@/components/form"
import { TimesField } from "@/components/two-sides"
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
import { get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { duration, money } from "@/lib/format"
import { go, linkTo } from "@/lib/route"
import { askedBy, LIKELY } from "@/lib/tests"
import type { Agent, Case, TrialSide } from "@/lib/types"
import { cn } from "@/lib/utils"

type Name = "now" | "works" | "knows" | "both"
type Try = {
  name: Name
  when: string // the moment in a run that the change is for
  what: string
  why: string // it was not tried
  files: string[]
  over: boolean
  result: Pick<TrialSide, "good" | "tries" | "cost" | "seconds"> | null
  chance: number | null
  worse: string[] // tests that passed before
}
type Job = {
  running: boolean
  doing: string
  why: string
  by: string
  money: number
  cost: number | null // of the coding agent. Null: not known, as with a subscription
  spent: number
  known: boolean // whether the cost of all tries is known
  tries: Try[]
  best: Name | null
  kept: { before: number; now: number; of: number } | null
}

const NAMES: Record<Name, string> = {
  now: "As it is now",
  works: "How it works",
  knows: "What it knows",
  both: "Both together",
}

export function HarnessImprove(props: {
  agent: Agent
  tests: Case[]
  open: boolean
}) {
  const { agent, tests, open } = props
  const url = of(agent.id, "/improve")
  const [job, setJob] = useState<Job | null>(null)
  const [helper, setHelper] = useState<string | null>()
  const [times, setTimes] = useState(3)
  const [most, setMost] = useState("1")
  const [problem, setProblem] = useState("")
  const look = useCallback(
    () =>
      get<{ job: Job | null }>(url).then(
        (found) => setJob(found.job),
        (error) => setProblem(messageOf(error))
      ),
    [url]
  )
  const running = job?.running
  useEffect(() => {
    void look()
    if (!running) return
    const timer = setInterval(() => void look(), 1000)
    return () => clearInterval(timer)
  }, [look, running])
  useEffect(() => {
    if (!open) return
    get<{ choices: { id: string; name: string }[]; choice: string | null }>(
      of(agent.id, "/ask")
    ).then(
      ({ choices, choice }) =>
        setHelper(choices.find((one) => one.id === choice)?.name ?? null),
      (error) => setProblem(messageOf(error))
    )
  }, [agent.id, open])
  const act = async (method: "POST" | "DELETE", body: object = {}) => {
    setProblem("")
    try {
      setJob((await send<{ job: Job | null }>(method, url, body)).job)
    } catch (error) {
      setProblem(messageOf(error))
    }
  }
  if (!open && !job) return null
  const shown = tests.filter((t) => !t.kept_back)
  const kept = tests.filter((t) => t.kept_back)
  const messages =
    askedBy(shown, 4, times).messages + askedBy(kept, 2, times).messages
  const amount = Number(most)
  return (
    <section
      aria-label="Improve"
      className="grid min-w-0 gap-3 rounded-xl bg-well p-4 text-sm"
    >
      <div className="flex items-center gap-2">
        <h3 className="flex-1 font-semibold">Improve</h3>
        {!running && (
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            title="Close"
            aria-label="Close"
            onClick={() => {
              if (job) void act("DELETE")
              if (open) go(linkTo(agent.id, "tests"))
            }}
          >
            <XIcon />
          </Button>
        )}
      </div>
      {job ? (
        <>
          <Tries job={job} />
          {job.kept && (
            <p className={cn(job.kept.now < job.kept.before && "text-warn")}>
              Tests that were kept back: {job.kept.before} of {job.kept.of}{" "}
              tries passed before, {job.kept.now} now.
            </p>
          )}
          {job.by && !(job.known && job.cost !== null) && (
            <p className="text-warn">
              {job.known
                ? `What ${job.by} costs is not known, so the limit counts only the tests.`
                : job.cost !== null
                  ? "What the tests cost is not known, so the limit counts only the coding agent."
                  : "What this costs is not known, so the limit does not hold."}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <p
              role="status"
              className={cn(
                "flex-1",
                running && "shimmer motion-reduce:shimmer-none"
              )}
            >
              {running
                ? `${job.doing}…`
                : [job.why, job.best && `${NAMES[job.best]} did best`]
                    .filter(Boolean)
                    .join(". ")}
            </p>
            <span className="text-xs text-muted-foreground tabular-nums">
              {job.by && `${job.by}, `}${job.spent.toFixed(2)} of $
              {job.money.toFixed(2)}
            </span>
            {running ? (
              <Button
                variant="outline"
                size="sm"
                onClick={() => void act("DELETE")}
              >
                <SquareIcon /> Stop
              </Button>
            ) : (
              <>
                {job.best && (
                  <Button size="sm" onClick={() => dock.ask(agent.id)}>
                    Look at the changes
                  </Button>
                )}
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    void act("DELETE")
                    go(linkTo(agent.id, "tests", "improve"))
                  }}
                >
                  Again
                </Button>
              </>
            )}
          </div>
        </>
      ) : !shown.length ? (
        <p>
          {tests.length
            ? "All tests are kept back."
            : "This agent has no tests yet."}
        </p>
      ) : helper === null ? (
        <p>
          There is no coding agent on this computer. Add one under New agent
          first
        </p>
      ) : (
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault()
            void act("POST", { money: amount, times })
          }}
        >
          <div className="flex flex-wrap items-end gap-3">
            <TimesField value={times} onChange={setTimes} />
            <Field label="Limit in US dollars">
              {(id) => (
                <Input
                  id={id}
                  className="w-28"
                  type="number"
                  min="0.05"
                  max="20"
                  step="0.05"
                  value={most}
                  onChange={(e) => setMost(e.target.value)}
                />
              )}
            </Field>
            <Button type="submit" disabled={!helper || !(amount > 0)}>
              Start, up to {messages} messages
            </Button>
          </div>
          <p className="text-warn">
            {helper} changes a copy, and the tests run its code before you have
            read it.
          </p>
        </form>
      )}
      <Problem>{problem}</Problem>
    </section>
  )
}

function Tries({ job }: { job: Job }) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Change</TableHead>
          {["Tries passed", "Cost", "Time"].map((name) => (
            <TableHead key={name} className="text-right">
              {name}
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody className="tabular-nums">
        {job.tries.map((one) => (
          <TableRow key={one.name} className="align-top">
            <TableCell className="whitespace-normal">
              <span
                className={cn(
                  "font-medium",
                  job.best === one.name && "text-ok"
                )}
              >
                {NAMES[one.name]}
              </span>
              {[
                [one.when, one.what].filter(Boolean).join(": "),
                one.files.join(", "),
                one.why,
              ]
                .filter(Boolean)
                .map((line) => (
                  <span
                    key={line}
                    className="block text-xs wrap-anywhere text-muted-foreground"
                  >
                    {line}
                  </span>
                ))}
              {one.worse.map((message) => (
                <span
                  key={message}
                  className="block text-xs wrap-anywhere text-warn"
                >
                  Passed before: {message.slice(0, 100)}
                </span>
              ))}
              {one.name === job.best &&
                one.chance !== null &&
                one.chance > LIKELY && (
                  <span className="block text-xs text-warn">
                    This difference can be chance. More tries show more.
                  </span>
                )}
            </TableCell>
            <TableCell className="text-right">
              {one.result && `${one.result.good} of ${one.result.tries}`}
            </TableCell>
            <TableCell className="text-right">
              {one.result?.cost ? money(one.result.cost) : ""}
            </TableCell>
            <TableCell className="text-right">
              {one.result?.seconds != null && duration(one.result.seconds)}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
