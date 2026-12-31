import {
  ChevronRightIcon,
  PlusIcon,
  SearchIcon,
  Trash2Icon,
} from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { AddKey } from "@/components/add-key"
import { KeyChoice } from "@/components/key-choice"
import { Card, Problem, Quiet } from "@/components/form"
import { UsualModel } from "@/components/ai-model"
import { Prices } from "@/components/prices"
import { Programs } from "@/components/programs"
import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { SecretInput } from "@/components/ui/input"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
} from "@/components/ui/input-group"
import { Row as VariableRow, type Variable } from "@/components/variables"
import { filePath, get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { linkTo } from "@/lib/route"
import type { Inside, Key, Maker } from "@/lib/types"
import { cn } from "@/lib/utils"

type OfAgent = {
  id: string
  name: string
  variables: Variable[]
  shared: { name: string; set: boolean }[] // for its connection or its MCP servers
}
type Listed = {
  locked: boolean
  keys: Key[]
  by_agent: OfAgent[]
  makers: Maker[]
}

const FROM = {
  page: "Set here",
  start: "Set where agent-dock was started",
}
const NOTE = "Saved encrypted, never shown again."
const LOCKED = "DOCK_TOKEN changed. Set the keys again."

function useKeys(version: string) {
  const [listed, setListed] = useState<Listed | null>(null)
  const [problem, setProblem] = useState("")
  const load = useCallback(
    () =>
      get<Listed>("/keys").then(
        (found) => {
          setListed(found)
          setProblem("")
        },
        (error) => setProblem(messageOf(error))
      ),
    []
  )
  useEffect(() => {
    void load()
  }, [load, version])
  return { listed, problem, load }
}

/** The keys one agent needs, those of its MCP servers too. */
export function AgentKeys(props: {
  id: string
  version: string
  env: Inside["env"]
  connection: Inside["connection"]
}) {
  const { id } = props
  const { listed, problem, load } = useKeys(props.version)
  const again = async () => {
    await load()
    await dock.refresh()
    await dock.open(id, true)
  }
  // Those of env are under Environment variables.
  const mine = listed?.keys.filter(
    (k) =>
      k.agents.some((a) => a.id === id) &&
      !props.env.some((e) => e.key === k.name)
  )
  if (listed && !mine?.length && !problem) return null
  return (
    <Card title="Keys" note={NOTE}>
      <Problem>{problem || (listed?.locked ? LOCKED : "")}</Problem>
      {mine?.length ? (
        <Rows
          keys={mine}
          besides={id}
          onChange={again}
          choose={(key) => {
            const variable = key.agents.find((a) => a.id === id)?.for[0]
            return (
              variable && (
                <Choose
                  key={key.name}
                  id={id}
                  variable={variable}
                  now={key.name}
                  keys={listed?.keys ?? []}
                  env={props.env}
                  connection={props.connection}
                  onChange={again}
                />
              )
            )
          }}
        />
      ) : null}
    </Card>
  )
}

/** Gives the agent another key for one of its variables. */
function Choose(props: {
  id: string
  variable: string
  now: string // the key it gets
  keys: Key[]
  env: Inside["env"]
  connection: Inside["connection"]
  onChange: () => Promise<void>
}) {
  const { id, variable, now, keys, env } = props
  const connection =
    props.connection?.variable === variable ? props.connection : null
  // The agent is still being looked at after a change: its other keys may be old.
  const stale =
    (connection ?? env.find((e) => e.name === variable))?.key !== now
  const [name, setName] = useState(now)
  const [value, setValue] = useState("")
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  const [round, setRound] = useState(0) // starts the choice anew
  const known = name === variable || keys.some((k) => k.name === name)
  const save = async (key: string) => {
    setBusy(true)
    setProblem("")
    try {
      if (value.trim() && !known)
        await send("PUT", `/keys/${encodeURIComponent(key)}`, { value })
      const { version } = await get<{ version: string }>(
        filePath(id, "agent.yaml")
      )
      await send("PUT", of(id, "/settings"), {
        version,
        values: connection
          ? {
              connection:
                key === variable ? connection.id : `${connection.id}=${key}`,
            }
          : {
              env: env.map((e) => {
                const to = e.name === variable ? key : e.key
                return to === e.name ? e.name : `${e.name}=${to}`
              }),
            },
      })
      setValue("")
      await props.onChange()
    } catch (error) {
      setProblem(messageOf(error))
      if (known) setName(now)
    }
    setBusy(false)
  }
  return (
    <form
      autoComplete="off"
      className="grid gap-2"
      onSubmit={(e) => {
        e.preventDefault()
        void save(name)
      }}
    >
      <div className="flex flex-wrap items-start gap-2">
        <KeyChoice
          key={round}
          variable={variable}
          keys={keys}
          value={name}
          disabled={busy || stale || !dock.canEdit}
          onChange={(next) => {
            setName(next)
            const there = next === variable || keys.some((k) => k.name === next)
            if (there && next !== now) void save(next)
          }}
        />
        {!known && (
          <>
            <SecretInput
              required
              aria-label="The new key"
              placeholder="Paste the key"
              className="min-w-0 flex-1 basis-48 font-mono text-xs"
              value={value}
              onChange={(e) => setValue(e.target.value)}
            />
            <Button type="submit" disabled={busy}>
              Use this key
            </Button>
            <Button
              variant="ghost"
              disabled={busy}
              onClick={() => {
                setName(now)
                setValue("")
                setProblem("")
                setRound(round + 1)
              }}
            >
              Cancel
            </Button>
          </>
        )}
      </div>
      <Problem>{problem}</Problem>
    </form>
  )
}

type KeysTab = "keys" | "models" | "tools"

export function KeysPage() {
  const { listed, problem, load } = useKeys("")
  const [adding, setAdding] = useState(false)
  const [tab, setTab] = useState<KeysTab>("keys")
  if (!listed) return <Quiet>{problem || "Loading…"}</Quiet>
  const again = async () => {
    await load()
    await dock.refresh()
  }
  const given = listed.keys.filter((k) => k.from)
  const tabs: { id: KeysTab; label: string }[] = [
    { id: "keys", label: "Keys" },
    { id: "models", label: "Models & providers" },
    { id: "tools", label: "Programs & prices" },
  ]
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="shrink-0 border-b px-6 pt-5 pb-3">
        <div className="flex max-w-4xl flex-wrap items-center gap-3">
          <h1 className="min-w-0 flex-1 text-xl font-semibold tracking-tight">
            Keys &amp; models
          </h1>
          {dock.canEdit && tab === "keys" && !adding && (
            <Button onClick={() => setAdding(true)}>
              <PlusIcon /> Add key
            </Button>
          )}
        </div>
        <div
          role="tablist"
          aria-label="Keys and models sections"
          className="mt-3 flex flex-wrap items-center gap-1"
          onKeyDown={(e) => {
            const i = tabs.findIndex((t) => t.id === tab)
            if (i < 0) return
            let next = -1
            if (e.key === "ArrowRight") next = (i + 1) % tabs.length
            else if (e.key === "ArrowLeft")
              next = (i - 1 + tabs.length) % tabs.length
            else if (e.key === "Home") next = 0
            else if (e.key === "End") next = tabs.length - 1
            if (next < 0) return
            e.preventDefault()
            setTab(tabs[next].id)
            document.getElementById(`keys-tab-${tabs[next].id}`)?.focus()
          }}
        >
          {tabs.map((t) => (
            <Button
              key={t.id}
              id={`keys-tab-${t.id}`}
              type="button"
              role="tab"
              tabIndex={tab === t.id ? 0 : -1}
              aria-selected={tab === t.id}
              aria-controls={`keys-panel-${t.id}`}
              variant={tab === t.id ? "secondary" : "ghost"}
              size="sm"
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </Button>
          ))}
        </div>
      </div>
      <div
        id={`keys-panel-${tab}`}
        role="tabpanel"
        aria-labelledby={`keys-tab-${tab}`}
        className="min-h-0 flex-1 overflow-y-auto"
      >
        <div className="grid max-w-4xl gap-6 p-6">
          {tab === "keys" && (
            <>
              {adding && (
                <AddKey
                  keys={listed.keys}
                  makers={listed.makers}
                  onAdded={async () => {
                    await again()
                    setAdding(false)
                  }}
                  onClose={() => setAdding(false)}
                />
              )}
              <Card title="Keys" note={NOTE}>
                <Problem>{problem || (listed.locked ? LOCKED : "")}</Problem>
                {given.length > 0 && (
                  <section className="grid gap-2">
                    <h4 className="text-sm font-medium">For all agents</h4>
                    <Rows keys={given} onChange={again} />
                  </section>
                )}
                {listed.by_agent.length > 0 && (
                  <ByAgent all={listed.by_agent} onChange={again} />
                )}
                {!listed.by_agent.length && !given.length && (
                  <p className="text-sm text-muted-foreground">No keys yet</p>
                )}
              </Card>
            </>
          )}
          {tab === "models" && <UsualModel />}
          {tab === "tools" && (
            <>
              <Programs />
              <Prices />
            </>
          )}
        </div>
      </div>
    </div>
  )
}

