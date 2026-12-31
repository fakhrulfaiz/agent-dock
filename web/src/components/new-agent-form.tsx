import {
  ArrowDownIcon,
  ArrowUpIcon,
  FolderIcon,
  CopyIcon,
  LinkIcon,
  FolderInputIcon,
  GitBranchIcon,
  NotebookIcon,
  PlusIcon,
  Undo2Icon,
  XIcon,
} from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { Card, Check, Field, Problem } from "@/components/form"
import { BrandIcon, BrandIcons } from "@/components/brand-icon"
import { Elsewhere } from "@/components/elsewhere"
import { FolderField, Path } from "@/components/folder-field"
import { Naming } from "@/components/naming"
import { SignInTo } from "@/components/account"
import { Install } from "@/components/programs"
import { Repository } from "@/components/repository"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Textarea } from "@/components/ui/textarea"
import { get, messageOf, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { graphPicture, isEnd } from "@/lib/layout"
import {
  emptyAgent,
  FOLDER,
  idFrom,
  inFolder,
  newJob,
  newMember,
  requestOf,
  tokenOf,
  TOOLS,
  type NewAgent,
} from "@/lib/new-agent"
import { go, linkTo } from "@/lib/route"
import { CHATS, CREWS, type Template } from "@/lib/templates"
import type { Program, Starter } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

type Part = {
  form: NewAgent
  starter: Starter
  set: (change: Partial<NewAgent>) => void
}

export function NewAgentForm() {
  const { starters } = useWatched(dock)
  const [empty] = useState(() => emptyAgent(starters))
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  const form = dock.newAgent ?? empty
  const set = (change: Partial<NewAgent>) => {
    dock.fill({ ...(dock.newAgent ?? empty), ...change })
  }
  const starter = starters.find((s) => s.id === form.kind)
  const coding = starter?.form === "coding"
  const [programs, setPrograms] = useState<Program[]>([])
  const [secret, setSecret] = useState("") // an API key; never kept with the form
  useEffect(() => {
    if (!coding) return
    get<{ programs: Program[] }>("/programs").then(
      (found) => setPrograms(found.programs),
      (error) => setProblem(messageOf(error))
    )
  }, [coding])
  const program = coding && programs.find((p) => p.id === form.program)
  return (
    <div className="h-full overflow-y-auto">
      <form
        autoComplete="off"
        className="grid max-w-3xl gap-6 p-6"
        onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true)
          setProblem("")
          try {
            if (program && program.key && form.withKey && secret.trim())
              await send("PUT", `/keys/${form.keyName || program.key}`, {
                value: secret,
              })
            const token = starter?.form === "address" && !!secret.trim()
            if (token)
              await send("PUT", `/keys/${tokenOf(form)}`, { value: secret })
            const { id } = await send<{ id: string }>(
              "POST",
              form.kind === FOLDER ? "/bring" : "/agents",
              form.kind === FOLDER && form.from === "notebook" && form.notebook
                ? {
                    id: form.id,
                    name: form.name,
                    notebook: {
                      name: form.notebook.name,
                      text: await form.notebook.text(),
                    },
                  }
                : requestOf(form, starter, token)
            )
            await dock.refresh()
            go(linkTo(id, starter?.blank ? "code" : undefined))
            dock.fill(null)
          } catch (error) {
            setProblem(messageOf(error))
          }
          setBusy(false)
        }}
      >
        <div>
          <h1 className="text-xl font-semibold tracking-tight">New agent</h1>
        </div>
        <Kinds
          starters={starters}
          value={form.kind}
          onFolder={() => {
            setProblem("")
            set({ kind: FOLDER })
          }}
          onChange={(next) => {
            setProblem("")
            setSecret("")
            // Another kind may not have this provider.
            const same = next.providers.some((p) => p.id === form.provider)
            const first = next.providers[0]
            set({
              kind: next.id,
              values: {},
              ticked: null,
              ...(!same &&
                first && {
                  provider: first.id,
                  model: first.model,
                  key: first.key,
                }),
            })
          }}
        />
        <Card title="About">
          <Naming value={form} onChange={set} />
          {form.kind !== FOLDER && (
            <Field label="Description">
              {(id) => (
                <Input
                  id={id}
                  maxLength={500}
                  value={form.description}
                  onChange={(e) => set({ description: e.target.value })}
                />
              )}
            </Field>
          )}
        </Card>
        {form.kind === FOLDER && (
          <Card
            title="Your code"
            note="Once set up, its code runs as you. Only bring in code you trust."
          >
            <fieldset>
              <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
                Where it is
              </legend>
              <div className="grid gap-2 sm:grid-cols-3">
                {(["folder", "git", "notebook"] as const).map((from) => (
                  <Pick
                    key={from}
                    name="from"
                    checked={form.from === from}
                    onChange={() => set({ from })}
                    className="h-11 items-center gap-2.5 px-3"
                  >
                    {from === "git" ? (
                      <GitBranchIcon aria-hidden className="size-4" />
                    ) : from === "notebook" ? (
                      <NotebookIcon aria-hidden className="size-4" />
                    ) : (
                      <FolderIcon aria-hidden className="size-4" />
                    )}
                    <span className="text-sm font-medium">
                      {from === "git"
                        ? "A Git address"
                        : from === "notebook"
                          ? "A notebook"
                          : "A folder here"}
                    </span>
                  </Pick>
                ))}
              </div>
            </fieldset>
            {form.from === "git" ? (
              <Repository form={form} set={set} />
            ) : form.from === "notebook" ? (
              <NotebookPart form={form} set={set} />
            ) : (
              <Field label="Folder">
                {(id) => (
                  <FolderField
                    id={id}
                    required
                    value={form.source}
                    onChange={(source) => set({ source })}
                    empty="Choose a folder or type its path."
                  />
                )}
              </Field>
            )}
            {form.from === "folder" && (
              <fieldset>
                <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
                  Its files
                </legend>
                <div className="grid gap-2 sm:grid-cols-2">
                  {([false, true] as const).map((stays) => (
                    <Pick
                      key={String(stays)}
                      name="stays"
                      checked={form.stays === stays}
                      onChange={() => set({ stays })}
                      className="h-11 items-center gap-2.5 px-3"
                    >
                      {stays ? (
                        <LinkIcon aria-hidden className="size-4" />
                      ) : (
                        <CopyIcon aria-hidden className="size-4" />
                      )}
                      <span className="text-sm font-medium">
                        {stays ? "Use this folder" : "Copy"}
                      </span>
                    </Pick>
                  ))}
                </div>
              </fieldset>
            )}
            <p className="text-sm text-muted-foreground">
              {form.from === "folder" && form.stays
                ? "Changes you save in Agent dock change the files in this folder."
                : "Copied without keys, .env and hidden files."}
            </p>
          </Card>
        )}
        {starter?.form === "prompt" && (
          <Card title="Prompt, model and tools">
            <ChatPart form={form} starter={starter} set={set} />
          </Card>
        )}
        {starter?.form === "template" && (
          <Card title={starter.architecture}>
            <TemplatePart form={form} starter={starter} set={set} />
          </Card>
        )}
        {starter?.form === "crew" && (
          <Card title="Model, members and tasks">
            <CrewPart form={form} starter={starter} set={set} />
          </Card>
        )}
        {starter?.form === "coding" && (
          <Card title="Program">
            <CodingPart
              form={form}
              starter={starter}
              set={(change) => {
                if (change.program) setSecret("")
                set(
                  change.program
                    ? { ...change, keyName: "", account: "" }
                    : change
                )
              }}
              program={program || undefined}
              onInstalled={setPrograms}
              secret={secret}
              onSecret={setSecret}
            />
          </Card>
        )}
        {starter?.form === "address" && (
          <Card title="Where it runs">
            <Elsewhere
              form={form}
              set={set}
              secret={secret}
              onSecret={setSecret}
            />
          </Card>
        )}
        <Problem>{problem}</Problem>
        {(() => {
          const reason =
            program && program.missing.length
              ? `Install ${program.name} requirements above before creating.`
              : form.kind === FOLDER && form.from === "git" && !form.looked?.agent
                ? "Look up the Git address above before creating."
                : form.kind === FOLDER && form.from === "notebook" && !form.notebook
                  ? "Choose a .ipynb notebook file above before creating."
                  : ""
          return (
            <div className="flex flex-wrap items-center gap-3">
              <Button
                type="submit"
                disabled={busy || !!reason}
              >
                {busy ? "Creating…" : "Create"}
              </Button>
              {reason && !busy && (
                <span className="text-xs text-muted-foreground">{reason}</span>
              )}
            </div>
          )
        })()}
      </form>
    </div>
  )
}

