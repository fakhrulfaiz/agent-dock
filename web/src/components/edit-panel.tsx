// One change of the picture: what to fill in, then the code it makes, then saved.
import { ArrowLeftIcon, XIcon } from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { Check, Field, Problem } from "@/components/form"
import { Diff } from "@/components/steps"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Textarea } from "@/components/ui/textarea"
import { ApiError, messageOf } from "@/lib/api"
import { changeOf } from "@/lib/diff"
import { dock } from "@/lib/dock"
import {
  keyOf,
  previewOf,
  saveEdit,
  shownFields,
  type EditAction,
  type Edited,
  type EditField,
  type Editing,
} from "@/lib/edits"
import { linkTo } from "@/lib/route"
import type { Agent } from "@/lib/types"

export function EditPanel(props: {
  agent: Agent
  actions: EditAction[]
  editing: Editing
  place: string // what is changed, in words
  onChange: (editing: Editing) => void
  onSaved: (edited: Edited, words: string) => void
  onClose: () => void
}) {
  const { agent, actions, editing, place } = props
  const action = actions.find((a) => a.id === editing.action) ?? actions[0]
  const { shown, now } = shownFields(action, editing.values)
  const [edited, setEdited] = useState<Edited | null>(null)
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  const panel = useRef<HTMLElement>(null)
  const title = action.label

  const ask = async (work: () => Promise<void>) => {
    setBusy(true)
    setProblem("")
    try {
      await work()
    } catch (error) {
      setProblem(messageOf(error))
      if (error instanceof ApiError && error.status === 409) setEdited(null)
    }
    setBusy(false)
  }
  const look = () =>
    ask(async () =>
      setEdited(await previewOf(agent.id, editing.at, action.id, now))
    )
  // Without anything to fill in, the change itself is the first thing to see.
  const direct = editing.look || !shown.length
  const started = useRef("")
  useEffect(() => {
    if (!direct || started.current === action.id) return
    started.current = action.id
    void look()
  })
  useEffect(() => {
    const first = panel.current?.querySelector<HTMLElement>(
      "form :is(input, textarea, select)"
    )
    ;(first ?? panel.current)?.focus({ preventScroll: true })
  }, [action.id])

  const unsaved = edited?.changes
    .map((c) => c.path)
    .find((path) => {
      const draft = dock.drafts.get(`${agent.id} ${path}`)
      return draft && draft.text !== draft.saved
    })
  const save = () =>
    ask(async () => {
      const done = await saveEdit(edited!, agent.id, editing.at, action.id, now)
      dock.dropFiles(
        agent.id,
        done.changes.map((c) => c.path)
      )
      props.onSaved(done, String(now.name ?? "") || place)
      await dock.refresh()
    })

  return (
    <aside
      ref={panel}
      tabIndex={-1}
      aria-label={title}
      className="from-right flex w-[min(26rem,46%)] shrink-0 flex-col border-l bg-card outline-none max-[860px]:absolute max-[860px]:inset-0 max-[860px]:z-10 max-[860px]:w-full"
    >
      <header className="flex items-start gap-2 border-b p-3">
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold">{title}</h3>
          {place && (
            <p className="truncate text-xs text-muted-foreground">{place}</p>
          )}
        </div>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Close"
          onClick={props.onClose}
        >
          <XIcon />
        </Button>
      </header>
      {actions.length > 1 && !edited && editing.at.includes(" → ") && (
        <div
          role="group"
          aria-label="What to do with this line"
          className="flex gap-1 border-b p-2"
        >
          {actions.map((a) => (
            <Button
              key={a.id}
              size="sm"
              variant={a === action ? "secondary" : "ghost"}
              aria-pressed={a === action}
              onClick={() => {
                setProblem("")
                props.onChange({ ...editing, action: a.id, look: false })
              }}
            >
              {a.label}
            </Button>
          ))}
        </div>
      )}
      {edited ? (
        <div key="code" className="from-right flex min-h-0 flex-1 flex-col">
          <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)] content-start gap-3 overflow-y-auto p-3">
            <p className="text-sm text-muted-foreground">
              {edited.changes.length > 1
                ? `This changes ${edited.changes.length} files.`
                : "This changes one file."}{" "}
              Nothing is saved yet.
            </p>
            {edited.note && (
              <p className="rounded-md bg-warn-wash p-2 text-sm text-warn">
                {edited.note}
              </p>
            )}
            {edited.changes.map((c) => (
              <Diff
                key={c.path}
                change={changeOf(c.path, c.before, c.after, !c.version)}
              />
            ))}
            {unsaved && (
              <p className="text-sm text-warn">
                {unsaved} has text in Code that is not saved. Save it there
                first.{" "}
                <a
                  className="underline underline-offset-3"
                  href={linkTo(agent.id, "code", unsaved)}
                >
                  Open it
                </a>
              </p>
            )}
            <Problem>{problem}</Problem>
          </div>
          <footer className="flex gap-2 border-t p-3">
            <Button
              autoFocus
              disabled={busy || Boolean(unsaved)}
              onClick={() => void save()}
            >
              {busy ? "Saving…" : "Save"}
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                setEdited(null)
                setProblem("")
                if (direct) props.onClose()
              }}
            >
              {direct ? (
                "Cancel"
              ) : (
                <>
                  <ArrowLeftIcon /> Back
                </>
              )}
            </Button>
          </footer>
        </div>
      ) : (
        <form
          autoComplete="off"
          className="flex min-h-0 flex-1 flex-col"
          onSubmit={(e) => {
            e.preventDefault()
            void look()
          }}
        >
          <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)] content-start gap-4 overflow-y-auto p-3">
            {action.note && (
              <p className="text-sm text-muted-foreground">{action.note}</p>
            )}
            {shown.map((field) => (
              <Control
                key={keyOf(field)}
                field={field}
                onChange={(value) =>
                  props.onChange({
                    ...editing,
                    look: false,
                    values: { ...editing.values, [keyOf(field)]: value },
                  })
                }
              />
            ))}
            {direct && busy && (
              <p className="text-sm text-muted-foreground">Reading the code…</p>
            )}
            <Problem>{problem}</Problem>
            {problem && (
              <a
                className="text-sm text-primary underline underline-offset-3"
                href={linkTo(
                  agent.id,
                  "code",
                  dock.bench(agent.id)?.offers?.file
                )}
              >
                Open the code
              </a>
            )}
          </div>
          {shown.length > 0 && (
            <footer className="border-t p-3">
              <Button type="submit" disabled={busy}>
                {busy ? "Writing the code…" : "Show the code"}
              </Button>
            </footer>
          )}
        </form>
      )}
    </aside>
  )
}