const Rows = (props: {
  keys: Key[]
  besides?: string
  onChange: () => Promise<void>
  choose?: (key: Key) => React.ReactNode
}) => (
  <ul className="divide-y rounded-lg bg-well">
    {props.keys.map((key) => (
      <Row
        key={key.name}
        of={key}
        besides={props.besides}
        onChange={props.onChange}
        choose={props.choose?.(key)}
      />
    ))}
  </ul>
)

const missingOf = (one: OfAgent) =>
  one.variables.filter((v) => !v.from).length +
  one.shared.filter((k) => !k.set).length
const ownOf = (one: OfAgent) =>
  one.variables.filter((v) => v.from === "agent").length

const FEW = 10 // agents to see before "Show all"

/** One line for each agent, those that miss a key first. A line opens to its keys. */
function ByAgent(props: { all: OfAgent[]; onChange: () => Promise<void> }) {
  const [words, setWords] = useState("")
  const [only, setOnly] = useState(false)
  const [full, setFull] = useState(false)
  const [open, setOpen] = useState("")
  // The order of the first look, so that a line stays where it is when its key is saved.
  const [order] = useState(() =>
    [...props.all]
      .sort(
        (a, b) =>
          Number(missingOf(b) > 0) - Number(missingOf(a) > 0) ||
          Number(ownOf(b) > 0) - Number(ownOf(a) > 0) ||
          a.name.localeCompare(b.name)
      )
      .map((one) => one.id)
  )
  const place = (one: OfAgent) => {
    const at = order.indexOf(one.id)
    return at < 0 ? order.length : at
  }
  const missing = props.all.filter((one) => missingOf(one) > 0).length
  const asked = words.trim().toLowerCase()
  const found = props.all
    .filter(
      (one) =>
        (!only || missingOf(one) > 0 || one.id === open) &&
        [one.name, ...one.variables, ...one.shared].some((x) =>
          (typeof x === "string" ? x : x.name).toLowerCase().includes(asked)
        )
    )
    .sort((a, b) => place(a) - place(b))
  const shown = full || asked ? found : found.slice(0, FEW)
  return (
    <section className="grid gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="mr-auto text-sm font-medium">
          By agent{" "}
          <span className="font-normal text-muted-foreground tabular-nums">
            {props.all.length}
          </span>
        </h4>
        {(missing > 0 || only) && (
          <Button
            size="sm"
            variant={only ? "secondary" : "ghost"}
            aria-pressed={only}
            onClick={() => {
              setOpen("")
              setOnly(!only)
            }}
          >
            Missing <span className="text-warn tabular-nums">{missing}</span>
          </Button>
        )}
        {props.all.length > 5 && (
          <InputGroup className="w-full sm:w-64">
            <InputGroupAddon>
              <SearchIcon />
            </InputGroupAddon>
            <InputGroupInput
              aria-label="Search agents or keys"
              placeholder="Search agents or keys"
              value={words}
              onChange={(e) => setWords(e.target.value)}
              onKeyDown={(e) => e.key === "Escape" && setWords("")}
            />
          </InputGroup>
        )}
      </div>
      {shown.length > 0 ? (
        <ul className="divide-y overflow-hidden rounded-lg bg-well">
          {shown.map((one) => (
            <KeysOf
              key={one.id}
              of={one}
              open={open === one.id}
              onOpen={(now) => setOpen(now ? one.id : "")}
              onChange={props.onChange}
            />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">
          {asked ? "No match" : "No agent misses a key"}
        </p>
      )}
      {!asked && found.length > FEW && (
        <Button
          variant="ghost"
          size="sm"
          className="justify-self-start"
          onClick={() => setFull(!full)}
        >
          {full ? "Show fewer" : `Show all ${found.length}`}
        </Button>
      )}
    </section>
  )
}

/** One agent as a line; open, its keys: its own, those of all agents, or the one of another agent. */
function KeysOf(props: {
  of: OfAgent
  open: boolean
  onOpen: (open: boolean) => void
  onChange: () => Promise<void>
}) {
  const { id, name, variables, shared } = props.of
  const [problem, setProblem] = useState("")
  const missing = missingOf(props.of)
  const own = ownOf(props.of)
  const act = async (method: "PUT" | "DELETE", key: string, body: object) => {
    setProblem("")
    try {
      await send(method, of(id, `/variables/${key}`), body)
      await props.onChange()
    } catch (error) {
      setProblem(messageOf(error))
    }
  }
  return (
    <Collapsible render={<li />} open={props.open} onOpenChange={props.onOpen}>
      <CollapsibleTrigger className="flex min-h-10 w-full items-center gap-2 px-3 py-2 text-left text-sm outline-none hover:bg-accent/50 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset">
        <ChevronRightIcon
          aria-hidden
          className={cn(
            "size-4 shrink-0 text-muted-foreground transition-transform",
            props.open && "rotate-90"
          )}
        />
        <span className="min-w-0 flex-1 truncate">{name}</span>
        <span
          className={cn(
            "shrink-0 text-xs tabular-nums",
            missing ? "text-warn" : "text-muted-foreground"
          )}
        >
          {missing ? `${missing} missing` : own ? `${own} own` : "Shared"}
        </span>
      </CollapsibleTrigger>
      <CollapsibleContent className="grid gap-3 px-3 pt-1 pb-4 sm:pl-9">
        <Problem>{problem}</Problem>
        {variables.map((v) => (
          <VariableRow
            key={v.name}
            id={id}
            one={v}
            onSave={(body) => act("PUT", v.name, body)}
            onRemove={() => act("DELETE", v.name, {})}
          />
        ))}
        {shared.map((one) => (
          <p key={one.name} className="font-mono text-xs wrap-anywhere">
            {one.name}
            <span
              className={cn(
                "block font-sans",
                one.set ? "text-muted-foreground" : "text-warn"
              )}
            >
              {one.set ? "Shared key" : "Missing"}
            </span>
          </p>
        ))}
        <a
          href={linkTo(id, "settings")}
          className="justify-self-start text-xs text-muted-foreground underline underline-offset-3 hover:text-foreground"
        >
          {shared.length > 0 ? "Change in Settings" : "All settings"}
        </a>
      </CollapsibleContent>
    </Collapsible>
  )
}

type Tried = { works: boolean | null; says: string }

function Row(props: {
  of: Key
  besides?: string
  onChange: () => Promise<void>
  choose?: React.ReactNode
}) {
  const { name, from, agents, maker } = props.of
  const [tried, setTried] = useState<Tried | null>(null)
  const [doing, setDoing] = useState<"" | "set" | "remove">("")
  const [value, setValue] = useState("")
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  const others = agents.filter((a) => a.id !== props.besides)
  const close = () => {
    setDoing("")
    setValue("")
    setProblem("")
  }
  const attempt = async () => {
    setBusy(true)
    setProblem("")
    try {
      setTried(await send("POST", `/keys/${encodeURIComponent(name)}/try`, {}))
    } catch (error) {
      setProblem(messageOf(error))
    }
    setBusy(false)
  }
  const save = async (method: "PUT" | "DELETE", body: object) => {
    setBusy(true)
    setTried(null)
    try {
      await send(method, `/keys/${encodeURIComponent(name)}`, body)
      close()
      await props.onChange()
    } catch (error) {
      setProblem(messageOf(error))
    }
    setBusy(false)
  }
  return (
    <li className="grid gap-2 px-3 py-2.5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1 basis-56">
          <p className="font-mono text-xs leading-5 font-medium wrap-anywhere">
            {name}
          </p>
          <p className="text-xs text-muted-foreground">
            <span className={from ? "text-ok" : "text-warn"}>
              {from ? FROM[from] : "Not set"}
            </span>
            {others.length > 0 && (
              <>
                . {props.besides ? "Also used by" : "Used by"}{" "}
                {(others.length > 4 ? others.slice(0, 3) : others).map(
                  (a, i) => (
                    <span key={a.id}>
                      {i > 0 && ", "}
                      <a
                        href={linkTo(a.id, "settings")}
                        className="underline underline-offset-3"
                      >
                        {a.name}
                      </a>
                    </span>
                  )
                )}
                {others.length > 4 && ` and ${others.length - 3} more`}
              </>
            )}
            {!agents.length && ". No agent uses it yet"}
          </p>
          <p
            role="status"
            className={cn(
              "text-xs empty:hidden",
              tried?.works
                ? "text-ok"
                : tried?.works === false
                  ? "text-destructive"
                  : "text-warn"
            )}
          >
            {tried?.says}
          </p>
        </div>
        {dock.canEdit && !doing && (
          <div className="flex gap-2">
            {maker && from && (
              <Button
                variant="ghost"
                size="sm"
                disabled={busy}
                aria-label={`Check ${name}`}
                title="Free"
                onClick={() => void attempt()}
              >
                {busy ? "Checking…" : "Check"}
              </Button>
            )}
            {(agents.length > 0 || from === "page") && (
              <Button
                variant="outline"
                size="sm"
                aria-label={`${from ? "Replace" : "Set"} ${name}`}
                onClick={() => setDoing("set")}
              >
                {from ? "Replace" : "Set"}
              </Button>
            )}
            {from === "page" && (
              <Button
                title="Remove"
                variant="ghost"
                size="icon-sm"
                aria-label={`Remove ${name}`}
                onClick={() => setDoing("remove")}
              >
                <Trash2Icon />
              </Button>
            )}
          </div>
        )}
      </div>
      {!doing && props.choose}
      {doing === "set" && (
        <form
          autoComplete="off"
          className="flex flex-wrap gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            void save("PUT", { value })
          }}
        >
          <SecretInput
            autoFocus
            required
            aria-label={`Value of ${name}`}
            placeholder="Paste the key"
            className="min-w-0 flex-1 basis-56 font-mono text-xs"
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
          <Button type="submit" disabled={busy || !value.trim()}>
            Save key
          </Button>
          <Button variant="ghost" disabled={busy} onClick={close}>
            Cancel
          </Button>
        </form>
      )}
      {doing === "remove" && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="min-w-0 flex-1 basis-56">
            Remove this key
            {agents.length ? " for every agent that uses it" : ""}?
          </span>
          <Button
            variant="destructive"
            size="sm"
            disabled={busy}
            onClick={() => void save("DELETE", {})}
          >
            Remove key
          </Button>
          <Button variant="outline" size="sm" disabled={busy} onClick={close}>
            Keep
          </Button>
        </div>
      )}
      <Problem>{problem}</Problem>
    </li>
  )
}