/** A Jupyter notebook that is on the device of the person, which need not be the computer of agent-dock. */
function NotebookPart(props: {
  form: NewAgent
  set: (change: Partial<NewAgent>) => void
}) {
  const { form, set } = props
  const picker = useRef<HTMLInputElement>(null)
  const [wrong, setWrong] = useState("")
  const take = (file: File | undefined) => {
    if (!file) return
    const fits = file.size <= 20 * 1024 * 1024
    const known = file.name.toLowerCase().endsWith(".ipynb")
    setWrong(
      !known
        ? "Choose a file that ends with .ipynb"
        : fits
          ? ""
          : "A notebook can have at most 20 MB"
    )
    if (!known || !fits) return
    const name = file.name.slice(0, -6).replace(/[_-]+/g, " ").trim()
    set({
      notebook: file,
      ...(!form.name.trim() && { name, id: idFrom(name) }),
    })
  }
  return (
    <div
      className="grid justify-items-start gap-2 rounded-lg bg-well p-4"
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault()
        take(e.dataTransfer.files[0])
      }}
    >
      <input
        ref={picker}
        type="file"
        hidden
        aria-label="Notebook"
        onChange={(e) => {
          take(e.target.files?.[0])
          e.target.value = "" // so that the same one can be chosen again
        }}
      />
      {form.notebook && (
        <p className="font-mono text-xs wrap-anywhere">{form.notebook.name}</p>
      )}
      <Button variant="outline" onClick={() => picker.current?.click()}>
        {form.notebook ? "Choose another" : "Choose a .ipynb file…"}
      </Button>
      <Problem>{wrong}</Problem>
    </div>
  )
}

