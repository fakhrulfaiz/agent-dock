// One change of the picture: what to fill in, then the code it makes, then saved.
import { ArrowLeftIcon, Maximize2Icon, PlusIcon, XIcon } from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { Check, Field, Problem } from "@/components/form"
import { Editor } from "@/components/code-editor"
import { StateWords } from "@/components/state-words"
import { Diff } from "@/components/steps"
import { StepInOut } from "@/components/trace-view"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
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
  sourcesOf,
  wordsFrom,
  type EditAction,
  type Edited,
  type EditField,
  type Editing,
  type Value,
  type Way,
} from "@/lib/edits"
import { linkTo } from "@/lib/route"
import type { Agent, Step } from "@/lib/types"
import { cn } from "@/lib/utils"

/** Puts text into the prompt or the code that was used last. */
type Insert = React.RefObject<{
  id: string
  put: (text: string) => void
} | null>
const MANY = 10 // choices, before they can be searched

export function EditPanel(props: {
  agent: Agent
  actions: EditAction[]
  editing: Editing
  place: string // what is changed, in words
  nameOf: (node: string) => string
  steps: Step[] // of the run that is shown
  run?: string | null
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
  const isLarge = action.fields.some((f) => /^(text|code)$/.test(f.type))
  const offers = dock.bench(agent.id)?.offers
  // A prompt or code needs room, and what it can use beside it.
  const text = shown.find((f) => f.words)
  const sources = offers ? sourcesOf(offers, editing, now) : []
  const words = offers && text && wordsFrom(offers, sources, editing.at)
  const hasWords = Boolean(words?.groups.length || words?.others.length)
  const insertRef: Insert = useRef(null)
  const own = offers && editing.at in offers.nodes ? editing.at : sources[0]
  const last = props.steps.findLast((s) => s.path === own)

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

  const content = (
    <>
      <header className="flex items-start gap-2 border-b p-3">
        <div className="min-w-0 flex-1">
          {isLarge ? (
            <DialogTitle className="text-sm font-semibold">{title}</DialogTitle>
          ) : (
            <h3 className="text-sm font-semibold">{title}</h3>
          )}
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
                change={changeOf(c.path, c.before, c.after ?? "", !c.version)}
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
          <div
            className={cn(
              "min-h-0 flex-1",
              isLarge
                ? cn(
                    "grid divide-x max-[860px]:block max-[860px]:overflow-y-auto",
                    hasWords
                      ? "grid-cols-[15rem_minmax(0,1fr)_17rem]"
                      : "grid-cols-[minmax(0,1fr)_17rem]"
                  )
                : "contents"
            )}
          >
            {isLarge && hasWords && words && text?.words && (
              <div className="min-h-0 overflow-y-auto p-3">
                <StateWords
                  words={{ ...words, nameOf: props.nameOf }}
                  as={text.words}
                  onPick={(word) => insertRef.current?.put(word)}
                />
              </div>
            )}
            <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)] content-start gap-4 overflow-y-auto p-3">
              {action.note && (
                <p className="text-sm text-muted-foreground">{action.note}</p>
              )}
              {shown.map((field) => (
                <Control
                  key={keyOf(field)}
                  field={field}
                  insertRef={insertRef}
                  isOnly={shown.filter((f) => f.words).length === 1}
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
                <p className="text-sm text-muted-foreground">
                  Reading the code…
                </p>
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
            {isLarge && (
              <div className="grid min-h-0 grid-cols-[minmax(0,1fr)] content-start gap-2 overflow-y-auto p-3">
                <h4 className="text-xs font-medium text-muted-foreground">
                  {own && last ? `${props.nameOf(own)}, last run` : "Last run"}
                </h4>
                {last && props.run ? (
                  <StepInOut
                    key={`${props.run} ${last.id}`}
                    agent={agent.id}
                    run={props.run}
                    step={last.id}
                  />
                ) : (
                  <p className="text-sm text-muted-foreground">Nothing yet</p>
                )}
              </div>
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
    </>
  )
  if (isLarge)
    return (
      <Dialog
        open
        // A press beside it does not throw away what was typed.
        disablePointerDismissal
        onOpenChange={(open) => {
          if (!open) props.onClose()
        }}
      >
        <DialogContent
          ref={panel as React.Ref<HTMLDivElement>}
          showCloseButton={false}
          className="flex h-[min(52rem,calc(100dvh-2rem))] flex-col gap-0 overflow-hidden p-0 sm:max-w-[min(80rem,calc(100%-3rem))]"
        >
          {content}
        </DialogContent>
      </Dialog>
    )
  return (
    <aside
      ref={panel}
      tabIndex={-1}
      aria-label={title}
      className="from-right flex w-[min(26rem,46%)] shrink-0 flex-col border-l bg-card outline-none max-[860px]:absolute max-[860px]:inset-0 max-[860px]:z-10 max-[860px]:w-full"
    >
      {content}
    </aside>
  )
}

function Control(props: {
  field: EditField & { now: Value }
  insertRef?: Insert
  isOnly?: boolean // the one prompt of its form
  onChange: (value: Value) => void
}) {
  const { field, onChange } = props
  const { type, label, note, required, choices, now } = field
  const [large, setLarge] = useState(false)
  const [search, setSearch] = useState("")
  const { insertRef } = props
  if (type === "tools") {
    const on = now as string[]
    // Tools of the agent's own code stay as they are; the note says so.
    return (
      <fieldset className="grid gap-2">
        <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
          {label}
        </legend>
        {choices.length > MANY && (
          <Input
            type="search"
            aria-label={`Search ${label}`}
            placeholder="Search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        )}
        <div className="grid max-h-72 gap-2 overflow-y-auto">
          {choices
            .filter(([, name]) =>
              name.toLowerCase().includes(search.trim().toLowerCase())
            )
            .map(([value, name]) => (
              <Check
                key={value}
                checked={on.includes(value)}
                onChange={(yes) =>
                  onChange(
                    yes ? [...on, value] : on.filter((one) => one !== value)
                  )
                }
              >
                {name}
              </Check>
            ))}
        </div>
        {note && <p className="text-xs text-muted-foreground">{note}</p>}
      </fieldset>
    )
  }
  if (type === "ways")
    return <Ways field={field} value={now as Way[]} onChange={onChange} />
  const value = now as string
  const editor = (
    <Editor
      path="new.py"
      text={value}
      onChange={onChange}
      onSave={() => setLarge(false)}
      onReady={(editor) => {
        if (insertRef && field.words)
          insertRef.current = editor && {
            id: field.name,
            put: (text) => editor.insert(text),
          }
      }}
    />
  )
  if (type === "code")
    return (
      <div role="group" aria-label={label} className="grid gap-1.5">
        <div className="flex items-center justify-between">
          <p className="text-xs font-medium text-muted-foreground">{label}</p>
          {!field.words && (
            <Large label={label} isOpen={large} onOpen={setLarge}>
              {editor}
            </Large>
          )}
        </div>
        <div
          className={cn(
            "flex resize-y overflow-hidden rounded-md bg-well",
            field.words ? "h-96" : "h-64"
          )}
        >
          {!large && editor}
        </div>
        {note && <p className="text-xs text-muted-foreground">{note}</p>}
      </div>
    )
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
          field.words ? (
            <Prompt
              id={id}
              isOnly={props.isOnly ?? false}
              required={required}
              value={value}
              insertRef={props.insertRef}
              onChange={onChange}
            />
          ) : (
            <div className="relative">
              <Textarea
                id={id}
                required={required}
                rows={6}
                className="pr-9"
                value={value}
                onChange={(e) => onChange(e.target.value)}
              />
              <div className="absolute top-1 right-1">
                <Large label={label} isOpen={large} onOpen={setLarge}>
                  <Textarea
                    aria-label={label}
                    autoFocus
                    className="h-full max-h-none resize-none border-0 text-base leading-relaxed"
                    value={value}
                    onChange={(e) => onChange(e.target.value)}
                  />
                </Large>
              </div>
            </div>
          )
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
          <>
            <Input
              id={id}
              required={required}
              list={choices.length ? `${id}-known` : undefined}
              value={value}
              onChange={(e) => onChange(e.target.value)}
            />
            {choices.length > 0 && (
              <datalist id={`${id}-known`}>
                {choices.map(([one]) => (
                  <option key={one} value={one} />
                ))}
              </datalist>
            )}
          </>
        )
      }
    </Field>
  )
}

/** A prompt, which fields of the state can be put into. */
function Prompt(props: {
  id: string
  isOnly: boolean // it gets all the room
  required: boolean
  value: string
  insertRef?: Insert
  onChange: (value: string) => void
}) {
  const { value, insertRef, onChange } = props
  const { id } = props
  const area = useRef<HTMLTextAreaElement>(null)
  const used = useRef(false) // before that, the place of the cursor says nothing
  const put = (text: string) => {
    const on = area.current!
    const [from, to] = used.current
      ? [on.selectionStart, on.selectionEnd]
      : [value.length, value.length]
    onChange(value.slice(0, from) + text + value.slice(to))
    requestAnimationFrame(() => {
      on.focus()
      on.setSelectionRange(from + text.length, from + text.length)
    })
  }
  useEffect(() => {
    if (!insertRef) return
    if (insertRef.current && insertRef.current.id !== id) return
    insertRef.current = { id, put }
    return () => {
      if (insertRef.current?.put === put) insertRef.current = null
    }
  })
  return (
    <Textarea
      ref={area}
      id={id}
      required={props.required}
      rows={props.isOnly ? 14 : 5}
      className={cn("text-base leading-relaxed", props.isOnly && "min-h-64")}
      onSelect={() => (used.current = true)}
      onFocus={() => {
        if (insertRef) insertRef.current = { id, put }
      }}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    />
  )
}

/** Room for a long prompt or for code. What is typed there is in the form at once. */
function Large(props: {
  label: string
  isOpen: boolean
  onOpen: (open: boolean) => void
  children: React.ReactNode
}) {
  return (
    <Dialog open={props.isOpen} onOpenChange={props.onOpen}>
      <DialogTrigger
        render={
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            aria-label={`Open ${props.label} large`}
            title="Open large"
          />
        }
      >
        <Maximize2Icon />
      </DialogTrigger>
      <DialogContent className="h-[min(52rem,calc(100dvh-2rem))] grid-rows-[auto_minmax(0,1fr)_auto] sm:max-w-[min(64rem,calc(100%-4rem))]">
        <DialogTitle>{props.label}</DialogTitle>
        <div className="flex min-h-0 overflow-hidden rounded-md bg-well">
          {props.children}
        </div>
        <DialogClose
          render={<Button type="button" className="justify-self-end" />}
        >
          Done
        </DialogClose>
      </DialogContent>
    </Dialog>
  )
}

/** The ways out of a router, each with what leads there. */
function Ways(props: {
  field: EditField
  value: Way[]
  onChange: (value: Way[]) => void
}) {
  const { field, value, onChange } = props
  const { ask, choices } = field
  const set = (at: number, change: Partial<Way>) =>
    onChange(value.map((way, i) => (i === at ? { ...way, ...change } : way)))
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
        {field.label}
      </legend>
      {value.map((way, i) => {
        const called = way.name || `way ${i + 1}`
        return (
          <div
            key={i}
            role="group"
            aria-label={called}
            className="grid gap-2 rounded-md bg-well p-2"
          >
            <div className="flex gap-2">
              <Input
                required
                aria-label={`Name of ${called}`}
                placeholder="Name, such as refund"
                value={way.name}
                onChange={(e) => set(i, { name: e.target.value })}
              />
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label={`Remove ${called}`}
                disabled={value.length === 1}
                onClick={() => onChange(value.filter((_, at) => at !== i))}
              >
                <XIcon />
              </Button>
            </div>
            {ask && (
              <div className="flex gap-2">
                {ask === "test" && (
                  <NativeSelect
                    className="w-28 shrink-0"
                    aria-label={`Rule for ${called}`}
                    value={way.test ?? "contains"}
                    onChange={(e) => set(i, { test: e.target.value })}
                  >
                    <NativeSelectOption value="contains">
                      contains
                    </NativeSelectOption>
                    <NativeSelectOption value="is">is</NativeSelectOption>
                  </NativeSelect>
                )}
                <Input
                  required
                  aria-label={
                    ask === "test"
                      ? `Words for ${called}`
                      : `When to take ${called}`
                  }
                  placeholder={
                    ask === "test" ? "Words" : "When to take it, for the model"
                  }
                  value={way.text ?? ""}
                  onChange={(e) => set(i, { text: e.target.value })}
                />
              </div>
            )}
            <label className="flex items-center gap-2 text-xs text-muted-foreground">
              <span className="shrink-0">goes to</span>
              <NativeSelect
                className="w-full"
                value={way.to}
                onChange={(e) => set(i, { to: e.target.value })}
              >
                {choices.map(([one, name]) => (
                  <NativeSelectOption key={one} value={one}>
                    {name}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </label>
          </div>
        )
      })}
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="justify-self-start"
        onClick={() =>
          onChange([...value, { name: "", to: choices[0]?.[0] ?? "" }])
        }
      >
        <PlusIcon /> Add a way out
      </Button>
      {field.note && (
        <p className="text-xs text-muted-foreground">{field.note}</p>
      )}
    </fieldset>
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
            className="flex min-h-8 cursor-pointer items-center gap-2 rounded-md border border-transparent bg-well px-2.5 text-sm transition-colors hover:border-input has-checked:border-primary has-checked:bg-accent has-focus-visible:ring-2 has-focus-visible:ring-ring"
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
