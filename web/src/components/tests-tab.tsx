// Messages kept as tests of an agent, and what the replies must have.
import {
  ArrowRightLeftIcon,
  FileTextIcon,
  PaperclipIcon,
  PlayIcon,
  PlusIcon,
  SparklesIcon,
  Trash2Icon,
  XIcon,
} from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { Check, ConfirmInline, Field, Problem, Quiet } from "@/components/form"
import { ObjectForm } from "@/components/object-form"
import { PracticeAnswers } from "@/components/practice-answers"
import { MoreChecks } from "@/components/test-checks"
import { SuggestTests } from "@/components/suggest-tests"
import {
  PracticeButton,
  REAL,
  StopTrial,
  TestResults,
  useTrial,
} from "@/components/trial"
import { HarnessImprove } from "@/components/harness-improve"
import { ChooseSides, SideResults } from "@/components/two-sides"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { get, messageOf, of, send } from "@/lib/api"
import { MOST as MOST_FILES, takesFiles, wrongWith } from "@/lib/attachments"
import { dock } from "@/lib/dock"
import { go, linkTo } from "@/lib/route"
import { askedBy, caseOf, empty, typedOf, type Typed } from "@/lib/tests"
import type { Agent, Case, Judge } from "@/lib/types"
import { useWatched } from "@/lib/watched"

type Kept = {
  tests: Case[]
  version: string | null
  problem: string | null
  judge: Judge | null
}

/** The files that go with a message. They are kept in the agent's folder. */
function TestFiles(props: {
  files: (string | File)[]
  onChange?: (files: (string | File)[]) => void
}) {
  const { files, onChange } = props
  return (
    <ul
      aria-label="Files of the message"
      className="flex min-w-0 flex-wrap gap-2 sm:col-span-2"
    >
      {files.map((file, at) => {
        const path = typeof file === "string" ? file : file.name
        return (
          <li
            key={`${path} ${at}`}
            className="flex max-w-full min-w-0 items-center gap-2 rounded-lg bg-well p-1.5 text-xs"
          >
            <FileTextIcon className="size-4 shrink-0 text-muted-foreground" />
            <span className="min-w-0 truncate" title={path}>
              {path.split("/").at(-1)}
            </span>
            {onChange && (
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                aria-label={`Remove ${path} from the test`}
                title="Remove from the test"
                onClick={() => onChange(files.toSpliced(at, 1))}
              >
                <XIcon />
              </Button>
            )}
          </li>
        )
      })}
    </ul>
  )
}

/** Adds files to the message of a test. They are copied into the agent's folder when the tests are saved. */
function AddFiles(props: {
  agent: Agent
  files: (string | File)[]
  onChange: (files: (string | File)[]) => void
}) {
  const { agent, files, onChange } = props
  const picker = useRef<HTMLInputElement>(null)
  const [wrong, setWrong] = useState("")
  return (
    <div className="grid justify-items-start gap-1.5 sm:col-span-2">
      <input
        ref={picker}
        type="file"
        multiple
        hidden
        onChange={(e) => {
          const next = [...files, ...(e.target.files ?? [])]
          e.target.value = "" // so that the same one can be chosen again
          const problem =
            next.length > MOST_FILES
              ? `A message can have at most ${MOST_FILES} files`
              : wrongWith(
                  agent,
                  next.filter((f) => f instanceof File),
                  dock.fileBytes
                )
          setWrong(problem)
          if (!problem) onChange(next)
        }}
      />
      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={() => picker.current?.click()}
      >
        <PaperclipIcon /> Add files
      </Button>
      <Problem>{wrong}</Problem>
    </div>
  )
}