/** One of several, drawn as a card around its radio button. */
function Pick(props: {
  name: string
  checked: boolean
  onChange: () => void
  className?: string
  children: React.ReactNode
}) {
  return (
    <label
      className={cn(
        "flex cursor-pointer rounded-lg border border-transparent bg-well transition-colors hover:border-input has-checked:border-primary has-checked:bg-accent has-focus-visible:ring-2 has-focus-visible:ring-ring",
        props.className
      )}
    >
      <input
        type="radio"
        name={props.name}
        className="sr-only"
        checked={props.checked}
        onChange={props.onChange}
      />
      {props.children}
    </label>
  )
}

/** First what it is made with, then whether to fill in a form or to begin with code. */
function Kinds(props: {
  starters: Starter[]
  value: string
  onChange: (starter: Starter) => void
  onFolder: () => void
}) {
  const { starters, value, onChange } = props
  const groups = [...new Set(starters.map((s) => s.group))]
  const chosen = starters.find((s) => s.id === value)
  const ways = starters.filter((s) => s.group === chosen?.group)
  const designs = ways.filter((s) => s.architecture)
  const others = ways.filter((s) => !s.architecture)
  return (
    <div className="grid gap-3">
      <fieldset>
        <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
          Made with
        </legend>
        <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
          {groups.map((group) => {
            const first = starters.find((s) => s.group === group)!
            return (
              <Pick
                key={group}
                name="group"
                checked={group === chosen?.group}
                onChange={() => onChange(first)}
                className="flex-col items-start gap-3 p-3"
              >
                {first.choices.length ? (
                  <span className="flex h-7 items-center">
                    <BrandIcons
                      names={first.choices.slice(0, 4).map((c) => c.id)}
                    />
                  </span>
                ) : (
                  <BrandIcon name={first.icon} className="size-7" />
                )}
                <span className="text-[13px] font-semibold">{group}</span>
              </Pick>
            )
          })}
          <Pick
            name="group"
            checked={value === FOLDER}
            onChange={props.onFolder}
            className="flex-col items-start gap-3 p-3"
          >
            <FolderInputIcon aria-hidden className="size-7 stroke-[1.5]" />
            <span className="text-[13px] font-semibold">Code I have</span>
          </Pick>
        </div>
      </fieldset>
      {designs.length > 0 && (
        <fieldset key={`designs ${chosen?.group}`}>
          <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
            Architecture
          </legend>
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
            {designs.map((s) => (
              <Pick
                key={s.id}
                name="way"
                checked={s.id === value}
                onChange={() => onChange(s)}
                className="flex-col gap-1 p-3"
              >
                <Shape edges={s.picture} />
                <span className="text-sm font-medium">{s.architecture}</span>
                <span className="text-xs leading-relaxed text-muted-foreground">
                  {s.about}
                </span>
              </Pick>
            ))}
          </div>
        </fieldset>
      )}
      {chosen && (
        <div
          key={`ways ${chosen.group}`}
          className={cn("grid gap-2", others.length > 1 && "sm:grid-cols-2")}
        >
          {designs.length || others.length > 1 ? (
            others.map((s) => (
              <Pick
                key={s.id}
                name="way"
                checked={s.id === value}
                onChange={() => onChange(s)}
                className="flex-col gap-0.5 p-3"
              >
                <span className="text-sm font-medium">
                  {s.blank ? "Begin with code" : "Fill in a form"}
                </span>
                <span className="text-xs leading-relaxed text-muted-foreground">
                  {s.about}
                </span>
              </Pick>
            ))
          ) : (
            <p className="text-sm text-muted-foreground">{chosen.about}</p>
          )}
        </div>
      )}
    </div>
  )
}

