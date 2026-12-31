// The parts of a harness: what each adds to every message, whether it is on, and its text.
import { CheckIcon, ChevronDownIcon, ChevronRightIcon, FileTextIcon, FolderOpenIcon, PencilIcon, Trash2 } from "lucide-react"
import { useEffect, useState } from "react"

import { Check, ConfirmInline, Field, Problem } from "@/components/form"
import { HarnessPicture } from "@/components/harness-picture"
import { HarnessProgram } from "@/components/harness-program"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Textarea } from "@/components/ui/textarea"
import { filePath, get, messageOf, of, send } from "@/lib/api"
import { sizeOf } from "@/lib/attachments"
import { dock } from "@/lib/dock"
import { switched, type Level, type Part, type Switches } from "@/lib/harness"
import { linkTo } from "@/lib/route"
import type { Agent } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

type Found = {
  parts: Part[]
  tokens: number
  shared: Record<string, number> // tokens that come with the first skill and the first subagent
  boxed: boolean // it runs in a fence or a sandbox
  folder: string
  ready: { id: string; name: string }[]
  cli?: {
    has: boolean
    has_commands?: boolean
    commands: Record<string, { run: string; about: string }>
  }
  problem: string | null
}
type Change = (
  method: "PUT" | "POST" | "DELETE",
  body: object
) => Promise<boolean>

const GROUPS: {
  title: string
  has: Part["group"][]
  adds?: "skills" | "subagents" | "tools"
  one?: string
}[] = [
  { title: "Instructions and memory", has: ["instructions", "memory"] },
  { title: "Files and commands", has: ["may"] },
  { title: "Skills", has: ["skills"], adds: "skills", one: "skill" },
  {
    title: "Subagents",
    has: ["subagents"],
    adds: "subagents",
    one: "subagent",
  },
  { title: "Tools", has: ["tools"], adds: "tools", one: "tool" },
]
const LEVELS: [Level, string][] = [
  ["allow", "Allow"],
  ["ask", "Ask me"],
  ["off", "Off"],
]
const number = new Intl.NumberFormat("en")
const cost = (tokens: number) => `≈ ${number.format(tokens)} tokens`

