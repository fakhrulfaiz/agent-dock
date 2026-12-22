// All agents: found by their name, by what they are made with and by how they are, in groups.
import {
  ActivityIcon,
  ChevronRightIcon,
  ListFilterIcon,
  LogOutIcon,
  KeyRoundIcon,
  PlugIcon,
  PlusIcon,
  SearchIcon,
  WorkflowIcon,
  type LucideIcon,
} from "lucide-react"
import { useId, useState } from "react"

import { AgentTile } from "@/components/agent-tile"
import { BrandIcons } from "@/components/brand-icon"
import { Glider } from "@/components/glider"
import { StateIcon } from "@/components/state"
import { ThemeButton } from "@/components/theme-button"
import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { dock, kept } from "@/lib/dock"
import { STATES } from "@/lib/format"
import { linkTo } from "@/lib/route"
import type { Agent } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

const NEEDS = ["input_required", "needs_key", "failed"]
const WORKS = ["running", "queued", "starting", "stopping"]
const HOW = [
  ["needs", "Needs you"],
  ["works", "Working"],
  ["ready", "Ready"],
] as const
type How = (typeof HOW)[number][0]
const howOf = (agent: Agent): How => {
  const state = dock.stateOf(agent)
  return NEEDS.includes(state)
    ? "needs"
    : WORKS.includes(state)
      ? "works"
      : "ready"
}

const GROUPS = [
  ["framework", "Framework"],
  ["state", "State"],
  ["none", "No groups"],
] as const
type By = (typeof GROUPS)[number][0]

type Group = { id: string; name: string; icon?: string; agents: Agent[] }

function groupsOf(agents: Agent[], by: By): Group[] {
  if (by === "none") return [{ id: "all", name: "", agents }]
  if (by === "state")
    return HOW.map(([id, name]) => ({
      id,
      name,
      agents: agents.filter((a) => howOf(a) === id),
    })).filter((g) => g.agents.length)
  return Object.entries(dock.kinds)
    .map(([id, kind]) => ({
      id,
      name: kind.name,
      icon: kind.icon,
      agents: agents.filter((a) => a.framework === id),
    }))
    .concat({
      id: "",
      name: "Other",
      icon: "",
      agents: agents.filter((a) => !dock.kinds[a.framework]),
    })
    .filter((g) => g.agents.length)
}