/** The shape of a graph, small and without words. */
function Shape({ edges }: { edges: [string, string][] }) {
  const { nodes, lines } = graphPicture({
    nodes: [...new Set(edges.flat())].map((id) => ({
      id,
      kind: id === "start" || id === "end" ? id : "function",
    })),
    edges: edges.map(([from, to]) => ({ from, to })),
  })
  const left = Math.min(...nodes.map((n) => n.x)) - 40
  const right = Math.max(...nodes.map((n) => n.x + n.w)) + 40
  const top = Math.min(...nodes.map((n) => n.y)) - 8
  const bottom = Math.max(...nodes.map((n) => n.y + n.h)) + 8
  return (
    <svg
      aria-hidden
      viewBox={`${left} ${top} ${right - left} ${bottom - top}`}
      className="mb-1 h-24 w-full text-muted-foreground"
    >
      {lines.map((line) => (
        <path
          key={line.id}
          d={line.d}
          fill="none"
          stroke="currentColor"
          vectorEffect="non-scaling-stroke"
        />
      ))}
      {nodes.map((n) => (
        <rect
          key={n.path}
          x={n.x}
          y={n.y}
          width={n.w}
          height={n.h}
          rx={n.h / 4}
          className={
            isEnd(n.node) ? "fill-muted-foreground/40" : "fill-primary/70"
          }
        />
      ))}
    </svg>
  )
}

function TemplatePart({ form, starter, set }: Part) {
  const fill = (name: string, value: string) =>
    set({ values: { ...form.values, [name]: value } })
  const texts = starter.fields.filter((f) => f.type === "text")
  const numbers = starter.fields.filter((f) => f.type === "number")
  return (
    <>
      <Field label="Prompt">
        {(id) => (
          <Textarea
            id={id}
            rows={5}
            placeholder={starter.prompt}
            value={form.prompt}
            onChange={(e) => set({ prompt: e.target.value })}
          />
        )}
      </Field>
      {texts.map((field) => (
        <Field key={field.name} label={field.label}>
          {(id) => (
            <Textarea
              id={id}
              required
              rows={5}
              value={form.values[field.name] ?? field.value}
              onChange={(e) => fill(field.name, e.target.value)}
            />
          )}
        </Field>
      ))}
      <Engine form={form} starter={starter} set={set} />
      {starter.tools && (
        <Tools
          value={form.ticked ?? starter.tools}
          onChange={(ticked) => set({ ticked })}
        />
      )}
      {!!numbers.length && (
        <div className="grid gap-4 sm:grid-cols-3">
          {numbers.map((field) => (
            <Field key={field.name} label={field.label}>
              {(id) => (
                <Input
                  id={id}
                  required
                  type="number"
                  min={field.least}
                  max={field.most}
                  value={form.values[field.name] ?? field.value}
                  onChange={(e) => fill(field.name, e.target.value)}
                />
              )}
            </Field>
          ))}
        </div>
      )}
    </>
  )
}

