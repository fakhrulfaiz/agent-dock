import {
  CheckIcon,
  ChevronRightIcon,
  DicesIcon,
  KeyRoundIcon,
  PlusIcon,
  Trash2Icon,
} from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { Input, SecretInput } from "@/components/ui/input"
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command"
import { filePath, get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import type { Key, OwnKey } from "@/lib/types"
import { cn } from "@/lib/utils"

export type Variable = {
  name: string
  key: string // the name of the key it gets
  same_as: { agent: string; name: string } | null // whose value it uses
  secret: boolean // its value never comes to the page
  maker: string | null // a key of a known provider, which all agents share
  from: "need" | "agent" | "page" | "start" | "file" | "code" | null
  later: string | null // what fills it in once that is started
  default: string // what the code takes when it is empty
  need: string | null // which of what it needs fills it in
  value: string | null
}
type Listed = { variables: Variable[]; suggested: string[] }

// Any long random text will do for these. Others with such names, like STRIPE_SECRET_KEY, come from a service.
const RANDOM =
  /^((DJANGO|FLASK|APP|JWT)_)?SECRET_KEY$|^(SESSION|JWT|AUTH|NEXTAUTH|COOKIE)_SECRET$/

const random = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(32)), (byte) =>
    byte.toString(16).padStart(2, "0")
  ).join("")

const FROM = {
  need: "Filled in",
  agent: "This agent only",
  page: "Shared key",
  start: "Shared key",
  file: "From agent.yaml",
  code: "Optional",
}

/** The variables of env in agent.yaml, each with its value or a field for it. */
export function Variables(props: {
  id: string
  version: string
  open?: boolean // somebody came here for them
}) {
  const { id } = props
  const [listed, setListed] = useState<Listed | null>(null)
  const [problem, setProblem] = useState("")
  const [open, setOpen] = useState<boolean | null>(null) // until a person says, open when something is missing
  const load = useCallback(
    () =>
      get<Listed>(of(id, "/variables")).then(
        (found) => {
          setListed(found)
          setProblem("")
        },
        (error) => setProblem(messageOf(error))
      ),
    [id]
  )
  useEffect(() => {
    void load()
  }, [load, props.version])
  const there = !!listed
  useEffect(() => {
    if (there && props.open)
      document.getElementById("variables")?.scrollIntoView()
  }, [there, props.open])
  const act = async (todo: () => Promise<unknown>) => {
    setProblem("")
    try {
      await todo()
      await load()
      await dock.refresh()
      void dock.open(id, true)
    } catch (error) {
      setProblem(messageOf(error))
    }
  }
  const add = (name: string) =>
    act(async () => {
      const { version } = await get<{ version: string }>(
        filePath(id, "agent.yaml")
      )
      const { env } = await get<{ env: { name: string; key: string }[] }>(
        of(id, "/inside?about=1")
      )
      await send("PUT", of(id, "/settings"), {
        version,
        values: {
          env: [
            ...env.map((e) =>
              e.key === e.name ? e.name : `${e.name}=${e.key}`
            ),
            name,
          ],
        },
      })
    })
  if (!listed) return problem ? <Problem>{problem}</Problem> : null
  const { variables, suggested } = listed
  if (!variables.length && !suggested.length) return null
  const missing = variables.filter((v) => !v.from && !v.later).length
  const filled = variables.filter((v) => v.need)
  const row = (v: Variable) => (
    <Row
      key={v.name}
      id={id}
      one={v}
      onSave={(body) =>
        act(() => send("PUT", of(id, `/variables/${v.name}`), body))
      }
      onRemove={() =>
        act(() => send("DELETE", of(id, `/variables/${v.name}`), {}))
      }
    />
  )
  const shown = open ?? (missing > 0 || !!props.open)
  return (
    <Collapsible
      id="variables"
      open={shown}
      onOpenChange={setOpen}
      className="overflow-hidden rounded-xl bg-well"
    >
      <h3>
        <CollapsibleTrigger className="flex w-full items-center gap-2 px-4 py-3 text-left text-sm font-semibold outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset">
          <ChevronRightIcon
            aria-hidden
            className={cn("size-4 transition-transform", shown && "rotate-90")}
          />
          <span className="min-w-0 flex-1">Environment variables</span>
          {missing > 0 && (
            <span className="rounded-full bg-warn-wash px-2 py-0.5 text-xs font-medium text-warn">
              {missing} missing
            </span>
          )}
        </CollapsibleTrigger>
      </h3>
      <CollapsibleContent className="grid gap-3 border-t p-4">
        <Problem>{problem}</Problem>
        {variables.filter((v) => !v.need).map(row)}
        {filled.length > 0 && <Filled all={filled}>{filled.map(row)}</Filled>}
        {suggested.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-muted-foreground">In the code</span>
            {suggested.map((name) => (
              <Button
                key={name}
                variant="outline"
                size="sm"
                className="max-w-full font-mono text-xs"
                title={`Add ${name} to agent.yaml`}
                aria-label={`Add ${name}`}
                disabled={!dock.canEdit}
                onClick={() => void add(name)}
              >
                <PlusIcon /> <span className="truncate">{name}</span>
              </Button>
            ))}
          </div>
        )}
      </CollapsibleContent>
    </Collapsible>
  )
}