function Control(props: {
  field: EditField & { now: string | string[] }
  onChange: (value: string | string[]) => void
}) {
  const { field, onChange } = props
  const { type, label, note, required, choices, now } = field
  if (type === "tools") {
    const on = now as string[]
    // Tools of the agent's own code stay as they are; the note says so.
    return (
      <fieldset className="grid gap-2">
        <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
          {label}
        </legend>
        {choices.map(([value, name]) => (
          <Check
            key={value}
            checked={on.includes(value)}
            onChange={(yes) =>
              onChange(yes ? [...on, value] : on.filter((one) => one !== value))
            }
          >
            {name}
          </Check>
        ))}
        {note && <p className="text-xs text-muted-foreground">{note}</p>}
      </fieldset>
    )
  }
  const value = now as string
  if (type === "choice" && choices.length < 4 && choices.length > 1)
    return (
      <Few
        label={label}
        note={note}
        choices={choices}
        value={value}
        onChange={onChange}
      />
    )
  return (
    <Field label={required ? label : `${label} (optional)`} note={note}>
      {(id) =>
        type === "text" ? (
          <Textarea
            id={id}
            required={required}
            rows={6}
            value={value}
            onChange={(e) => onChange(e.target.value)}
          />
        ) : type === "choice" ? (
          <NativeSelect
            id={id}
            className="w-full"
            value={value}
            onChange={(e) => onChange(e.target.value)}
          >
            {choices.map(([one, name]) => (
              <NativeSelectOption key={one} value={one}>
                {name}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        ) : (
          <Input
            id={id}
            required={required}
            value={value}
            onChange={(e) => onChange(e.target.value)}
          />
        )
      }
    </Field>
  )
}

/** A few choices, all in sight. */
function Few(props: {
  label: string
  note: string
  choices: [string, string][]
  value: string
  onChange: (value: string) => void
}) {
  return (
    <fieldset>
      <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
        {props.label}
      </legend>
      <div className="grid gap-1">
        {props.choices.map(([value, name]) => (
          <label
            key={value}
            className="flex min-h-8 cursor-pointer items-center gap-2 rounded-md border px-2.5 text-sm transition-colors hover:border-input has-checked:border-primary has-checked:bg-accent has-focus-visible:ring-2 has-focus-visible:ring-ring"
          >
            <input
              type="radio"
              name={props.label}
              className="size-3.5 accent-primary outline-none"
              checked={value === props.value}
              onChange={() => props.onChange(value)}
            />
            {name}
          </label>
        ))}
      </div>
      {props.note && (
        <p className="mt-1.5 text-xs text-muted-foreground">{props.note}</p>
      )}
    </fieldset>
  )
}
