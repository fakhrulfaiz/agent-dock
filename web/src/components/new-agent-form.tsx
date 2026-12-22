import { ArrowDownIcon, ArrowUpIcon, PlusIcon, XIcon } from "lucide-react"
import { useState } from "react"

import { Card, Check, Field, Problem } from "@/components/form"
import { Naming } from "@/components/naming"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Textarea } from "@/components/ui/textarea"
import { messageOf, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import {
  emptyAgent,
  newJob,
  newMember,
  PROVIDERS,
  requestOf,
  TOOLS,
  type NewAgent,
} from "@/lib/new-agent"
import { go, linkTo } from "@/lib/route"
import { useWatched } from "@/lib/watched"

type Part = {
  form: NewAgent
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
  return (
    <div className="h-full overflow-y-auto">
      <form
        autoComplete="off"
        className="grid max-w-4xl gap-5 p-6"
        onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true)
          setProblem("")
          try {
            const { id } = await send<{ id: string }>(
              "POST",
              "/agents",
              requestOf(form)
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
        <div
          role="group"
          aria-label="Kind"
          className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3"
        >
          {starters.map(({ id, name, about }) => (
            <button
              key={id}
              type="button"
              aria-pressed={id === form.kind}
              className="grid content-start gap-1 rounded-xl border bg-board p-3.5 text-left transition-colors hover:border-primary/60 aria-pressed:border-primary aria-pressed:bg-accent aria-pressed:ring-1 aria-pressed:ring-primary"
              onClick={() => {
                setProblem("")
                set({ kind: id })
              }}
            >
              <span className="text-sm font-semibold">{name}</span>
              <span className="text-xs leading-relaxed text-muted-foreground">
                {about}
              </span>
            </button>
          ))}
        </div>
        <Card title="About">
          <Naming value={form} onChange={set} />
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
        </Card>
        {form.kind === "chat" && (
          <Card title="Prompt, model and tools">
            <ChatPart form={form} set={set} />
          </Card>
        )}
        {form.kind === "crew" && (
          <Card title="Model, members and tasks">
            <CrewPart form={form} set={set} />
          </Card>
        )}
        {form.kind === "coding" && (
          <Card title="Program">
            <CodingPart form={form} set={set} />
          </Card>
        )}
        <Problem>{problem}</Problem>
        <Button type="submit" className="justify-self-start" disabled={busy}>
          Create
        </Button>
      </form>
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

function Engine({ form, set }: Part) {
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
                const { model, key } = PROVIDERS[e.target.value]
                set({ provider: e.target.value, model, key })
              }}
            >
              {Object.entries(PROVIDERS).map(([value, { name }]) => (
                <NativeSelectOption key={value} value={value}>
                  {name}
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

function ChatPart({ form, set }: Part) {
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
      <Engine form={form} set={set} />
      <Tools value={form.tools} onChange={(tools) => set({ tools })} />
    </>
  )
}

function CodingPart({ form, set }: Part) {
  const programs = dock.starters.find((s) => s.id === "coding")?.choices ?? []
  const program = programs.find((p) => p.id === form.program)
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Program">
          {(id) => (
            <NativeSelect
              id={id}
              className="w-full"
              value={form.program}
              onChange={(e) => set({ program: e.target.value, accept: false })}
            >
              {programs.map((p) => (
                <NativeSelectOption key={p.id} value={p.id}>
                  {p.name}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          )}
        </Field>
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
      </div>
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

function CrewPart({ form, set }: Part) {
  const { members, tasks } = form
  return (
    <>
      <Engine form={form} set={set} />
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