/** Those that a database or so fills in: nothing to do there. */
const Filled = (props: { all: Variable[]; children: React.ReactNode }) => (
  <Collapsible>
    <CollapsibleTrigger className="group flex w-full items-center gap-1.5 rounded-md py-1 text-left text-sm text-muted-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring">
      <ChevronRightIcon
        aria-hidden
        className="size-3.5 transition-transform group-data-[panel-open]:rotate-90"
      />
      {props.all.length} filled in by{" "}
      {[...new Set(props.all.map((v) => v.need))].join(", ")}
    </CollapsibleTrigger>
    <CollapsibleContent className="grid gap-3 pt-2">
      {props.children}
    </CollapsibleContent>
  </Collapsible>
)

const PUBLIC = /^(NEXT_PUBLIC|VITE|REACT_APP|PUBLIC|NUXT_PUBLIC|GATSBY)_/
const plain = (name: string) => name.replace(PUBLIC, "")

type Saved = {
  agent: string // empty: shared
  of: string
  name: string
  maker: string | null
  now: boolean // the one it gets already
}

/** The words as they stand somewhere in the name of the key or the agent, not letters here and there. */
const has = (_: string, asked: string, words?: string[]) => {
  const text = (words ?? []).join(" ").toLowerCase()
  return asked
    .toLowerCase()
    .split(/\s+/)
    .every((word) => text.includes(word))
    ? 1
    : 0
}

/** The keys that are saved already, with a check at the one in use: those with this name first, then others that may fit. */
function UseSaved(props: {
  id: string
  one: Variable
  onUse: (same_as: { agent: string; name: string }) => void
  onShared: () => void // back to the shared key of its own name
}) {
  const { id, one } = props
  const [all, setAll] = useState<Saved[] | null>(null)
  const [problem, setProblem] = useState("")
  useEffect(() => {
    get<{ keys: Key[]; own: OwnKey[] }>("/keys").then(
      ({ keys, own }) =>
        setAll([
          ...own.map((k) => ({
            agent: k.agent.id,
            of: k.agent.id === id ? "This agent only" : k.agent.name,
            name: k.name,
            maker: k.maker,
            now:
              k.agent.id === id
                ? k.name === one.key
                : k.users.some((u) => u.id === id) &&
                  one.same_as?.agent === k.agent.name &&
                  one.same_as.name === k.name,
          })),
          ...keys
            .filter((k) => k.from)
            .map((k) => ({
              agent: "",
              of: k.agents.length
                ? `Shared, used by ${k.agents.length} ${k.agents.length === 1 ? "agent" : "agents"}`
                : "Shared, not used yet",
              name: k.name,
              maker: k.maker,
              now: one.same_as
                ? !one.same_as.agent && one.same_as.name === k.name
                : one.from !== "agent" && k.name === one.key,
            })),
        ]),
      (error) => setProblem(messageOf(error))
    )
  }, [id, one.key, one.from, one.same_as])
  if (!all) return problem ? <Problem>{problem}</Problem> : null
  const same = all.filter((k) => plain(k.name) === plain(one.name) || k.now)
  // What pages show to everybody may not be another key by mistake, and the key
  // of a provider can only be one of a provider.
  const rest = PUBLIC.test(one.name)
    ? []
    : all.filter((k) => !same.includes(k) && (!one.maker || k.maker))
  if (!same.length && !rest.length)
    return <p className="text-xs text-muted-foreground">No saved key fits</p>
  const item = (k: Saved) => (
    <CommandItem
      key={`${k.agent}/${k.name}`}
      value={`${k.agent}/${k.name}`}
      keywords={[k.name, k.of]}
      data-checked={k.now}
      onSelect={() =>
        !k.agent && k.name === one.key
          ? props.onShared()
          : props.onUse({ agent: k.agent, name: k.name })
      }
      disabled={k.now}
      className={k.now ? "opacity-100!" : undefined}
    >
      <span className="grid min-w-0">
        <span className="truncate font-mono text-xs">{k.name}</span>
        <span className="truncate text-xs text-muted-foreground">
          {k.of}
          {k.now && ". In use now"}
        </span>
      </span>
    </CommandItem>
  )
  return (
    <Command
      label={`Saved key to use for ${one.name}`}
      className="h-auto border"
      filter={has}
    >
      {same.length + rest.length > 5 && (
        <CommandInput autoFocus placeholder="Search keys or agents" />
      )}
      <CommandList className="max-h-56">
        <CommandEmpty>No match</CommandEmpty>
        {same.length > 0 && <CommandGroup>{same.map(item)}</CommandGroup>}
        {rest.length > 0 && (
          <CommandGroup heading="Other keys">{rest.map(item)}</CommandGroup>
        )}
      </CommandList>
    </Command>
  )
}

