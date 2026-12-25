// Messages kept as tests of an agent, and what the replies must have.
import {
  FileTextIcon,
  PaperclipIcon,
  PlayIcon,
  PlusIcon,
  Trash2Icon,
  XIcon,
} from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { Field, Problem, Quiet } from "@/components/form"
import { ObjectForm } from "@/components/object-form"
import { REAL, StopTrial, TestResults, useTrial } from "@/components/trial"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { get, messageOf, of, send } from "@/lib/api"
import {
  inBase64,
  MOST as MOST_FILES,
  takesFiles,
  wrongWith,
} from "@/lib/attachments"
import { dock } from "@/lib/dock"
import { linkTo } from "@/lib/route"
import { words } from "@/lib/tests"
import type { Agent, Case } from "@/lib/types"
import { useWatched } from "@/lib/watched"

type Kept = { tests: Case[]; version: string | null; problem: string | null }
/** As typed: the words with commas in between, and files that are not in the agent's folder yet. */
type Typed = Omit<Case, "has" | "lacks" | "files"> & {
  has: string
  lacks: string
  files?: (string | File)[]
}

const typedOf = (c: Case): Typed => ({
  ...c,
  has: c.has.join(", "),
  lacks: c.lacks.join(", "),
})
const caseOf = async (t: Typed) => ({
  ...t,
  has: words(t.has),
  lacks: words(t.lacks),
  ...(t.files
    ? {
        files: await Promise.all(
          t.files.map(async (f) =>
            f instanceof File ? { name: f.name, data: await inBase64(f) } : f
          )
        ),
      }
    : {}),
})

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
            className="flex max-w-full min-w-0 items-center gap-2 rounded-lg border bg-background p-1.5 text-xs"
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
            <TestResults agent={id} trial={trial} />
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
                  tests: await Promise.all(shown.map(caseOf)),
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
              and press Keep as test. That keeps the files of its message too.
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
                  title="Remove"
                  aria-label="Remove"
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  className="justify-self-start text-muted-foreground"
                  onClick={() => setTyped(shown.filter((_, n) => n !== i))}
                >
                  <Trash2Icon />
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
