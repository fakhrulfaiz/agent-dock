import { MessageSquareIcon } from "lucide-react"
import { useEffect, useState, useSyncExternalStore } from "react"
import { useDefaultLayout } from "react-resizable-panels"

import { Activity } from "@/components/activity"
import { AgentList } from "@/components/agent-list"
import { ChatView } from "@/components/chat-view"
import { CodeTab } from "@/components/code-tab"
import { GraphView } from "@/components/graph-view"
import { NewAgentForm } from "@/components/new-agent-form"
import { RunsTab } from "@/components/runs-tab"
import { SettingsTab } from "@/components/settings-tab"
import { SignIn } from "@/components/sign-in"
import { State } from "@/components/state"
import { Button } from "@/components/ui/button"
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from "@/components/ui/resizable"
import { WorkView } from "@/components/work-view"
import { dock } from "@/lib/dock"
import { linkTo, useRoute, type Tab } from "@/lib/route"
import type { Agent } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

const narrow = matchMedia("(max-width: 860px)")
const onNarrow = (change: () => void) => {
  narrow.addEventListener("change", change)
  return () => narrow.removeEventListener("change", change)
}

/** Small preferences of this browser. */
const kept = {
  getItem(name: string) {
    try {
      return localStorage.getItem(`agent-dock-${name}`)
    } catch {
      return null
    }
  },
  setItem(name: string, value: string) {
    try {
      localStorage.setItem(`agent-dock-${name}`, value)
    } catch {
      // Then it is only for this visit.
    }
  },
}

export function App() {
  const { signedIn, loaded, agents, lost, canEdit } = useWatched(dock)
  const route = useRoute()
  const small = useSyncExternalStore(onNarrow, () => narrow.matches)
  const page =
    route.page === "activity" || (route.page === "new" && canEdit)
      ? route.page
      : ""
  const agent = page
    ? undefined
    : (agents.find((a) => a.id === route.id) ?? agents[0])

  useEffect(() => {
    if (!signedIn) return
    void dock.refresh()
    const timer = setInterval(() => {
      if (!document.hidden) void dock.refresh()
    }, 2000)
    return () => clearInterval(timer)
  }, [signedIn])

  const { id, version } = agent ?? {}
  useEffect(() => {
    if (id && version) void dock.open(id)
  }, [id, version])
  const title =
    agent?.name ?? (page === "new" ? "New agent" : page ? "Activity" : "Agents")
  useEffect(() => {
    document.title = `${title} · Agent dock`
  }, [title])
  useEffect(() => {
    const ask = (event: BeforeUnloadEvent) => {
      if (dock.anyUnsaved) event.preventDefault()
    }
    addEventListener("beforeunload", ask)
    return () => removeEventListener("beforeunload", ask)
  }, [])

  if (!signedIn) return <SignIn />
  const list = <AgentList open={agent?.id} page={page} />
  const main = agent ? (
    <Main key={agent.id} agent={agent} tab={route.tab} rest={route.rest} />
  ) : page === "new" ? (
    <NewAgentForm />
  ) : page === "activity" ? (
    <Activity />
  ) : (
    <p className="p-4 text-sm text-muted-foreground">
      {loaded ? "No agents" : lost || "Loading…"}
    </p>
  )
  return (
    <div className="flex h-svh flex-col">
      {lost && loaded && (
        <p
          role="alert"
          className="bg-destructive/10 px-3 py-1.5 text-sm text-destructive"
        >
          {lost}
        </p>
      )}
      {small ? (
        <Small agent={agent} list={list} main={main} />
      ) : (
        <Wide agent={agent} list={list} main={main} />
      )}
    </div>
  )
}

type Parts = {
  agent?: Agent
  list: React.ReactNode
  main: React.ReactNode
}

function Wide({ agent, list, main }: Parts) {
  const [shut, setShut] = useState(() => kept.getItem("chat") === "shut")
  const layout = useDefaultLayout({ id: "layout", storage: kept })
  const hide = (on: boolean) => {
    setShut(on)
    kept.setItem("chat", on ? "shut" : "open")
  }
  return (
    <div className="flex min-h-0 flex-1">
      <div className="w-56 shrink-0 border-r">{list}</div>
      {!agent || shut ? (
        <div className="relative min-w-0 flex-1">
          {main}
          {agent && (
            <Button
              variant="outline"
              size="sm"
              className="absolute top-2 right-3 z-20"
              onClick={() => hide(false)}
            >
              <MessageSquareIcon /> Chat
            </Button>
          )}
        </div>
      ) : (
        <ResizablePanelGroup
          className="min-w-0 flex-1"
          defaultLayout={layout.defaultLayout}
          onLayoutChanged={layout.onLayoutChanged}
        >
          <ResizablePanel id="main" defaultSize="62%" minSize="30%">
            {main}
          </ResizablePanel>
          <ResizableHandle withHandle aria-label="Chat width" />
          <ResizablePanel id="chat" defaultSize="38%" minSize="300px">
            <ChatView key={agent.id} agent={agent} onHide={() => hide(true)} />
          </ResizablePanel>
        </ResizablePanelGroup>
      )}
    </div>
  )
}