function Tools(props: {
  value: string[]
  onChange: (tools: string[]) => void
}) {
  return (
    <fieldset className="flex flex-wrap gap-x-5 gap-y-2">
      <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
        Tools
      </legend>
      {TOOLS.map(([id, label]) => (
        <Check
          key={id}
          checked={props.value.includes(id)}
          onChange={(on) =>
            props.onChange(
              TOOLS.map(([tool]) => tool as string).filter((tool) =>
                tool === id ? on : props.value.includes(tool)
              )
            )
          }
        >
          {label}
        </Check>
      ))}
    </fieldset>
  )
}

function Engine({ form, starter, set }: Part) {
  const other = form.provider === "compatible"
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-3">
        <Field label="Provider">
          {(id) => (
            <NativeSelect
              id={id}
              className="w-full"
              value={form.provider}
              onChange={(e) => {
                const next = starter.providers.find(
                  (p) => p.id === e.target.value
                )!
                set({ provider: next.id, model: next.model, key: next.key })
              }}
            >
              {starter.providers.map((p) => (
                <NativeSelectOption key={p.id} value={p.id}>
                  {p.name}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          )}
        </Field>
        <Field label="Model">
          {(id) => (
            <Input
              id={id}
              required
              className="font-mono text-xs"
              value={form.model}
              onChange={(e) => set({ model: e.target.value })}
            />
          )}
        </Field>
        <Field
          label="Key variable"
          note="Name of the variable (e.g. DEEPSEEK_API_KEY), not the secret key"
          error={
            form.key && !/^[A-Za-z_][A-Za-z0-9_]*$/.test(form.key)
              ? /^(sk-|gsk_|AIza|xai-)/.test(form.key)
                ? "That looks like an API key — enter the variable name instead (e.g. DEEPSEEK_API_KEY)"
                : "Use letters, digits, and _ only"
              : undefined
          }
        >
          {(id, describedBy) => (
            <Input
              id={id}
              required={!other}
              pattern="[A-Za-z_][A-Za-z0-9_]*"
              aria-invalid={
                !!form.key && !/^[A-Za-z_][A-Za-z0-9_]*$/.test(form.key)
              }
              aria-describedby={describedBy}
              className="font-mono text-xs"
              value={form.key}
              onChange={(e) => set({ key: e.target.value })}
            />
          )}
        </Field>
      </div>
      {other && (
        <Field label="Address">
          {(id) => (
            <Input
              id={id}
              required
              type="url"
              placeholder="http://127.0.0.1:11434/v1"
              className="font-mono text-xs"
              value={form.address}
              onChange={(e) => set({ address: e.target.value })}
            />
          )}
        </Field>
      )}
    </>
  )
}

/** Fills in the form. What the person wrote there before can come back. */
function Examples(props: {
  templates: Template[]
  form: NewAgent
  set: Part["set"]
}) {
  const { templates, form, set } = props
  const [before, setBefore] = useState<Partial<NewAgent> | null>(null)
  return (
    <div role="group" aria-label="Examples" className="grid gap-1.5">
      <p className="text-xs text-muted-foreground">Examples</p>
      <div className="flex flex-wrap gap-2">
        {templates.map((t) => (
          <Button
            key={t.name}
            variant="outline"
            size="sm"
            title={t.description}
            onClick={() => {
              const change = {
                ...t.fill(),
                // Not when the person wrote one.
                ...((!form.description ||
                  [...CHATS, ...CREWS].some(
                    (o) => o.description === form.description
                  )) && {
                  description: t.description,
                }),
              }
              if (!before)
                setBefore(
                  Object.fromEntries(
                    Object.keys(change).map((k) => [
                      k,
                      form[k as keyof NewAgent],
                    ])
                  )
                )
              set(change)
            }}
          >
            {t.name}
          </Button>
        ))}
        {before && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              set(before)
              setBefore(null)
            }}
          >
            <Undo2Icon /> As it was
          </Button>
        )}
      </div>
    </div>
  )
}

