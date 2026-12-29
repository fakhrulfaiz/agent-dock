// Tests that a coding agent suggests. A person chooses which of them go among the tests, and saves those.
import { SparklesIcon, SquareIcon } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Check, Field, Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { get, messageOf, of, send } from "@/lib/api"
import type { Case } from "@/lib/types"

type Job = {
  running: boolean
  why: string // there are no tests
  by: string // the coding agent and its model
  cost: number | null // US dollars, when known
  tests: { why: string; test: Case }[]
}
type Who = { choices: { id: string; name: string }[]; choice: string | null }

/** What a test checks, in a line. */
function checksOf(t: Case) {
  const list = (words: string[]) => words.join(", ")
  return [
    t.has.length && `Must say ${list(t.has)}`,
    t.lacks.length && `must not say ${list(t.lacks)}`,
    t.uses?.length && `must run ${list(t.uses)}`,
    t.avoids?.length && `must not run ${list(t.avoids)}`,
    t.returns && `must return ${JSON.stringify(t.returns)}`,
    t.judge && `a model checks: ${t.judge}`,
  ]
    .filter(Boolean)
    .join("; ")
    .replace(/^m/, "M")
}

export function SuggestTests(props: {
  agent: string
  onAdd: (tests: Case[]) => void
}) {
  const { agent, onAdd } = props
  const [open, setOpen] = useState(false)
  const [job, setJob] = useState<Job | null>(null)
  const [who, setWho] = useState<Who | null>(null)
  const [wish, setWish] = useState("")
  const [left, setLeft] = useState<number[]>([]) // not wanted, by place
  const [problem, setProblem] = useState("")
  const url = of(agent, "/tests/suggested")
  const look = useCallback(
    () =>
      get<{ job: Job | null }>(url).then(
        (found) => setJob(found.job),
        (error) => setProblem(messageOf(error))
      ),
    [url]
  )
  const going = job?.running
  useEffect(() => {
    void look()
    if (!going) return
    const timer = setInterval(() => void look(), 1000)
    return () => clearInterval(timer)
  }, [look, going])
  useEffect(() => {
    if (open)
      get<Who>(of(agent, "/ask")).then(setWho, (error) =>
        setProblem(messageOf(error))
      )
  }, [agent, open])

  const act = async (method: "POST" | "DELETE", body: object = {}) => {
    setProblem("")
    try {
      setJob((await send<{ job: Job | null }>(method, url, body)).job)
      return true
    } catch (error) {
      setProblem(messageOf(error))
      return false
    }
  }
  const start = async () => {
    setLeft([])
    await act("POST", { wish })
  }
  const close = async () => {
    setOpen(false)
    if (job) await act("DELETE")
  }

  if (!open && !job)
    return (
      <Button
        type="button"
        variant="outline"
        className="justify-self-start"
        onClick={() => setOpen(true)}
      >
        <SparklesIcon /> Suggest tests
      </Button>
    )
  const chosen = job?.tests.filter((_, i) => !left.includes(i)) ?? []
  const name = who?.choices.find((c) => c.id === who.choice)?.name
  return (
    <section
      aria-label="Suggested tests"
      className="grid gap-4 rounded-xl bg-well p-4"
    >
      {job?.running ? (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <Spinner className="motion-reduce:animate-none" />
          <span role="status">
            {job.by.split(",")[0] || "The coding agent"} reads the code
          </span>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void act("DELETE")}
          >
            <SquareIcon /> Stop
          </Button>
        </div>
      ) : job?.tests.length ? (
        <>
          <ul className="grid gap-3">
            {job.tests.map(({ why, test }, i) => (
              <li key={i}>
                <Check
                  checked={!left.includes(i)}
                  onChange={(yes) =>
                    setLeft(yes ? left.filter((n) => n !== i) : [...left, i])
                  }
                >
                  <span className="grid min-w-0 gap-0.5 wrap-anywhere">
                    <span className="line-clamp-3">{test.message}</span>
                    {[why, checksOf(test)].filter(Boolean).map((line) => (
                      <span
                        key={line}
                        className="text-xs text-muted-foreground"
                      >
                        {line}
                      </span>
                    ))}
                  </span>
                </Check>
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              disabled={!chosen.length}
              onClick={() => {
                onAdd(chosen.map((one) => one.test))
                void close()
              }}
            >
              Add {chosen.length === 1 ? "1 test" : `${chosen.length} tests`}
            </Button>
            <Button type="button" variant="ghost" onClick={() => void close()}>
              Drop them
            </Button>
            <span className="text-xs text-muted-foreground">
              {job.by}
              {job.cost !== null && `, $${job.cost.toFixed(2)}`}
            </span>
          </div>
        </>
      ) : (
        <>
          {job && <Problem>{job.why}</Problem>}
          <Field label="What matters most (optional)">
            {(id) => (
              <Textarea
                id={id}
                rows={2}
                maxLength={2000}
                className="max-h-40 min-h-0 bg-card"
                placeholder="It must never promise a refund"
                value={wish}
                onChange={(e) => setWish(e.target.value)}
              />
            )}
          </Field>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              disabled={!who?.choice}
              onClick={() => void start()}
            >
              <SparklesIcon /> {job ? "Try again" : "Suggest"}
            </Button>
            <Button type="button" variant="ghost" onClick={() => void close()}>
              Cancel
            </Button>
            <span className="text-xs text-muted-foreground">
              {name
                ? `${name} reads the code, for at most $0.25`
                : who &&
                  "There is no coding agent on this computer. Add one under New agent first"}
            </span>
          </div>
        </>
      )}
      <Problem>{problem}</Problem>
    </section>
  )
}