export function HarnessTab({ agent }: { agent: Agent }) {
  useWatched(dock)
  const { id, version } = agent
  const [found, setFound] = useState<Found | null>(null)
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [open, setOpen] = useState<string[]>([]) // the parts whose text is shown
  useEffect(() => {
    if (!saved) return
    const t = setTimeout(() => setSaved(false), 2500)
    return () => clearTimeout(t)
  }, [saved])
  useEffect(() => {
    let current = true
    get<Found>(of(id, "/harness")).then(
      (next) => {
        if (!current) return
        setFound(next)
        setProblem("")
      },
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [id, version])

  const change: Change = async (method, body) => {
    setBusy(true)
    let done = false
    try {
      setFound(await send<Found>(method, of(id, "/harness"), body))
      setProblem("")
      done = true
      await dock.refresh()
    } catch (error) {
      setProblem(messageOf(error))
    }
    setBusy(false)
    return done
  }
  // Switches are kept until Save, so that a few of them are one version.
  const key = `${id} harness`
  const switches = (dock.typing.get(key) ?? {}) as Switches
  const { parts, tokens, changed } = switched(
    found?.parts ?? [],
    switches,
    found?.shared ?? {}
  )
  const flip = (part: Part, value: boolean | Level) => {
    setSaved(false)
    const rest = Object.fromEntries(
      Object.entries(switches).filter(([one]) => one !== part.key)
    )
    const was = found?.parts.find((p) => p.key === part.key)
    const same = value === (was?.level ?? was?.on)
    const next = same ? rest : { ...rest, [part.key]: value }
    dock.keepTyping(key, Object.keys(next).length ? next : null)
  }
  const save = async () => {
    const changes = changed.map((p) =>
      p.level ? { part: p.key, level: p.level } : { part: p.key, on: p.on }
    )
    if (!(await change("PUT", { changes }))) return
    dock.keepTyping(key, null)
    setSaved(true)
  }
  useEffect(() => {
    if (!dock.canEdit || !changed.length) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== "s" || e.shiftKey || e.altKey) return
      if (!(e.metaKey || e.ctrlKey)) return
      e.preventDefault()
      if (!busy) void save()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [changed.length, busy])
  /** From the picture to its place in the list. */
  const pick = (key: string) => {
    const part = found?.parts.find((p) => p.key === key)
    if (part?.path && part.group !== "tools" && !open.includes(key))
      setOpen([...open, key])
    const row = document.getElementById(`part-${key}`)
    row?.scrollIntoView({ block: "start" })
    row?.focus({ preventScroll: true })
  }
  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto grid max-w-3xl gap-6 p-4 sm:p-6">
        <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h2 className="text-base font-semibold tracking-tight">Harness</h2>
          {found && (
            <div className="flex flex-wrap items-center gap-3">
              <p className="text-sm text-muted-foreground tabular-nums">
                {cost(tokens)} with every message
              </p>
              {dock.canEdit && <HarnessProgram agent={agent} />}
            </div>
          )}
        </header>
        <Problem>{problem || found?.problem}</Problem>
        {!found && !problem && (
          <p className="text-sm text-muted-foreground">Loading…</p>
        )}
        {found && <HarnessPicture agent={agent} parts={parts} onPick={pick} />}
        {found &&
          GROUPS.map((group) => {
            const own = parts.filter((p) => group.has.includes(p.group))
            return (
              <section key={group.title} aria-label={group.title}>
                <h3 className="mb-2 text-sm font-semibold">{group.title}</h3>
                <ul className="divide-y rounded-lg border">
                  {own.map((part) => (
                    <PartRow
                      key={part.key}
                      agent={agent}
                      part={part}
                      boxed={found.boxed}
                      busy={busy}
                      change={change}
                      changed={changed.includes(part)}
                      onFlip={(value) => flip(part, value)}
                      open={open.includes(part.key)}
                      onOpen={(shown) =>
                        setOpen((now) => [
                          ...now.filter((key) => key !== part.key),
                          ...(shown ? [part.key] : []),
                        ])
                      }
                    />
                  ))}
                  {!own.length && (
                    <li className="p-3 text-sm text-muted-foreground">None</li>
                  )}
                </ul>
                {dock.canEdit && group.adds && (
                  <div className="flex flex-wrap items-center gap-3">
                    <Adding
                      group={group.adds}
                      one={group.one!}
                      ready={found.ready}
                      busy={busy || changed.length > 0}
                      change={change}
                    />
                    {changed.length > 0 && (
                      <span className="text-xs text-muted-foreground">
                        Save or discard switch changes first
                      </span>
                    )}
                  </div>
                )}
              </section>
            )
          })}
        {found && (
          <CliCommands
            agent={agent}
            cli={found.cli}
            busy={busy || changed.length > 0}
            change={change}
            onScaffold={async () => {
              setBusy(true)
              try {
                setFound(
                  await send<Found>("POST", of(id, "/harness/cli"), {
                    command: id,
                  })
                )
                setProblem("")
                await dock.refresh()
              } catch (error) {
                setProblem(messageOf(error))
              }
              setBusy(false)
            }}
          />
        )}
        {found && <WorkFiles agent={agent} folder={found.folder} />}
      </div>
      <div role="status" className="sticky bottom-0 z-10">
        {changed.length > 0 ? (
          <div className="flex flex-wrap items-center gap-2 border-t bg-card px-4 py-3 shadow-panel sm:px-6">
            <p className="mr-auto text-sm font-medium">
              {changed.length === 1
                ? "1 change not saved"
                : `${changed.length} changes not saved`}
            </p>
            <Button
              variant="ghost"
              disabled={busy}
              onClick={() => dock.keepTyping(key, null)}
            >
              Discard
            </Button>
            <Button disabled={busy} onClick={() => void save()}>
              {busy ? "Saving…" : "Save"}
            </Button>
          </div>
        ) : (
          saved && (
            <p className="flex items-center gap-1.5 border-t bg-card px-4 py-3 text-sm text-ok sm:px-6">
              <CheckIcon aria-hidden className="size-4" />
              Saved
            </p>
          )
        )}
      </div>
    </div>
  )
}

function PartRow(props: {
  agent: Agent
  part: Part
  boxed: boolean
  busy: boolean
  change: Change
  changed: boolean // and not saved
  onFlip: (value: boolean | Level) => void
  open: boolean
  onOpen: (open: boolean) => void
}) {
  const { agent, part, busy, change, open, onOpen: setOpen } = props
  const [sure, setSure] = useState(false)
  const locked = !dock.canEdit || busy
  const removable = part.path && ["skills", "subagents"].includes(part.group)
  return (
    <li
      id={`part-${part.key}`}
      tabIndex={-1}
      className="grid scroll-mt-4 scroll-mb-20 gap-3 p-3 outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <div className="flex items-center gap-x-3">
        <div className="flex min-w-0 flex-1 flex-col gap-x-3 sm:flex-row sm:items-center">
          <div className={cn("min-w-0 flex-1", !part.on && "opacity-60")}>
            <h4 className="text-sm font-medium break-words">
              {part.name}
              {part.server && (
                <span className="ml-1.5 rounded bg-muted px-1.5 py-0.5 font-mono text-xs font-normal text-muted-foreground">
                  MCP · {part.server}
                </span>
              )}
              {props.changed && (
                <span className="ml-2 text-xs font-normal text-warn">
                  Not saved
                </span>
              )}
            </h4>
            {part.about && (
              <p className="line-clamp-2 text-xs text-muted-foreground">
                {part.about}
              </p>
            )}
          </div>
          <span
            className={cn(
              "text-xs text-muted-foreground tabular-nums",
              !part.on && "line-through"
            )}
          >
            {cost(part.tokens)}
          </span>
        </div>
        {part.level ? (
          <NativeSelect
            aria-label={part.name}
            className="w-28"
            value={part.level}
            disabled={locked}
            onChange={(e) => props.onFlip(e.target.value as Level)}
          >
            {LEVELS.map(([level, label]) => (
              <NativeSelectOption
                key={level}
                value={level}
                disabled={
                  level === "allow" && part.key === "commands" && !props.boxed
                }
              >
                {label}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        ) : (
          part.group !== "instructions" && !part.server && (
            <Check checked={part.on} disabled={locked} onChange={props.onFlip}>
              <span className="sr-only">{part.name}</span>
              On
            </Check>
          )
        )}
        {part.path && part.group !== "tools" && (
          <Button
            variant="ghost"
            size="icon"
            aria-label={`${dock.canEdit ? "Edit" : "Read"} ${part.name}`}
            aria-expanded={open}
            title={dock.canEdit ? "Edit" : "Read"}
            onClick={() => setOpen(!open)}
          >
            <PencilIcon />
          </Button>
        )}
        {part.group === "tools" && part.path && (
          <a
            className="text-sm text-primary hover:underline"
            href={linkTo(agent.id, "code", `${part.path}:${part.line}`)}
          >
            Code
          </a>
        )}
        {removable && dock.canEdit && (
          <Button
            variant="ghost"
            size="icon"
            aria-label={`Remove ${part.name}`}
            title="Remove"
            disabled={busy}
            onClick={() => setSure(true)}
          >
            <Trash2 />
          </Button>
        )}
      </div>
      {part.key === "commands" && !props.boxed && part.on && (
        <p className="text-xs text-muted-foreground">
          Commands can reach all that you can. To allow them without asking,
          give the agent a fence or a sandbox under{" "}
          <a className="underline" href={linkTo(agent.id, "settings")}>
            Settings
          </a>
        </p>
      )}
      {sure && (
        <ConfirmInline
          label={`Remove ${part.name}${(part.files ?? 0) > 1 ? ` and its ${part.files} files` : ""}?`}
          verb="Remove"
          busy={busy}
          onConfirm={() => void change("DELETE", { part: part.key })}
          onCancel={() => setSure(false)}
        />
      )}
      {open && part.path && (
        <Editor
          key={part.path}
          agent={agent}
          name={part.name}
          path={part.path}
          onClose={() => setOpen(false)}
        />
      )}
    </li>
  )
}

/** The text of a part. What is typed stays when the page shows something else. */
function Editor(props: {
  agent: Agent
  name: string
  path: string
  onClose: () => void
}) {
  const { agent, path } = props
  const key = `${agent.id} harness ${path}`
  const typed = dock.typing.get(key) as string | undefined
  const [saved, setSaved] = useState<{ text: string; version: string }>()
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let current = true
    get<{ text: string; version: string }>(filePath(agent.id, path)).then(
      (file) => current && setSaved(file),
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [agent.id, path])
  const save = async () => {
    setBusy(true)
    try {
      await send("PUT", filePath(agent.id, path), {
        text: typed,
        version: saved!.version,
      })
      dock.keepTyping(key, null)
      await dock.refresh()
      props.onClose()
    } catch (error) {
      setProblem(messageOf(error))
      setBusy(false)
    }
  }
  return (
    <div className="grid gap-2">
      {saved && (
        <Textarea
          aria-label={`Text of ${props.name}`}
          className="font-mono text-sm"
          rows={12}
          readOnly={!dock.canEdit}
          value={typed ?? saved.text}
          onChange={(e) =>
            dock.keepTyping(
              key,
              e.target.value === saved.text ? null : e.target.value
            )
          }
        />
      )}
      <Problem>{problem}</Problem>
      <div className="flex flex-wrap items-center justify-end gap-2">
        <a
          className="mr-auto text-sm text-primary hover:underline"
          href={linkTo(agent.id, "code", path)}
        >
          {path}
        </a>
        <Button
          variant="ghost"
          onClick={() => {
            dock.keepTyping(key, null)
            props.onClose()
          }}
        >
          {typed === undefined ? "Close" : "Discard"}
        </Button>
        {dock.canEdit && (
          <Button
            disabled={busy || typed === undefined}
            onClick={() => void save()}
          >
            {busy ? "Saving…" : "Save"}
          </Button>
        )}
      </div>
    </div>
  )
}

function Adding(props: {
  group: "skills" | "subagents" | "tools"
  one: string
  ready: Found["ready"]
  busy: boolean
  change: Change
}) {
  const { group, one, ready, busy, change } = props
  const [open, setOpen] = useState(false)
  const [name, setName] = useState("")
  const [when, setWhen] = useState("")
  if (group === "tools")
    return ready.length ? (
      <NativeSelect
        aria-label="Add a tool"
        className="mt-2 w-full max-w-xs"
        value=""
        disabled={busy}
        onChange={(e) =>
          void change("POST", { group, tools: [e.target.value] })
        }
      >
        <NativeSelectOption value="">Add a tool…</NativeSelectOption>
        {ready.map((tool) => (
          <NativeSelectOption key={tool.id} value={tool.id}>
            {tool.name}
          </NativeSelectOption>
        ))}
      </NativeSelect>
    ) : null
  if (!open)
    return (
      <Button
        variant="outline"
        className="mt-2"
        disabled={busy}
        onClick={() => setOpen(true)}
      >
        Add a {one}
      </Button>
    )
  return (
    <form
      className="mt-2 grid gap-3 rounded-lg bg-well p-3"
      onSubmit={async (e) => {
        e.preventDefault()
        if (!(await change("POST", { group, name, about: when }))) return
        setOpen(false)
        setName("")
        setWhen("")
      }}
    >
      <Field label="Name" note="Small letters, digits and hyphens">
        {(id) => (
          <Input
            id={id}
            required
            autoFocus
            maxLength={64}
            pattern="[a-z0-9]+(-[a-z0-9]+)*"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        )}
      </Field>
      <Field label="When to use it">
        {(id) => (
          <Input
            id={id}
            required
            value={when}
            onChange={(e) => setWhen(e.target.value)}
          />
        )}
      </Field>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
          Cancel
        </Button>
        <Button type="submit" disabled={busy}>
          Add
        </Button>
      </div>
    </form>
  )
}

function CliCommands(props: {
  agent: Agent
  cli?: Found["cli"]
  busy: boolean
  change: Change
  onScaffold: () => Promise<void>
}) {
  const { agent, cli, busy, change, onScaffold } = props
  const [addingCli, setAddingCli] = useState(false)
  const [open, setOpen] = useState(false)
  const [name, setName] = useState("")
  const [run, setRun] = useState("")
  const [about, setAbout] = useState("")
  const [removing, setRemoving] = useState("")
  const entries = Object.entries(cli?.commands ?? {})

  return (
    <section aria-label="CLI & slash commands">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">CLI &amp; slash commands</h3>
        {cli?.has ? (
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <a
              className="text-primary hover:underline"
              href={linkTo(agent.id, "code", "cli/main.py")}
            >
              cli/main.py
            </a>
            <a
              className="text-primary hover:underline"
              href={linkTo(agent.id, "code", "cli/commands.py")}
            >
              cli/commands.py
            </a>
          </div>
        ) : (
          dock.canEdit && (
            <Button
              variant="outline"
              size="sm"
              disabled={busy || addingCli}
              onClick={async () => {
                setAddingCli(true)
                await onScaffold()
                setAddingCli(false)
              }}
            >
              {addingCli ? (
                "Adding…"
              ) : (
                <>
                  Add <code className="font-mono text-xs">cli/</code> package
                </>
              )}
            </Button>
          )
        )}
      </div>
      <ul className="divide-y rounded-lg border">
        {entries.map(([cmdName, spec]) => (
          <li key={cmdName} className="grid gap-2 p-3">
            <div className="flex items-center gap-x-3">
              <div className="min-w-0 flex-1">
                <h4 className="font-mono text-sm font-medium">/{cmdName}</h4>
                <p className="truncate font-mono text-xs text-muted-foreground">
                  {spec.run}
                </p>
                {spec.about && spec.about !== spec.run && (
                  <p className="text-xs text-muted-foreground">{spec.about}</p>
                )}
              </div>
              {dock.canEdit && (
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={`Remove /${cmdName}`}
                  title="Remove"
                  disabled={busy}
                  onClick={() => setRemoving(cmdName)}
                >
                  <Trash2 />
                </Button>
              )}
            </div>
            {removing === cmdName && (
              <ConfirmInline
                label={`Remove /${cmdName}?`}
                verb="Remove"
                busy={busy}
                onConfirm={async () => {
                  if (await change("DELETE", { group: "commands", name: cmdName }))
                    setRemoving("")
                }}
                onCancel={() => setRemoving("")}
              />
            )}
          </li>
        ))}
        {!entries.length && (
          <li className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm text-muted-foreground">
            <span>None</span>
            {cli?.has_commands && !cli?.has && (
              <a
                className="text-primary hover:underline"
                href={linkTo(agent.id, "code", "cli/commands.py")}
              >
                cli/commands.py
              </a>
            )}
          </li>
        )}
      </ul>
      {dock.canEdit &&
        (!open ? (
          <Button
            variant="outline"
            className="mt-2"
            disabled={busy}
            onClick={() => setOpen(true)}
          >
            Add a command
          </Button>
        ) : (
          <form
            className="mt-2 grid gap-3 rounded-lg bg-well p-3"
            onSubmit={async (e) => {
              e.preventDefault()
              if (
                !(await change("POST", {
                  group: "commands",
                  name,
                  run,
                  ...(about.trim() && { about: about.trim() }),
                }))
              )
                return
              setOpen(false)
              setName("")
              setRun("")
              setAbout("")
            }}
          >
            <Field label="Name" note="Small letters, digits and hyphens">
              {(id) => (
                <Input
                  id={id}
                  required
                  autoFocus
                  maxLength={40}
                  pattern="[a-z0-9]+(-[a-z0-9]+)*"
                  placeholder="test"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              )}
            </Field>
            <Field label="Shell command">
              {(id) => (
                <Input
                  id={id}
                  required
                  placeholder="pytest -q"
                  value={run}
                  onChange={(e) => setRun(e.target.value)}
                />
              )}
            </Field>
            <Field label="Description" note="Optional">
              {(id) => (
                <Input
                  id={id}
                  maxLength={70}
                  placeholder="Run tests"
                  value={about}
                  onChange={(e) => setAbout(e.target.value)}
                />
              )}
            </Field>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="ghost"
                onClick={() => setOpen(false)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={busy}>
                Add
              </Button>
            </div>
          </form>
        ))}
    </section>
  )
}

type WorkEntry = { path: string; size: number; at: number }
type WorkPreview = {
  path: string
  text: string | null
  binary: boolean
  size: number
  truncated: boolean
}

function WorkFiles({ agent, folder }: { agent: Agent; folder: string }) {
  const [open, setOpen] = useState(false)
  const [files, setFiles] = useState<WorkEntry[] | null>(null)
  const [picked, setPicked] = useState<WorkPreview | null>(null)
  const [problem, setProblem] = useState("")

  useEffect(() => {
    if (!open) return
    let current = true
    get<{ files: WorkEntry[] }>(of(agent.id, "/harness/work")).then(
      (res) => {
        if (!current) return
        setFiles(res.files)
        setProblem("")
      },
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [agent.id, open])

  const preview = (rel: string) => {
    if (picked?.path === rel) {
      setPicked(null)
      return
    }
    const encoded = rel.split("/").map(encodeURIComponent).join("/")
    get<WorkPreview>(of(agent.id, `/harness/work/${encoded}`)).then(
      (res) => {
        setPicked(res)
        setProblem("")
      },
      (error) => setProblem(messageOf(error))
    )
  }

  return (
    <section aria-label="Work files">
      <button
        type="button"
        className="mb-2 flex items-center gap-1.5 text-sm font-semibold hover:text-primary"
        onClick={() => setOpen(!open)}
      >
        {open ? (
          <ChevronDownIcon className="size-4" />
        ) : (
          <ChevronRightIcon className="size-4" />
        )}
        <FolderOpenIcon className="size-4 text-muted-foreground" />
        <span>Work files</span>
        <span className="font-mono text-xs font-normal text-muted-foreground">
          {folder}
        </span>
      </button>
      {open && (
        <div className="grid gap-2">
          <Problem>{problem}</Problem>
          {files === null ? (
            <p className="text-sm text-muted-foreground">Loading…</p>
          ) : files.length === 0 ? (
            <p className="rounded-lg border p-3 text-sm text-muted-foreground">
              Empty
            </p>
          ) : (
            <ul className="divide-y rounded-lg border">
              {files.map((one) => (
                <li key={one.path} className="grid gap-2 p-2.5">
                  <button
                    type="button"
                    className="flex w-full items-center gap-2 text-left text-sm hover:text-primary"
                    onClick={() => preview(one.path)}
                  >
                    <FileTextIcon className="size-3.5 shrink-0 text-muted-foreground" />
                    <span className="min-w-0 flex-1 truncate font-mono text-xs">
                      {one.path}
                    </span>
                    <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                      {sizeOf(one.size)}
                    </span>
                  </button>
                  {picked?.path === one.path && (
                    <pre className="max-h-64 overflow-auto rounded bg-well p-2.5 font-mono text-xs whitespace-pre-wrap">
                      {picked.binary
                        ? "(binary file)"
                        : `${picked.text ?? ""}${picked.truncated ? "\n… (truncated)" : ""}`}
                    </pre>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  )
}