/** One part at a time, for a small window. */
function Small({ agent, list, main }: Parts) {
  const [part, setPart] = useState<"agents" | "main" | "chat">(
    agent ? "chat" : "main"
  )
  const shown = part === "chat" && !agent ? "main" : part
  const parts = [
    ["agents", "Agents"],
    ["main", agent ? "Agent" : "Page"],
    ["chat", "Chat"],
  ] as const
  return (
    <>
      <div
        className="min-h-0 flex-1"
        onClick={(e) => {
          if (shown === "agents" && (e.target as Element).closest("a"))
            setPart("main")
        }}
      >
        {shown === "agents" && list}
        {shown === "main" && main}
        {shown === "chat" && agent && <ChatView key={agent.id} agent={agent} />}
      </div>
      <div
        role="group"
        aria-label="Parts of the page"
        className="flex gap-1 border-t p-1"
      >
        {parts.map(([name, label]) => (
          <Button
            key={name}
            variant={name === shown ? "secondary" : "ghost"}
            className="flex-1"
            aria-pressed={name === shown}
            disabled={name === "chat" && !agent}
            onClick={() => setPart(name)}
          >
            {label}
          </Button>
        ))}
      </div>
    </>
  )
}

function Strip(props: { bad?: boolean; children: React.ReactNode }) {
  return (
    <p
      role={props.bad ? "alert" : undefined}
      className={cn(
        "border-b px-3 py-1.5 text-sm",
        props.bad
          ? "bg-destructive/10 text-destructive"
          : "bg-warn/10 text-warn"
      )}
    >
      {props.children}
    </p>
  )
}

function Main(props: { agent: Agent; tab: string; rest: string }) {
  useWatched(dock)
  const { agent, rest } = props
  const { id } = agent
  // Agents without a picture have their work in its place.
  const first: [Tab, string] = dock.kindOf(agent).picture
    ? ["graph", "Graph"]
    : ["work", "Work"]
  const tabs: [Tab, string][] = [
    first,
    ["code", "Code"],
    ["runs", "Runs"],
    ["settings", "Settings"],
  ]
  const tab = tabs.find(([name]) => name === props.tab)?.[0] ?? first[0]
  const look = dock.look(id)
  const inside = look?.inside
  const missing = (inside?.env ?? []).filter((e) => !e.set).map((e) => e.name)
  const place =
    inside?.where && `${inside.where.file}:${Math.round(inside.where.line)}`
  return (
    <main className="flex h-full min-h-0 flex-col">
      <header className="shrink-0 border-b px-3">
        <div className="flex h-11 items-center gap-3 pr-20">
          <h2 className="truncate text-sm font-semibold">{agent.name}</h2>
          <State state={dock.stateOf(agent)} />
          <span className="truncate text-xs text-muted-foreground">
            {dock.kindOf(agent).name}
            {agent.model && ` · ${agent.model}`}
          </span>
        </div>
        <nav aria-label="Agent" className="-mb-px flex items-center gap-4">
          {tabs.map(([name, label]) => (
            <a
              key={name}
              href={linkTo(id, name)}
              aria-current={name === tab ? "page" : undefined}
              className={cn(
                "border-b-2 border-transparent pb-2 text-sm text-muted-foreground hover:text-foreground",
                name === tab && "border-primary font-medium text-foreground"
              )}
            >
              {label}
              {name === "code" && dock.unsaved(id) && (
                <span className="text-warn"> · unsaved</span>
              )}
            </a>
          ))}
          <span className="flex-1" />
          <Button
            variant="ghost"
            size="xs"
            className="mb-1.5"
            title="Loads the agent again"
            disabled={look?.busy}
            onClick={() => void dock.open(id, true)}
          >
            {look?.busy ? "Checking…" : "Check"}
          </Button>
        </nav>
      </header>
      {look?.problem && <Strip bad>{look.problem}</Strip>}
      {inside && !inside.ok && (
        <Strip bad>
          {inside.problem}{" "}
          {place && (
            <a
              className="underline underline-offset-3"
              href={linkTo(id, "code", place)}
            >
              {place}
            </a>
          )}
        </Strip>
      )}
      {missing.length > 0 && <Strip>Not set: {missing.join(", ")}</Strip>}
      {inside?.warnings?.map((words) => (
        <Strip key={words}>{words}</Strip>
      ))}
      <div className="min-h-0 flex-1">
        {tab === "graph" && <GraphView agent={agent} />}
        {tab === "work" && <WorkView agent={agent} />}
        {tab === "code" && <CodeTab agent={agent} rest={rest} />}
        {tab === "runs" && <RunsTab agent={agent} chosen={rest} />}
        {tab === "settings" && <SettingsTab agent={agent} />}
      </div>
    </main>
  )
}
