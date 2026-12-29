// What a person can do about a run: have the agent repaired, or keep its message as a test.
import { ListChecksIcon, WrenchIcon } from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { Field, Problem } from "@/components/form"
import {
  Compare,
  PracticeButton,
  StopTrial,
  useTrial,
} from "@/components/trial"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { messageOf, of, send } from "@/lib/api"
import { words } from "@/lib/tests"
import { dock } from "@/lib/dock"
import { linkTo } from "@/lib/route"
import type { Agent, WholeRun } from "@/lib/types"

/** The buttons, and what they open below the title of the run. */
export function useRunActions(agent: Agent, run: WholeRun | null) {
  const [open, setOpen] = useState<"" | "wrong" | "test" | "practice">("")
  if (
    !run ||
    !dock.canEdit ||
    dock.kindOf(agent).code === false ||
    !["completed", "input_required", "failed"].includes(run.status)
  )
    return { buttons: null, form: null }
  const failed = run.status === "failed"
  const toggle = (what: "wrong" | "test") => setOpen(open === what ? "" : what)
  return {
    buttons: (
      <>
        {failed ? (
          <RepairButton agent={agent} run={run} />
        ) : (
          <Button
            variant="outline"
            size="sm"
            aria-expanded={open === "wrong"}
            onClick={() => toggle("wrong")}
          >
            <WrenchIcon /> This is wrong
          </Button>
        )}
        <Button
          variant="outline"
          size="sm"
          aria-expanded={open === "test"}
          onClick={() => toggle("test")}
        >
          <ListChecksIcon /> Keep as test
        </Button>
        {run.practice && (
          <PracticeButton
            disabled={open === "practice"}
            onClick={() => setOpen("practice")}
          />
        )}
      </>
    ),
    form:
      open === "wrong" ? (
        <Wrong agent={agent} run={run} onDone={() => setOpen("")} />
      ) : open === "practice" ? (
        <Practice agent={agent} run={run} onClose={() => setOpen("")} />
      ) : open === "test" ? (
        <KeepTest agent={agent} run={run} />
      ) : null,
  }
}

/** Puts what happened into the request to the coding agent. A person reads it and sends it. */
async function repair(agent: Agent, run: { id: string }, wrong?: string) {
  const { text } = await send<{ text: string }>(
    "POST",
    of(agent.id, "/repair"),
    { run: run.id, wrong }
  )
  dock.begin(agent.id, text)
}

/** For a message that failed, in Runs and in the chat. */
export function RepairButton(props: { agent: Agent; run: { id: string } }) {
  const { agent, run } = props
  const [problem, setProblem] = useState("")
  return (
    <>
      <Problem>{problem}</Problem>
      <Button
        size="sm"
        title="Ask a coding agent for the reason"
        onClick={() =>
          repair(agent, run).catch((e) => setProblem(messageOf(e)))
        }
      >
        <WrenchIcon /> Repair
      </Button>
    </>
  )
}

function Wrong(props: { agent: Agent; run: WholeRun; onDone: () => void }) {
  const [wrong, setWrong] = useState("")
  const [problem, setProblem] = useState("")
  return (
    <form
      className="grid gap-2 rounded-lg bg-well p-3"
      onSubmit={async (e) => {
        e.preventDefault()
        try {
          await repair(props.agent, props.run, wrong.trim())
          props.onDone()
        } catch (error) {
          setProblem(messageOf(error))
        }
      }}
    >
      <Field label="What is wrong, or what should it do instead?">
        {(at) => (
          <Textarea
            id={at}
            autoFocus
            required
            rows={2}
            className="max-h-40 min-h-0 bg-card"
            value={wrong}
            onChange={(e) => setWrong(e.target.value)}
          />
        )}
      </Field>
      <Problem>{problem}</Problem>
      <Button type="submit" size="sm" className="justify-self-start">
        Write the request
      </Button>
    </form>
  )
}

/** Plays a run again with the answers it got then. It begins when this is shown. */
function Practice(props: { agent: Agent; run: WholeRun; onClose: () => void }) {
  const { agent, run } = props
  const { trial, problem, start, stop } = useTrial(agent.id)
  const [asked, setAsked] = useState(false)
  const begun = useRef(false)
  useEffect(() => {
    if (begun.current) return
    begun.current = true
    void start({ run: run.id, practice: true }).then(() => setAsked(true))
  })
  const shown = asked && trial?.run === run.id ? trial : null
  return (
    <section
      aria-label="Practice"
      className="grid justify-items-start gap-2 rounded-lg bg-well p-3"
    >
      <Problem>{problem}</Problem>
      {shown && (
        <div className="w-full">
          <Compare
            agent={agent.id}
            before={run}
            after={shown.results[0]}
            title="Practice"
          />
        </div>
      )}
      {shown?.running ? (
        <StopTrial onStop={() => void stop()} />
      ) : (
        <Button variant="ghost" size="sm" onClick={props.onClose}>
          Close
        </Button>
      )}
    </section>
  )
}

/** What the reply to a message must have, and the button that keeps it. */
export function KeepTest(props: { agent: Agent; run: { id: string } }) {
  const { id } = props.agent
  const [has, setHas] = useState("")
  const [lacks, setLacks] = useState("")
  const [problem, setProblem] = useState("")
  const [done, setDone] = useState(false)
  if (done)
    return (
      <p role="status" className="text-sm">
        Kept.{" "}
        <a
          className="text-primary underline underline-offset-3"
          href={linkTo(id, "tests")}
        >
          See all tests
        </a>
      </p>
    )
  return (
    <form
      autoComplete="off"
      className="grid gap-3 rounded-lg bg-well p-3 sm:grid-cols-2"
      onSubmit={async (e) => {
        e.preventDefault()
        try {
          await send("POST", of(id, "/tests"), {
            run: props.run.id,
            has: words(has),
            lacks: words(lacks),
          })
          setDone(true)
        } catch (error) {
          setProblem(messageOf(error))
        }
      }}
    >
      <Field
        label="The reply must have"
        note="Commas in between. Empty: must not fail"
      >
        {(at) => (
          <Input
            id={at}
            autoFocus
            className="bg-card"
            value={has}
            onChange={(e) => setHas(e.target.value)}
          />
        )}
      </Field>
      <Field label="And must not have">
        {(at) => (
          <Input
            id={at}
            className="bg-card"
            value={lacks}
            onChange={(e) => setLacks(e.target.value)}
          />
        )}
      </Field>
      <div className="grid gap-2 sm:col-span-2">
        <Problem>{problem}</Problem>
        <Button type="submit" size="sm" className="justify-self-start">
          Keep the test
        </Button>
      </div>
    </form>
  )
}
