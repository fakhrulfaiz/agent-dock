// Messages kept as tests of an agent, and what the replies must have.
import { PlayIcon, PlusIcon, Trash2Icon } from "lucide-react"
import { useEffect, useState } from "react"

import { Field, Problem, Quiet } from "@/components/form"
import { ObjectForm } from "@/components/object-form"
import { REAL, StopTrial, TestResults, useTrial } from "@/components/trial"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { linkTo } from "@/lib/route"
import { words } from "@/lib/tests"
import type { Agent, Case } from "@/lib/types"
import { useWatched } from "@/lib/watched"

type Kept = { tests: Case[]; version: string | null; problem: string | null }
/** As typed: the words with commas in between. */
type Typed = { message: string; has: string; lacks: string; before?: string }

const typedOf = (c: Case): Typed => ({
  ...c,
  has: c.has.join(", "),
  lacks: c.lacks.join(", "),
})
const caseOf = (t: Typed): Case => ({
  ...t,
  has: words(t.has),
  lacks: words(t.lacks),
})

export function TestsTab({ agent }: { agent: Agent }) {
  const { id } = agent
  const [kept, setKept] = useState<Kept | null>(null)
  useWatched(dock)
  // While a person changes them. Kept when another tab is opened.
  const typed = (dock.typing.get(`${id} tests`) as Typed[] | undefined) ?? null
  const setTyped = (next: Typed[] | null) =>
    dock.keepTyping(`${id} tests`, next)
  const [problem, setProblem] = useState("")
  const { trial, problem: stuck, start, stop } = useTrial(id)
  useEffect(() => {
    let current = true
    get<Kept>(of(id, "/tests")).then(
      (found) => current && setKept(found),
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [id])
  if (!kept) return <Quiet>{problem || "Loading…"}</Quiet>
  if (kept.problem)
    return (
      <Quiet>
        {kept.problem}{" "}
        <a
          className="text-primary underline underline-offset-3"
          href={linkTo(id, "code", "tests.yaml")}
        >
          Open the file
        </a>
      </Quiet>
    )
  const { canEdit } = dock
  const shown = typed ?? kept.tests.map(typedOf)
  const change = (at: number, some: Partial<Typed>) =>
    setTyped(shown.map((t, i) => (i === at ? { ...t, ...some } : t)))
  return (
    <div className="h-full overflow-y-auto">
      <div className="grid max-w-4xl gap-4 p-4">
        <p className="max-w-prose text-sm text-muted-foreground">
          Messages that {agent.name} must always answer well. Run them after a
          change to see whether something else broke. {REAL}
        </p>
        {canEdit && shown.length > 0 && !typed && (
          <div className="flex flex-wrap items-center gap-2">
            {trial?.running ? (
              <StopTrial onStop={() => void stop()} />
            ) : (
              <Button
                onClick={() => void start({ tests: true, changed: false })}
              >
                <PlayIcon /> Run{" "}
                {shown.length === 1 ? "the test" : `all ${shown.length} tests`}
              </Button>
            )}
          </div>
        )}
        <Problem>{stuck}</Problem>
        {trial?.tests && (
          <section
            aria-label="Results"
            className="rounded-xl border bg-board p-4"
          >
            <TestResults trial={trial} />
          </section>
        )}
        <form
          autoComplete="off"
          className="grid gap-3"
          onSubmit={async (e) => {
            e.preventDefault()
            try {
              setKept(
                await send<Kept>("PUT", of(id, "/tests"), {
                  tests: shown.map(caseOf),
                  version: kept.version,
                })
              )
              setTyped(null)
              setProblem("")
            } catch (error) {
              setProblem(messageOf(error))
            }
          }}
        >
          {!shown.length && (
            <p className="text-sm">
              No tests yet. Add one here, or open a run under{" "}
              <a
                className="text-primary underline underline-offset-3"
                href={linkTo(id, "runs")}
              >
                Runs
              </a>{" "}
              and press Keep as test.
            </p>
          )}
          {shown.map((t, i) => (
            <fieldset
              key={i}
              disabled={!canEdit}
              className="grid gap-3 rounded-xl border bg-board p-4 sm:grid-cols-2"
            >
              <legend className="sr-only">Test {i + 1}</legend>
              {agent.fields.length > 0 && !t.before ? (
                <div
                  role="group"
                  aria-label="Message"
                  className="rounded-lg border p-3 sm:col-span-2"
                >
                  <ObjectForm
                    fields={agent.fields}
                    value={t.message}
                    onChange={(message) => change(i, { message })}
                  />
                </div>
              ) : (
                <Field
                  label="Message"
                  className="sm:col-span-2"
                  note={
                    t.before
                      ? "With what was said before it in its conversation"
                      : ""
                  }
                >
                  {(at) => (
                    <Textarea
                      id={at}
                      required
                      rows={2}
                      className="max-h-40 min-h-0 bg-card"
                      value={t.message}
                      onChange={(e) => change(i, { message: e.target.value })}
                    />
                  )}
                </Field>
              )}
              <Field
                label="The reply must have"
                note="Words, with commas in between. Empty: it only must not fail"
              >
                {(at) => (
                  <Input
                    id={at}
                    value={t.has}
                    onChange={(e) => change(i, { has: e.target.value })}
                  />
                )}
              </Field>
              <Field label="And must not have">
                {(at) => (
                  <Input
                    id={at}
                    value={t.lacks}
                    onChange={(e) => change(i, { lacks: e.target.value })}
                  />
                )}
              </Field>
              {canEdit && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="justify-self-start text-muted-foreground"
                  onClick={() => setTyped(shown.filter((_, n) => n !== i))}
                >
                  <Trash2Icon /> Remove
                </Button>
              )}
            </fieldset>
          ))}
          <Problem>{problem}</Problem>
          {canEdit && (
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() =>
                  setTyped([...shown, { message: "", has: "", lacks: "" }])
                }
              >
                <PlusIcon /> Add a test
              </Button>
              {typed && (
                <>
                  <Button type="submit">Save</Button>
                  <Button
                    type="button"
                    variant="ghost"
                    onClick={() => {
                      setTyped(null)
                      setProblem("")
                    }}
                  >
                    Undo changes
                  </Button>
                </>
              )}
            </div>
          )}
        </form>
      </div>
    </div>
  )
}