/** `chosen`: what to compare, a version or "change". "compare" leaves that open. */
export function TestsTab(props: { agent: Agent; chosen: string }) {
  const { agent, chosen } = props
  const { id } = agent
  const [kept, setKept] = useState<Kept | null>(null)
  useWatched(dock)
  // While a person changes them. Kept when another tab is opened.
  const typed = (dock.typing.get(`${id} tests`) as Typed[] | undefined) ?? null
  const setTyped = (next: Typed[] | null) =>
    dock.keepTyping(`${id} tests`, next)
  const [problem, setProblem] = useState("")
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [confirmRemove, setConfirmRemove] = useState<number | null>(null)
  const formRef = useRef<HTMLFormElement>(null)
  useEffect(() => {
    if (!dock.canEdit || !typed) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== "s" || e.shiftKey || e.altKey) return
      if (!(e.metaKey || e.ctrlKey)) return
      e.preventDefault()
      if (!saving) formRef.current?.requestSubmit()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [typed, saving])
  useEffect(() => {
    if (!saved) return
    const t = setTimeout(() => setSaved(false), 2500)
    return () => clearTimeout(t)
  }, [saved])
  const improve = useWatched(dock.improve(id))
  const { trial, problem: stuck, start, stop } = useTrial(id, improve.doing)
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
  const comparing = chosen && chosen !== "improve"
  const shown = typed ?? kept.tests.map(typedOf)
  const { messages } = askedBy(kept.tests)
  const change = (at: number, some: Partial<Typed>) =>
    setTyped(shown.map((t, i) => (i === at ? { ...t, ...some } : t)))
  return (
    <div className="h-full overflow-y-auto">
      <div className="grid max-w-4xl grid-cols-[minmax(0,1fr)] gap-4 p-4">
        {shown.length > 0 && (
          <p className="max-w-prose text-sm text-muted-foreground">{REAL}</p>
        )}
        {canEdit && shown.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            {trial?.running ? (
              <StopTrial
                onStop={() => void (improve.running ? improve.stop() : stop())}
              />
            ) : (
              <Button
                disabled={improve.running || !!typed}
                onClick={() => void start({ tests: true, changed: false })}
              >
                <PlayIcon /> Run{" "}
                {shown.length === 1 ? "the test" : `all ${shown.length} tests`}
                {messages > shown.length && `, ${messages} messages`}
              </Button>
            )}
            {typed && (
              <span className="text-xs text-warn">Save tests to run</span>
            )}
            {!trial?.running && kept.tests.some((t) => t.practice) && (
              <PracticeButton
                label="Practice"
                disabled={improve.running || !!typed}
                onClick={() => void start({ tests: true, practice: true })}
              />
            )}
            {!trial?.running && dock.kindOf(agent).code !== false && (
              <Button
                variant="outline"
                disabled={!!typed}
                title="A coding agent changes a copy until the tests pass"
                onClick={() => {
                  if (agent.framework === "deepagents")
                    return go(linkTo(id, "tests", "improve"))
                  dock.improve(id).show(true)
                  dock.ask(id)
                }}
              >
                <SparklesIcon /> Improve
              </Button>
            )}
            {!comparing && (
              <Button
                variant="outline"
                disabled={!!typed}
                onClick={() => go(linkTo(id, "tests", "compare"))}
              >
                <ArrowRightLeftIcon /> Compare
              </Button>
            )}
          </div>
        )}
        {canEdit && agent.framework === "deepagents" && !typed && (
          <HarnessImprove
            key={id}
            agent={agent}
            tests={kept.tests}
            open={chosen === "improve"}
          />
        )}
        {canEdit && comparing && shown.length > 0 && !typed && (
          <ChooseSides
            key={`${id} ${chosen}`}
            agent={agent}
            tests={kept.tests}
            begin={chosen}
            busy={!!trial?.running}
            onStart={(sides, times) =>
              void start({ tests: true, sides, times })
            }
            onAgents={(agents, times) =>
              void start({ tests: true, agents, times })
            }
            onClose={() => go(linkTo(id, "tests"))}
          />
        )}
        <Problem>{stuck}</Problem>
        {trial?.sides && (
          <section aria-label="Results" className="rounded-xl bg-well p-4">
            <SideResults agent={id} trial={trial} />
          </section>
        )}
        {trial?.tests && (
          <section aria-label="Results" className="rounded-xl bg-well p-4">
            <TestResults agent={id} trial={trial} />
          </section>
        )}
        <form
          ref={formRef}
          autoComplete="off"
          className="grid gap-3"
          onSubmit={async (e) => {
            e.preventDefault()
            setSaving(true)
            setProblem("")
            try {
              setKept(
                await send<Kept>("PUT", of(id, "/tests"), {
                  tests: await Promise.all(shown.map(caseOf)),
                  version: kept.version,
                })
              )
              setTyped(null)
              setSaved(true)
            } catch (error) {
              setProblem(messageOf(error))
            } finally {
              setSaving(false)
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
              and press Keep as test. That keeps the files of its message too.
            </p>
          )}
          {shown.map((t, i) => (
            <fieldset
              key={i}
              disabled={!canEdit}
              className="grid gap-3 rounded-xl bg-well p-4 sm:grid-cols-2"
            >
              <legend className="sr-only">Test {i + 1}</legend>
              {agent.fields.length > 0 && !t.before ? (
                <div
                  role="group"
                  aria-label="Message"
                  className="rounded-lg bg-well p-3 sm:col-span-2"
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
              {t.files && t.files.length > 0 && (
                <TestFiles
                  files={t.files}
                  onChange={
                    canEdit ? (files) => change(i, { files }) : undefined
                  }
                />
              )}
              {canEdit && takesFiles(agent) && (
                <AddFiles
                  agent={agent}
                  files={t.files ?? []}
                  onChange={(files) => change(i, { files })}
                />
              )}
              <Field
                label="The reply must have"
                note="Commas in between. Empty: must not fail"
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
              <MoreChecks
                agent={agent}
                judge={kept.judge}
                test={t}
                onChange={(some) => change(i, some)}
              />
              {t.practice && <PracticeAnswers agent={id} file={t.practice} />}
              <div className="text-sm sm:col-span-2">
                <Check
                  checked={Boolean(t.kept_back)}
                  onChange={(kept_back) => change(i, { kept_back })}
                >
                  <span title="The coding agent does not see this test">
                    Keep it back from coding agents
                  </span>
                </Check>
              </div>
              {canEdit &&
                (confirmRemove === i ? (
                  <div className="sm:col-span-2">
                    <ConfirmInline
                      label={`Remove test ${i + 1}?`}
                      verb="Remove"
                      onConfirm={() => {
                        setConfirmRemove(null)
                        setTyped(shown.filter((_, n) => n !== i))
                      }}
                      onCancel={() => setConfirmRemove(null)}
                    />
                  </div>
                ) : (
                  <Button
                    title="Remove"
                    aria-label={`Remove test ${i + 1}`}
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    className="justify-self-start text-muted-foreground"
                    onClick={() => setConfirmRemove(i)}
                  >
                    <Trash2Icon />
                  </Button>
                ))}
            </fieldset>
          ))}
          <Problem>{problem}</Problem>
          {canEdit && (
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setTyped([...shown, empty()])}
              >
                <PlusIcon /> Add a test
              </Button>
            </div>
          )}
          {canEdit && (typed || saved) && (
            <div
              role="status"
              className="sticky bottom-0 z-10 flex flex-wrap items-center gap-2 rounded-lg border bg-card px-4 py-3 shadow-panel"
            >
              {typed ? (
                <>
                  <p className="mr-auto text-sm font-medium">
                    Unsaved test changes
                  </p>
                  <Button
                    type="button"
                    variant="ghost"
                    disabled={saving}
                    onClick={() => {
                      setTyped(null)
                      setProblem("")
                    }}
                  >
                    Discard
                  </Button>
                  <Button type="submit" disabled={saving}>
                    {saving ? "Saving…" : "Save"}
                  </Button>
                </>
              ) : (
                <p className="text-sm text-ok">Saved</p>
              )}
            </div>
          )}
        </form>
        {canEdit && dock.kindOf(agent).code !== false && (
          <SuggestTests
            key={id}
            agent={id}
            onAdd={(tests) => setTyped([...shown, ...tests.map(typedOf)])}
          />
        )}
      </div>
    </div>
  )
}
