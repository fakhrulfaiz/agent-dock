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
  NativeSelect,
  NativeSelectOptGroup,
  NativeSelectOption,
} from "@/components/ui/native-select"
import { filePath, get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { groupsOf } from "@/lib/groups"
import type { Key, OwnKey } from "@/lib/types"
import { cn } from "@/lib/utils"

type Variable = {
  name: string
  key: string // the name of the key it gets
  group: string // the service it belongs to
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
  agent: "Saved for this agent",
  page: "Saved for all agents",
  start: "From the start of Agent dock",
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
        {groupsOf(variables).map(([group, all]) => (
          <Group key={group} name={group} all={all}>
            {all.map((v) => (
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
            ))}
          </Group>
        ))}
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

/** Those of one service. What fills itself in stays closed. */
function Group(props: {
  name: string
  all: Variable[]
  children: React.ReactNode
}) {
  const [open, setOpen] = useState(() => !props.all.every((v) => v.need))
  return (
    <Collapsible open={open} onOpenChange={setOpen}>
      <h4>
        <CollapsibleTrigger className="flex w-full items-center gap-1.5 rounded-md py-1 text-left text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring">
          <ChevronRightIcon
            aria-hidden
            className={cn(
              "size-3.5 text-muted-foreground transition-transform",
              open && "rotate-90"
            )}
          />
          {props.name}
          <span className="font-normal text-muted-foreground">
            {props.all.length}
          </span>
        </CollapsibleTrigger>
      </h4>
      <CollapsibleContent className="grid gap-3 py-2 pl-5">
        {props.children}
      </CollapsibleContent>
    </Collapsible>
  )
}

const PUBLIC = /^(NEXT_PUBLIC|VITE|REACT_APP|PUBLIC|NUXT_PUBLIC|GATSBY)_/
const plain = (name: string) => name.replace(PUBLIC, "")

type Saved = { agent: string; of: string; name: string }

/** The keys that are saved already: those with this name first, then the shared ones and those of each agent. */
function UseSaved(props: {
  id: string
  one: Variable
  onUse: (same_as: { agent: string; name: string }) => void
  onOnly: (() => void) | null // a key of its own beside a shared one
}) {
  const { id, one } = props
  const [all, setAll] = useState<Saved[] | null>(null)
  useEffect(() => {
    get<{ keys: Key[]; own: OwnKey[] }>("/keys").then(
      ({ keys, own }) =>
        setAll([
          ...keys
            .filter((k) => k.from && k.name !== one.key)
            .map((k) => ({ agent: "", of: "All agents", name: k.name })),
          ...own
            .filter((k) => k.agent.id !== id || k.name !== one.key)
            .map((k) => ({
              agent: k.agent.id,
              of: k.agent.name,
              name: k.name,
            })),
        ]),
      () => setAll([])
    )
  }, [id, one.key])
  if (!all) return null
  const same = all.filter((k) => plain(k.name) === plain(one.name))
  // What pages show to everybody may not be another key by mistake.
  const rest = PUBLIC.test(one.name) ? [] : all.filter((k) => !same.includes(k))
  const owners = [...new Set(rest.map((k) => k.of))]
  if (!all.length && !props.onOnly)
    return <p className="text-xs text-muted-foreground">No other keys yet</p>
  const option = (k: Saved, words: string) => (
    <NativeSelectOption
      key={`${k.agent}/${k.name}`}
      value={`${k.agent}/${k.name}`}
    >
      {words}
    </NativeSelectOption>
  )
  return (
    <NativeSelect
      autoFocus
      aria-label={`Saved key to use for ${one.name}`}
      className="w-full"
      value=""
      onChange={(e) => {
        if (e.target.value === "+") return props.onOnly?.()
        const [agent, name] = e.target.value.split("/")
        props.onUse({ agent, name })
      }}
    >
      <NativeSelectOption value="" disabled>
        {same.length || rest.length || props.onOnly
          ? "Choose a key"
          : "No saved key with this name"}
      </NativeSelectOption>
      {props.onOnly && (
        <NativeSelectOption value="+">
          Another key, for this agent only
        </NativeSelectOption>
      )}
      {same.length > 0 && (
        <NativeSelectOptGroup label="Same name">
          {same.map((k) => option(k, `${k.name} of ${k.of}`))}
        </NativeSelectOptGroup>
      )}
      {owners.map((owner) => (
        <NativeSelectOptGroup key={owner} label={owner}>
          {rest.filter((k) => k.of === owner).map((k) => option(k, k.name))}
        </NativeSelectOptGroup>
      ))}
    </NativeSelect>
  )
}

function Row(props: {
  id: string
  one: Variable
  onSave: (body: object) => Promise<void>
  onRemove: () => Promise<void>
}) {
  const { one } = props
  const [typed, setTyped] = useState<string | null>(null)
  const [choosing, setChoosing] = useState(false)
  const [only, setOnly] = useState(false) // not for the other agents that use this name
  const value = typed ?? one.value ?? ""
  const Field = one.secret ? SecretInput : Input
  return (
    <form
      autoComplete="off"
      className="grid items-center gap-x-3 gap-y-1 min-[700px]:grid-cols-[minmax(0,14rem)_minmax(0,1fr)]"
      onSubmit={async (e) => {
        e.preventDefault()
        await props.onSave(only ? { value, only } : { value })
        setTyped(null)
        setOnly(false)
      }}
    >
      <label
        htmlFor={`var-${one.name}`}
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
              ? `Same as ${one.same_as.name === one.name ? "" : `${one.same_as.name} of `}${one.same_as.agent || "all agents"}`
              : one.from
                ? FROM[one.from]
                : one.later
                  ? `Filled in when you start ${one.later}`
                  : "Missing"}
        </span>
      </label>
      <div className="flex min-w-0 items-center gap-2">
        <Field
          id={`var-${one.name}`}
          className="min-w-0 flex-1 font-mono text-xs"
          placeholder={
            only
              ? "Key for this agent only"
              : one.from === "code"
                ? one.default
                : one.from && !one.value
                  ? "Saved"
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
            title="Use a saved key"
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
            onOnly={
              one.maker
                ? () => {
                    setChoosing(false)
                    setOnly(true)
                    setTyped("")
                  }
                : null
            }
          />
        </div>
      )}
    </form>
  )
}
