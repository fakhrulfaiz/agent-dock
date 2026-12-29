// Trying a change of a coding agent before it is saved: the message it is about, and the tests.
import { ArrowRightLeftIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Problem } from "@/components/form"
import { KeepTest } from "@/components/run-actions"
import {
  Compare,
  PracticeButton,
  REAL,
  StopTrial,
  TestResults,
  useTrial,
} from "@/components/trial"
import { Button } from "@/components/ui/button"
import { get, of } from "@/lib/api"
import { lineOf } from "@/lib/objects"
import { go, linkTo } from "@/lib/route"
import type { Agent, Case, Trial, WholeRun } from "@/lib/types"

export function TryChange(props: {
  agent: Agent
  run: string | null // the run that the request was about
  onTell: (words: string) => void // writes to the coding agent
}) {
  const { id } = props.agent
  const { trial, problem, start, stop } = useTrial(id)
  const [before, setBefore] = useState<WholeRun | null>(null)
  const [tests, setTests] = useState(0)
  const [tried, setTried] = useState(false) // what was tried before is of another change
  const [keeping, setKeeping] = useState(false)
  useEffect(() => {
    let current = true
    if (props.run)
      get<WholeRun>(of(id, `/runs/${encodeURIComponent(props.run)}`)).then(
        (one) => current && setBefore(one),
        () => {} // it is gone: then there is nothing to try again
      )
    get<{ tests: Case[] }>(of(id, "/tests")).then(
      (found) => current && setTests(found.tests.length),
      () => {}
    )
    return () => {
      current = false
    }
  }, [id, props.run])
  if (!before && !tests) return null
  const going = trial?.running
  const shown = trial && trial.changed && (tried || going) ? trial : null
  const again = (what: {
    run?: string
    tests?: boolean
    practice?: boolean
  }) => {
    setTried(true)
    setKeeping(false)
    void start({ ...what, changed: true })
  }
  return (
    <section
      aria-label="Try the change"
      className="grid grid-cols-[minmax(0,1fr)] gap-2.5 rounded-lg bg-well p-3"
    >
      <h4 className="text-sm font-semibold">Try it before you save it</h4>
      <p className="text-xs text-muted-foreground">{REAL}</p>
      <div className="flex flex-wrap gap-2">
        {going ? (
          <StopTrial onStop={() => void stop()} />
        ) : (
          <>
            {before && (
              <Button
                variant="outline"
                size="sm"
                title={lineOf(before.message)}
                onClick={() => again({ run: before.id })}
              >
                Try the same message
              </Button>
            )}
            {before?.practice && (
              <PracticeButton
                onClick={() => again({ run: before.id, practice: true })}
              />
            )}
            {tests > 0 && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => again({ tests: true })}
              >
                Run {tests === 1 ? "the test" : `all ${tests} tests`}
              </Button>
            )}
            {tests > 0 && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => go(linkTo(id, "tests", "change"))}
              >
                <ArrowRightLeftIcon /> Compare
              </Button>
            )}
          </>
        )}
      </div>
      <Problem>{problem}</Problem>
      {shown?.tests && <TestResults agent={id} trial={shown} />}
      {shown && !shown.tests && before && (
        <Compare agent={id} before={before} after={shown.results[0]} />
      )}
      {shown && !going && (
        <div className="flex flex-wrap gap-2">
          {notRight(shown) && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => props.onTell(notRight(shown))}
            >
              It is not right yet
            </Button>
          )}
          {!shown.tests && before && !keeping && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => setKeeping(true)}
            >
              Keep as test
            </Button>
          )}
        </div>
      )}
      {keeping && before && <KeepTest agent={props.agent} run={before} />}
    </section>
  )
}

/** What the coding agent has to know of a try. */
function notRight({ tests, results }: Trial) {
  if (tests) {
    const bad = results.filter(
      (r) => !r.passed && r.state !== "cancelled" && !r.kept_back
    )
    return bad.length
      ? `With your change these tests do not pass:\n\n${bad.map((r) => `- "${r.message}": ${r.why}`).join("\n")}\n\nRepair it.`
      : ""
  }
  const [r] = results
  if (r.state === "cancelled") return ""
  return r.state === "failed"
    ? `With your change the same message fails:\n<<<\n${r.output}\n>>>\nRepair it.`
    : `With your change the reply to the same message is:\n<<<\n${r.output}\n>>>\nThat is not right yet, because `
}
