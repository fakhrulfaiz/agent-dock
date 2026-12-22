import {
  ArrowDownIcon,
  ArrowUpIcon,
  FolderInputIcon,
  LoaderCircleIcon,
  PlusIcon,
  XIcon,
} from "lucide-react"
import { useEffect, useState } from "react"

import { Card, Check, Field, Problem } from "@/components/form"
import { BrandIcon, BrandIcons } from "@/components/brand-icon"
import { KeyChoice } from "@/components/key-choice"
import { Naming } from "@/components/naming"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Textarea } from "@/components/ui/textarea"
import { get, messageOf, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import {
  emptyAgent,
  FOLDER,
  newJob,
  newMember,
  requestOf,
  TOOLS,
  type NewAgent,
} from "@/lib/new-agent"
import { go, linkTo } from "@/lib/route"
import type { Key, Program, Starter } from "@/lib/types"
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
            const { id } = await send<{ id: string }>(
              "POST",
              form.kind === FOLDER ? "/bring" : "/agents",
              requestOf(form, starter)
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
          <h2 className="text-xl font-semibold tracking-tight">New agent</h2>
          <p className="text-sm text-muted-foreground">
            Choose what to start from. It becomes ordinary files that you can
            change.
          </p>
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
            // Another kind may not have this provider.
            const same = next.providers.some((p) => p.id === form.provider)
            const first = next.providers[0]
            set({
              kind: next.id,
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
            note="Create also loads it, which runs its code as you. Only bring in code you trust."
          >
            <Field
              label="Folder"
              note="The full path on the computer that agent-dock runs on, such as /home/me/my-agent"
            >
              {(id) => (
                <Input
                  id={id}
                  required
                  maxLength={1000}
                  className="font-mono text-xs"
                  value={form.source}
                  onChange={(e) => set({ source: e.target.value })}
                />
              )}
            </Field>
            <p className="text-sm text-muted-foreground">
              Its files are copied; the folder itself stays as it is. Keys, .env
              files and hidden files are left out. agent-dock then guesses the
              framework from the code. If the agent does not load, you can ask a
              coding agent to repair it.
            </p>
          </Card>
        )}
        {starter?.form === "prompt" && (
          <Card title="Prompt, model and tools">
            <ChatPart form={form} starter={starter} set={set} />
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
                set(change.program ? { ...change, keyName: "" } : change)
              }}
              program={program || undefined}
              onInstalled={setPrograms}
              secret={secret}
              onSecret={setSecret}
            />
          </Card>
        )}
        <Problem>{problem}</Problem>
        <Button
          type="submit"
          className="justify-self-start"
          disabled={busy || !!(program && program.missing.length)}
        >
          Create
        </Button>
      </form>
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
        "flex cursor-pointer rounded-lg border bg-card transition-colors hover:border-input has-checked:border-primary has-checked:bg-accent has-focus-visible:ring-2 has-focus-visible:ring-ring",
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
      {chosen && (
        <div
          key={chosen.group}
          className={cn("grid gap-2", ways.length > 1 && "sm:grid-cols-2")}
        >
          {ways.length > 1 ? (
            ways.map((s) => (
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
        <Field label="Key variable">
          {(id) => (
            <Input
              id={id}
              required={!other}
              pattern="[A-Za-z_][A-Za-z0-9_]*"
              title="The name of an environment variable, not the key itself"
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

function ChatPart({ form, starter, set }: Part) {
  return (
    <>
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
          <SignInTo {...props} program={props.program} />
        ))}
      <Field
        label="Folder it works in"
        note="The full path of your project. Empty: a new folder of its own"
      >
        {(id) => (
          <Input
            id={id}
            maxLength={1000}
            className="font-mono text-xs"
            value={form.folder}
            onChange={(e) => set({ folder: e.target.value })}
          />
        )}
      </Field>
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

function Install(props: {
  program: Program
  onInstalled: (programs: Program[]) => void
}) {
  const { id, name, can_install } = props.program
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  return (
    <div className="grid gap-3 rounded-lg border bg-card p-3">
      <div>
        <p className="text-sm font-medium">
          {name} is not installed for agent-dock yet
        </p>
        <p className="text-xs text-muted-foreground">
          {can_install
            ? "agent-dock gets it from npm and keeps it in its own folder. It can take 500 MB, and nothing else on the computer changes."
            : "This needs Node.js on the computer that agent-dock runs on. Install it from nodejs.org, then start agent-dock again."}
        </p>
      </div>
      {can_install && (
        <Button
          className="justify-self-start"
          disabled={busy}
          onClick={async () => {
            setBusy(true)
            setProblem("")
            try {
              const found = await send<{ programs: Program[] }>(
                "POST",
                `/programs/${id}/install`,
                {}
              )
              props.onInstalled(found.programs)
            } catch (error) {
              setProblem(messageOf(error))
              setBusy(false)
            }
          }}
        >
          {busy && (
            <LoaderCircleIcon className="animate-spin motion-reduce:animate-none" />
          )}
          {busy ? `Installing ${name}…` : `Install ${name}`}
        </Button>
      )}
      <p role="status" className="text-xs text-muted-foreground empty:hidden">
        {busy && "This can take a few minutes."}
      </p>
      <Problem>{problem}</Problem>
    </div>
  )
}

/** How a coding agent gets its account: with an API key, or as the person is signed in on that computer. */
function SignInTo(
  props: Part & {
    program: Program
    secret: string
    onSecret: (value: string) => void
  }
) {
  const { form, set, program } = props
  const [keys, setKeys] = useState<Key[]>([])
  const [naming, setNaming] = useState(false) // a new key that has no name yet
  useEffect(() => {
    get<{ keys: Key[] }>("/keys").then(
      (found) => setKeys(found.keys),
      () => {} // then only the shared key can be chosen, and saving says what is wrong
    )
  }, [])
  const chosen = form.keyName || program.key
  const isSet = form.keyName
    ? keys.some((k) => k.name === chosen && k.from)
    : !!program.key_from
  const own = program.sign_in
    ? `Run this once in a terminal on that computer: ${program.sign_in}`
    : `With ${program.name}, use this only if you are signed in there and its maker allows it for your plan.`
  if (!program.key)
    return (
      <p className="text-sm text-muted-foreground">
        It uses your own sign-in. If you have not signed in yet, run this once
        in a terminal:{" "}
        <code className="font-mono text-xs text-foreground">
          {program.sign_in}
        </code>
      </p>
    )
  return (
    <fieldset className="grid gap-3">
      <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
        Sign in
      </legend>
      <div className="flex flex-wrap gap-4 text-sm">
        {(
          [
            [true, "With an API key"],
            [false, "As I am signed in on that computer"],
          ] as const
        ).map(([value, label]) => (
          <label key={label} className="flex items-center gap-2">
            <input
              type="radio"
              name="sign-in"
              className="size-4 accent-primary"
              checked={form.withKey === value}
              onChange={() => set({ withKey: value })}
            />
            {label}
          </label>
        ))}
      </div>
      {form.withKey && (
        <div className="grid gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">
            Which key
          </span>
          <KeyChoice
            key={`${program.id} ${keys.length}`}
            variable={program.key}
            keys={keys}
            value={naming ? "" : chosen}
            onChange={(name) => {
              setNaming(!name)
              props.onSecret("")
              set({ keyName: name === program.key ? "" : name })
            }}
          />
        </div>
      )}
      {form.withKey ? (
        <Field
          label="API key"
          note={
            isSet
              ? `${chosen} is already set. Leave this empty to use it.`
              : "Saved encrypted, and never shown again."
          }
        >
          {(id) => (
            <div className="flex flex-wrap items-center gap-3">
              <Input
                id={id}
                type="password"
                autoComplete="new-password"
                required={!isSet}
                placeholder="Paste the key"
                className="min-w-0 flex-1 basis-56 font-mono text-xs"
                value={props.secret}
                onChange={(e) => props.onSecret(e.target.value)}
              />
              <a
                href={program.key_page}
                target="_blank"
                rel="noreferrer"
                className="text-sm text-primary underline underline-offset-3"
              >
                Get a key
              </a>
            </div>
          )}
        </Field>
      ) : (
        <p className="text-sm text-muted-foreground">{own}</p>
      )}
    </fieldset>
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
          <li
            key={item.key}
            className="grid gap-3 rounded-lg border bg-card p-3"
          >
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
          </>
        )}
      </Rows>
    </>
  )
}
