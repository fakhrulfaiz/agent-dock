// "Improve until the tests pass" in Ask: what it will do, how it goes, and what came of it.
import { SquareIcon, XIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Field, Problem } from "@/components/form"
import { REAL } from "@/components/trial"
import { Button } from "@/components/ui/button"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { get, of } from "@/lib/api"
import { dock } from "@/lib/dock"
import { MOST_ROUNDS } from "@/lib/improve"
import { askedBy } from "@/lib/tests"
import type { Agent, Case } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

export function ImproveCard(props: {
  agent: Agent
  helper: string // the coding agent
  busy: boolean // with something else
}) {
  const { agent, helper, busy } = props
  const it = useWatched(dock.improve(agent.id))
  const [tests, setTests] = useState<Case[] | null>(null)
  useEffect(() => {
    let current = true
    get<{ tests: Case[] }>(of(agent.id, "/tests")).then(
      (found) => current && setTests(found.tests),
      () => {}
    )
    return () => {
      current = false
    }
  }, [agent.id, agent.version])
  if (!it.open || !tests) return null
  const seen = tests.filter((t) => !t.kept_back)
  const kept = tests.filter((t) => t.kept_back)
  const { messages } = askedBy(seen, it.most + 1)
  const most = messages + askedBy(kept, 2).messages
  return (
    <section
      aria-label="Improve until the tests pass"
      className="grid gap-2.5 rounded-lg border bg-board p-3 text-sm"
    >
      <div className="flex items-center gap-2">
        <h4 className="flex-1 font-semibold">Improve until the tests pass</h4>
        {!it.running && (
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label="Close this"
            onClick={() => it.show(false)}
          >
            <XIcon />
          </Button>
        )}
      </div>
      {it.rounds.length > 0 && (
        <ol className="grid gap-1 tabular-nums">
          {it.rounds.map((round, i) => (
            <li key={i} className="flex flex-wrap gap-x-2">
              <span className="w-16 text-muted-foreground">
                {i ? `Round ${i}` : "Before"}
              </span>
              {round.of > 0 && (
                <span className={cn(round.helped && "text-ok")}>
                  {round.passed} of {round.of} pass
                </span>
              )}
              <span className="text-muted-foreground">{round.words}</span>
            </li>
          ))}
        </ol>
      )}
      {it.kept && (
        <p className={cn(it.kept.now < it.kept.before && "text-warn")}>
          Tests that were kept back: {it.kept.before} of {it.kept.of} passed
          before, {it.kept.now} pass now.
        </p>
      )}
      {it.running ? (
        <div className="flex items-center gap-2">
          <span
            role="status"
            className="flex-1 shimmer motion-reduce:shimmer-none"
          >
            {it.doing}…
          </span>
          <Button variant="outline" size="sm" onClick={() => void it.stop()}>
            <SquareIcon /> Stop
          </Button>
        </div>
      ) : it.ended ? (
        <div className="flex items-center gap-2">
          <p role="status" className="flex-1">
            {it.ended}.
          </p>
          <Button variant="outline" size="sm" onClick={() => it.again()}>
            Go on
          </Button>
        </div>
      ) : seen.length ? (
        <>
          <p className="text-xs text-muted-foreground">
            {helper} changes the copy, your tests run with it, and it hears what
            still fails. A change that does not help is taken back. You look at
            the result and save it, or not. Keep this page open.
          </p>
          <p className="text-xs text-warn">
            The tests run its code before you have read it. {REAL}
          </p>
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Rounds, at most">
              {(id) => (
                <NativeSelect
                  id={id}
                  value={it.most}
                  onChange={(e) => it.choose(Number(e.target.value))}
                >
                  {Array.from({ length: MOST_ROUNDS }, (_, i) => (
                    <NativeSelectOption key={i} value={i + 1}>
                      {i + 1}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              )}
            </Field>
            <Button
              disabled={busy}
              onClick={() => void it.start(kept.length > 0)}
            >
              Start, up to {most} messages
            </Button>
          </div>
        </>
      ) : (
        <p>
          {tests.length
            ? "All tests are kept back, so there is nothing to tell the coding agent."
            : "This agent has no tests yet."}
        </p>
      )}
      <Problem>{it.problem}</Problem>
    </section>
  )
}