export function AgentList(props: { open?: string; page: string }) {
  const { open, page } = props
  const { agents, runs, questions, canEdit } = useWatched(dock)
  const [words, setWords] = useState("")
  const [kind, setKind] = useState("") // only this framework
  const [how, setHow] = useState<How | "">("")
  const [by, setBy] = useState<By>(
    () => GROUPS.find(([id]) => id === kept.get("group"))?.[0] ?? "framework"
  )
  const [shut, setShut] = useState<string[]>(
    () => kept.get("shut")?.split(" ").filter(Boolean) ?? []
  )
  const [leaving, setLeaving] = useState(false)
  const wanted = words.trim().toLowerCase()
  const kinds = Object.entries(dock.kinds)
    .map(([id, k]) => ({
      ...k,
      id,
      // Its agents know best: a coding agent has the logo of its program.
      icons: [
        ...new Set(agents.filter((a) => a.framework === id).map((a) => a.icon)),
      ].slice(0, 3),
      count: agents.filter((a) => a.framework === id).length,
    }))
    .filter((k) => k.count)
  const only = kinds.some((k) => k.id === kind) ? kind : ""
  const shown = agents.filter(
    (a) =>
      `${a.name} ${a.id} ${a.model ?? ""}`.toLowerCase().includes(wanted) &&
      (!only || a.framework === only) &&
      (!how || howOf(a) === how)
  )
  const filtered = Boolean(wanted || only || how)
  const groups = groupsOf(shown, by)
  const keyless = agents.filter((a) => a.state === "needs_key").length
  const clear = () => {
    setWords("")
    setKind("")
    setHow("")
  }
  return (
    <nav
      aria-label="Agents"
      className="flex h-full min-h-0 flex-col bg-sidebar text-sidebar-foreground"
    >
      <div className="flex h-12 shrink-0 items-center gap-2 px-2">
        <span
          aria-hidden
          className="grid size-7 place-items-center rounded-lg bg-strong text-white"
        >
          <WorkflowIcon className="size-4" />
        </span>
        <h1 className="flex-1 text-[15px] font-semibold tracking-tight">
          Agent dock
        </h1>
        {canEdit && (
          <Button
            size="sm"
            aria-current={page === "new" ? "page" : undefined}
            nativeButton={false}
            render={<a href="#/new" />}
          >
            <PlusIcon /> New
          </Button>
        )}
      </div>

      <div className="grid shrink-0 gap-2 px-2 pt-1 pb-2">
        <InputGroup className="bg-card dark:bg-card">
          <InputGroupAddon>
            <SearchIcon />
          </InputGroupAddon>
          <InputGroupInput
            aria-label="Search agents"
            placeholder="Search agents"
            value={words}
            onChange={(e) => setWords(e.target.value)}
            onKeyDown={(e) => e.key === "Escape" && setWords("")}
          />
          <InputGroupAddon align="inline-end">
            <Choices
              by={by}
              how={how}
              agents={agents}
              onBy={(next) => {
                setBy(next)
                kept.set("group", next)
              }}
              onHow={setHow}
            />
          </InputGroupAddon>
        </InputGroup>
        {kinds.length > 1 && (
          <div
            role="group"
            aria-label="Show only one framework"
            className="-mx-0.5 flex flex-wrap gap-0.5"
          >
            {kinds.map((k) => (
              <button
                key={k.id}
                type="button"
                aria-pressed={k.id === only}
                aria-label={`${k.name}, ${k.count}`}
                title={k.name}
                className="flex h-7 items-center gap-1.5 rounded-md border border-transparent px-1.5 text-xs text-muted-foreground tabular-nums transition-colors outline-none hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring aria-pressed:border-primary aria-pressed:bg-accent aria-pressed:text-accent-foreground"
                onClick={() => setKind(k.id === only ? "" : k.id)}
              >
                <span
                  className={cn(
                    "transition-opacity",
                    only && k.id !== only && "opacity-45"
                  )}
                >
                  <BrandIcons names={k.icons} />
                </span>
                {k.count}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        <div className="relative isolate grid grid-cols-[minmax(0,1fr)] gap-1.5">
          <Glider
            to={shown.some((a) => a.id === open) ? open! : ""}
            className="-z-10 rounded-lg border bg-sidebar-accent shadow-xs"
          />
          {groups.map((g) => (
            <Section
              key={`${by} ${g.id}`}
              group={g}
              // What is looked for is never hidden in a group that is shut.
              open={filtered || !shut.includes(`${by}:${g.id}`)}
              onOpen={(on) => {
                const key = `${by}:${g.id}`
                const next = shut.filter((one) => one !== key)
                if (!on) next.push(key)
                setShut(next)
                kept.set("shut", next.join(" "))
              }}
            >
              {g.agents.map((a) => (
                <Row
                  key={a.id}
                  agent={a}
                  open={a.id === open}
                  framework={by !== "framework"}
                />
              ))}
            </Section>
          ))}
          {!shown.length && (
            <div className="grid justify-items-start gap-2 px-2 pt-2 text-sm text-muted-foreground">
              {filtered ? "No agent fits" : "No agents yet"}
              {filtered && (
                <Button variant="outline" size="sm" onClick={clear}>
                  Show all
                </Button>
              )}
            </div>
          )}
        </div>
      </div>

      {leaving ? (
        <div
          role="alert"
          className="from-below grid gap-2 border-t border-sidebar-border p-3 text-sm"
        >
          What you typed and did not save will be lost.
          <span className="flex gap-2">
            <Button
              variant="destructive"
              size="sm"
              onClick={() => dock.signOut()}
            >
              Sign out
            </Button>
            <Button
              variant="outline"
              size="sm"
              autoFocus
              onClick={() => setLeaving(false)}
            >
              Stay
            </Button>
          </span>
        </div>
      ) : (
        <div className="grid shrink-0 gap-0.5 border-t border-sidebar-border p-2">
          <Place
            name="activity"
            page={page}
            icon={ActivityIcon}
            label="Activity"
          >
            {runs.length > 0 && (
              <span className="text-xs font-normal text-primary tabular-nums">
                {runs.length} running
              </span>
            )}
            {questions.length > 0 && (
              <span className="pops ml-auto rounded-full bg-warn px-1.5 text-xs text-background tabular-nums">
                {questions.length}
                <span className="sr-only"> waiting for you</span>
              </span>
            )}
          </Place>
          <Place
            name="keys"
            page={page}
            icon={KeyRoundIcon}
            label="Keys and accounts"
          >
            {keyless > 0 && (
              <span
                className="ml-auto rounded-full bg-warn px-1.5 text-xs text-background tabular-nums"
                title="Agents that need a key"
              >
                {keyless}
                <span className="sr-only"> agents need a key</span>
              </span>
            )}
          </Place>
          <Place
            name="connect"
            page={page}
            icon={PlugIcon}
            label="Connect other apps"
          />
          <div className="mt-1 grid grid-cols-2 gap-1 border-t border-sidebar-border pt-1.5 text-muted-foreground">
            <ThemeButton className="justify-start px-2 font-normal" />
            <Button
              variant="ghost"
              size="sm"
              className="justify-start px-2 font-normal"
              onClick={() =>
                dock.anyUnsaved ? setLeaving(true) : dock.signOut()
              }
            >
              <LogOutIcon /> Sign out
            </Button>
          </div>
        </div>
      )}
    </nav>
  )
}

/** A page about all agents. */
function Place(props: {
  name: string
  page: string // the open one
  icon: LucideIcon
  label: string
  children?: React.ReactNode
}) {
  const { icon: Icon } = props
  return (
    <a
      href={`#/${props.name}`}
      aria-current={props.page === props.name ? "page" : undefined}
      className="flex h-8 min-w-0 items-center gap-2 rounded-lg px-2 text-sm font-medium transition-colors outline-none hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring aria-[current]:bg-sidebar-accent"
    >
      <Icon aria-hidden className="size-4 shrink-0" />
      <span className="truncate">{props.label}</span>
      {props.children}
    </a>
  )
}

/** How the list is grouped, and which state it shows. */
function Choices(props: {
  by: By
  how: How | ""
  agents: Agent[]
  onBy: (by: By) => void
  onHow: (how: How | "") => void
}) {
  const { by, how, agents } = props
  return (
    <Popover>
      <PopoverTrigger
        render={
          <InputGroupButton
            size="icon-xs"
            aria-label={
              how ? "Group and filter, a filter is on" : "Group and filter"
            }
            title="Group and filter"
            className={cn(how && "bg-accent text-primary")}
          />
        }
      >
        <ListFilterIcon />
      </PopoverTrigger>
      <PopoverContent
        align="start"
        className="w-56 gap-3"
        // It sits in the box of the search, which takes the focus on a click.
        onClick={(e) => e.stopPropagation()}
      >
        <Options
          label="Group by"
          options={GROUPS.map(([id, name]) => ({ id, name }))}
          value={by}
          onChange={props.onBy}
        />
        <Options
          label="Show"
          options={[
            { id: "" as const, name: "All", count: agents.length },
            ...HOW.map(([id, name]) => ({
              id,
              name,
              count: agents.filter((a) => howOf(a) === id).length,
            })),
          ]}
          value={how}
          onChange={props.onHow}
        />
      </PopoverContent>
    </Popover>
  )
}

function Options<T extends string>(props: {
  label: string
  options: { id: T; name: string; count?: number }[]
  value: T
  onChange: (value: T) => void
}) {
  const name = useId()
  return (
    <fieldset>
      <legend className="px-1.5 pb-1 text-xs font-medium text-muted-foreground">
        {props.label}
      </legend>
      {props.options.map((o) => (
        <label
          key={o.id}
          className="flex h-7 cursor-pointer items-center gap-2 rounded-md px-1.5 text-sm hover:bg-muted has-focus-visible:ring-2 has-focus-visible:ring-ring"
        >
          <input
            type="radio"
            name={name}
            className="size-3.5 accent-primary outline-none"
            checked={o.id === props.value}
            onChange={() => props.onChange(o.id)}
          />
          {o.name}
          {o.count !== undefined && (
            <span className="ml-auto text-xs text-muted-foreground tabular-nums">
              {o.count}
            </span>
          )}
        </label>
      ))}
    </fieldset>
  )
}

function Section(props: {
  group: Group
  open: boolean
  onOpen: (open: boolean) => void
  children: React.ReactNode
}) {
  const { group } = props
  const rows = (
    <ul className="grid grid-cols-[minmax(0,1fr)] gap-0.5">{props.children}</ul>
  )
  if (!group.name) return rows
  const waiting = group.agents.filter((a) => howOf(a) === "needs").length
  return (
    <Collapsible open={props.open} onOpenChange={props.onOpen}>
      <CollapsibleTrigger className="group/head flex h-7 w-full items-center gap-1.5 rounded-md px-1.5 text-xs font-medium text-muted-foreground transition-colors outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
        <ChevronRightIcon
          aria-hidden
          className="size-3.5 transition-transform duration-200 ease-out-expo group-aria-expanded/head:rotate-90 motion-reduce:transition-none"
        />
        {group.name}
        <span className="font-normal tabular-nums">{group.agents.length}</span>
        {!props.open && waiting > 0 && (
          <span className="ml-auto text-warn">{waiting} waiting</span>
        )}
      </CollapsibleTrigger>
      <CollapsibleContent className="h-(--collapsible-panel-height) overflow-hidden transition-[height,opacity] duration-200 ease-out-expo data-ending-style:h-0 data-ending-style:opacity-0 data-starting-style:h-0 data-starting-style:opacity-0 motion-reduce:transition-none">
        {rows}
      </CollapsibleContent>
    </Collapsible>
  )
}

function Row(props: { agent: Agent; open: boolean; framework: boolean }) {
  const { agent: a, open } = props
  const state = dock.stateOf(a)
  const more = props.framework
    ? dock.kindOf(a).name
    : (a.model ?? a.description)
  return (
    <li>
      <a
        href={linkTo(a.id)}
        aria-current={open ? "page" : undefined}
        className={cn(
          "flex min-h-11 items-center gap-2.5 rounded-lg px-1.5 py-1 transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring",
          !open && "hover:bg-sidebar-accent/55"
        )}
      >
        <AgentTile icon={a.icon} live={state === "running"} />
        <span className="min-w-0 flex-1">
          <span
            className={cn(
              "block truncate text-sm leading-5",
              open ? "font-semibold" : "font-medium"
            )}
          >
            {a.name}
          </span>
          {state === "ready" ? (
            more && (
              <span className="block truncate text-xs leading-4 text-muted-foreground">
                {more}
              </span>
            )
          ) : (
            <span
              className={cn(
                "flex items-center gap-1 text-xs leading-4 text-muted-foreground",
                state === "failed" && "text-destructive",
                ["needs_key", "input_required"].includes(state) && "text-warn",
                state === "running" && "text-primary"
              )}
            >
              <StateIcon state={state} />
              {STATES[state]}
            </span>
          )}
        </span>
      </a>
    </li>
  )
}