function Rounds({ form, set }: Pick<Part, "form" | "set">) {
  return (
    <Field
      label="Most rounds"
      note="Each draft and check costs one request"
      className="max-w-60"
    >
      {(id) => (
        <Input
          id={id}
          required
          type="number"
          min={1}
          max={10}
          value={form.rounds}
          onChange={(e) => set({ rounds: e.target.value })}
        />
      )}
    </Field>
  )
}

const RIGHT = "At most five sentences"

function ChatPart({ form, starter, set }: Part) {
  const own = inFolder(dock.agentsDir, form.id || "…")
  return (
    <>
      <Examples templates={CHATS} form={form} set={set} />
      <Field label="Prompt">
        {(id) => (
          <Textarea
            id={id}
            required
            rows={9}
            value={form.prompt}
            onChange={(e) => set({ prompt: e.target.value })}
          />
        )}
      </Field>
      <Engine form={form} starter={starter} set={set} />
      <Tools value={form.tools} onChange={(tools) => set({ tools })} />
      {starter.folder && (
        <Field label="Folder it works in">
          {(id) => (
            <FolderField
              id={id}
              value={form.folder}
              onChange={(folder) => set({ folder })}
              base={own}
              empty={
                <>
                  If you leave this empty, it gets a new folder:{" "}
                  <Path>{inFolder(own, "work")}</Path>
                </>
              }
            />
          )}
        </Field>
      )}
      {starter.checks && (
        <Field
          label="What must be right (optional)"
          note="What is wrong is written again"
        >
          {(id) => (
            <Textarea
              id={id}
              rows={2}
              placeholder={RIGHT}
              value={form.check}
              onChange={(e) => set({ check: e.target.value })}
            />
          )}
        </Field>
      )}
      {starter.checks && form.check.trim() && <Rounds form={form} set={set} />}
    </>
  )
}

function CodingPart(
  props: Part & {
    program?: Program
    onInstalled: (programs: Program[]) => void
    secret: string
    onSecret: (value: string) => void
  }
) {
  const { form, starter, set } = props
  const programs = starter.choices
  const own = inFolder(dock.agentsDir, form.id || "…")
  const program = programs.find((p) => p.id === form.program)
  return (
    <>
      <fieldset>
        <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
          Program
        </legend>
        <div className="grid grid-cols-[repeat(auto-fill,minmax(9.5rem,1fr))] gap-2">
          {programs.map((p) => (
            <Pick
              key={p.id}
              name="program"
              checked={p.id === form.program}
              onChange={() => set({ program: p.id, accept: false })}
              className="h-11 items-center gap-2.5 px-3"
            >
              <BrandIcon name={p.id} className="size-5" />
              <span className="text-sm font-medium">{p.name}</span>
            </Pick>
          ))}
        </div>
      </fieldset>
      {props.program &&
        (props.program.missing.length ? (
          <Install
            key={props.program.id}
            program={props.program}
            onInstalled={props.onInstalled}
          />
        ) : (
          <SignInTo
            {...props}
            program={props.program}
            onChecked={props.onInstalled}
          />
        ))}
      <Field label="Folder it works in">
        {(id) => (
          <FolderField
            id={id}
            value={form.folder}
            onChange={(folder) => set({ folder })}
            base={own}
            empty={
              <>
                If you leave this empty, it gets a new folder:{" "}
                <Path>{inFolder(own, "work")}</Path>
              </>
            }
          />
        )}
      </Field>
      {program?.asks && (
        <Check checked={form.edits} onChange={(edits) => set({ edits })}>
          Change files without asking. Commands still ask
        </Check>
      )}
      {program && !program.asks && (
        <Check
          required
          checked={form.accept}
          onChange={(accept) => set({ accept })}
        >
          {program.name} changes files and runs commands without asking. I
          accept that
        </Check>
      )}
    </>
  )
}