/** One variable, with a field for its value and the way to the key of another agent. */
export function Row(props: {
  id: string
  one: Variable
  onSave: (body: object) => Promise<void>
  onRemove: () => Promise<void>
}) {
  const { one } = props
  const [typed, setTyped] = useState<string | null>(null)
  const [choosing, setChoosing] = useState(false)
  const value = typed ?? one.value ?? ""
  const Field = one.secret ? SecretInput : Input
  return (
    <form
      autoComplete="off"
      className="grid items-center gap-x-3 gap-y-1 min-[700px]:grid-cols-[minmax(0,14rem)_minmax(0,1fr)]"
      onSubmit={async (e) => {
        e.preventDefault()
        await props.onSave({ value, only: true })
        setTyped(null)
      }}
    >
      <label
        htmlFor={`var-${props.id}-${one.name}`}
        className="min-w-0 font-mono text-xs wrap-anywhere"
      >
        {one.name}
        <span
          className={cn(
            "block font-sans",
            one.from || one.later ? "text-muted-foreground" : "text-warn"
          )}
        >
          {one.need
            ? `From ${one.need}`
            : one.same_as
              ? `Same as ${one.same_as.name === one.name ? "" : `${one.same_as.name} of `}${one.same_as.agent || "the shared key"}`
              : one.from
                ? FROM[one.from]
                : one.later
                  ? `Filled in when you start ${one.later}`
                  : "Missing"}
        </span>
      </label>
      <div className="flex min-w-0 items-center gap-2">
        <Field
          id={`var-${props.id}-${one.name}`}
          className="min-w-0 flex-1 font-mono text-xs"
          placeholder={
            one.from === "code"
              ? one.default
              : one.from && !one.value
                ? "••••••••"
                : ""
          }
          disabled={!dock.canEdit || !!one.need}
          value={value}
          onChange={(e) => setTyped(e.target.value)}
        />
        {dock.canEdit && !one.need && (
          <Button
            type="submit"
            variant="outline"
            size="icon"
            title={`Save ${one.name}`}
            aria-label={`Save ${one.name}`}
            disabled={typed === null || !typed.trim()}
          >
            <CheckIcon />
          </Button>
        )}
        {dock.canEdit && !one.from && !one.later && RANDOM.test(one.name) && (
          <Button
            variant="outline"
            size="icon"
            title="Make a random one"
            aria-label={`Make a random ${one.name}`}
            onClick={() => void props.onSave({ value: random() })}
          >
            <DicesIcon />
          </Button>
        )}
        {dock.canEdit && !one.need && (one.secret || one.maker) && (
          <Button
            variant="ghost"
            size="icon"
            title={one.from ? "Change to another saved key" : "Use a saved key"}
            aria-label={`Use a saved key for ${one.name}`}
            aria-expanded={choosing}
            onClick={() => setChoosing(!choosing)}
          >
            <KeyRoundIcon />
          </Button>
        )}
        {dock.canEdit && one.from === "agent" && (
          <Button
            variant="ghost"
            size="icon"
            title={`Remove ${one.name}`}
            aria-label={`Remove ${one.name}`}
            onClick={() => {
              setTyped(null)
              void props.onRemove()
            }}
          >
            <Trash2Icon />
          </Button>
        )}
      </div>
      {choosing && (
        <div className="min-[700px]:col-start-2">
          <UseSaved
            id={props.id}
            one={one}
            onUse={(same_as) => {
              setChoosing(false)
              setTyped(null)
              void props.onSave({ same_as })
            }}
            onShared={() => {
              setChoosing(false)
              setTyped(null)
              void props.onRemove()
            }}
          />
        </div>
      )}
    </form>
  )
}