/** Things with a number that can be added, moved and removed. */
function Rows<T extends { key: string }>(props: {
  label: string
  items: T[]
  make: () => T
  onChange: (items: T[]) => void
  children: (item: T, change: (part: Partial<T>) => void) => React.ReactNode
}) {
  const { label, items, onChange } = props
  const one = label.toLowerCase()
  const move = (i: number, by: number) => {
    const next = [...items]
    next.splice(i + by, 0, ...next.splice(i, 1))
    onChange(next)
  }
  return (
    <section className="grid gap-3">
      <h3 className="text-sm font-semibold">{label}s</h3>
      <ol className="grid gap-3">
        {items.map((item, i) => (
          <li key={item.key} className="grid gap-3 rounded-lg bg-well p-3">
            <div className="flex items-center gap-1">
              <h4 className="flex-1 text-sm font-medium">
                {label} {i + 1}
              </h4>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Move ${one} up`}
                disabled={i === 0}
                onClick={() => move(i, -1)}
              >
                <ArrowUpIcon />
              </Button>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Move ${one} down`}
                disabled={i === items.length - 1}
                onClick={() => move(i, 1)}
              >
                <ArrowDownIcon />
              </Button>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Remove ${one}`}
                disabled={items.length === 1}
                onClick={() => onChange(items.filter((it) => it !== item))}
              >
                <XIcon />
              </Button>
            </div>
            {props.children(item, (part) =>
              onChange(
                items.map((it) => (it === item ? { ...it, ...part } : it))
              )
            )}
          </li>
        ))}
      </ol>
      <Button
        variant="outline"
        size="sm"
        className="justify-self-start"
        onClick={() => onChange([...items, props.make()])}
      >
        <PlusIcon /> Add {one}
      </Button>
    </section>
  )
}

function CrewPart({ form, starter, set }: Part) {
  const { members, tasks } = form
  return (
    <>
      <Examples templates={CREWS} form={form} set={set} />
      <Engine form={form} starter={starter} set={set} />
      <Rows
        label="Member"
        items={members}
        make={newMember}
        onChange={(next) =>
          set({
            members: next,
            // A task of a member that is gone goes to the first one.
            tasks: tasks.map((t) =>
              next.some((m) => m.key === t.member)
                ? t
                : { ...t, member: next[0].key }
            ),
          })
        }
      >
        {(member, change) => (
          <>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Role">
                {(id) => (
                  <Input
                    id={id}
                    required
                    value={member.role}
                    onChange={(e) => change({ role: e.target.value })}
                  />
                )}
              </Field>
              <Field label="Goal">
                {(id) => (
                  <Input
                    id={id}
                    required
                    value={member.goal}
                    onChange={(e) => change({ goal: e.target.value })}
                  />
                )}
              </Field>
            </div>
            <Field label="Backstory">
              {(id) => (
                <Textarea
                  id={id}
                  required
                  rows={2}
                  value={member.backstory}
                  onChange={(e) => change({ backstory: e.target.value })}
                />
              )}
            </Field>
            <Tools
              value={member.tools}
              onChange={(tools) => change({ tools })}
            />
          </>
        )}
      </Rows>
      <Rows
        label="Task"
        items={tasks}
        make={() => newJob(members[0].key)}
        onChange={(next) => set({ tasks: next })}
      >
        {(task, change) => (
          <>
            <Field
              label="Description"
              note="{message} is what the person writes"
            >
              {(id) => (
                <Textarea
                  id={id}
                  required
                  rows={3}
                  value={task.description}
                  onChange={(e) => change({ description: e.target.value })}
                />
              )}
            </Field>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Expected output">
                {(id) => (
                  <Textarea
                    id={id}
                    required
                    rows={1}
                    value={task.expected}
                    onChange={(e) => change({ expected: e.target.value })}
                  />
                )}
              </Field>
              <Field label="Done by">
                {(id) => (
                  <NativeSelect
                    id={id}
                    className="w-full"
                    value={task.member}
                    onChange={(e) => change({ member: e.target.value })}
                  >
                    {members.map((m, i) => (
                      <NativeSelectOption key={m.key} value={m.key}>
                        {m.role.trim() || `Member ${i + 1}`}
                      </NativeSelectOption>
                    ))}
                  </NativeSelect>
                )}
              </Field>
            </div>
            <Field label="What must be right (optional)">
              {(id) => (
                <Textarea
                  id={id}
                  rows={1}
                  placeholder={RIGHT}
                  value={task.check}
                  onChange={(e) => change({ check: e.target.value })}
                />
              )}
            </Field>
          </>
        )}
      </Rows>
      {tasks.some((t) => t.check.trim()) && <Rounds form={form} set={set} />}
    </>
  )
}
