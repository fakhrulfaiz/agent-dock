import { useEffect, useState, useSyncExternalStore } from "react"

import { AgentList } from "@/components/agent-list"
import { ChatView } from "@/components/chat-view"
import { GraphView } from "@/components/graph-view"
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
import type { Agent } from "@/lib/types"
import { useWatched } from "@/lib/watched"

const onHash = (change: () => void) => {
  addEventListener("hashchange", change)
  return () => removeEventListener("hashchange", change)
}
function openId() {
  const [, kind, id = ""] = location.hash.split("/")
  if (kind !== "a") return ""
  try {
    return decodeURIComponent(id)
  } catch {
    return id
  }
}

const narrow = matchMedia("(max-width: 860px)")
const onNarrow = (change: () => void) => {
  narrow.addEventListener("change", change)
  return () => narrow.removeEventListener("change", change)
}

export function App() {
  const { signedIn, loaded, agents, lost } = useWatched(dock)
  const wanted = useSyncExternalStore(onHash, openId)
  const small = useSyncExternalStore(onNarrow, () => narrow.matches)
  const agent = agents.find((a) => a.id === wanted) ?? agents[0]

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
  useEffect(() => {
    document.title = `${agent?.name ?? "Agents"} · Agent dock`
  }, [agent?.name])

  if (!signedIn) return <SignIn />
  const words = !loaded ? lost || "Loading…" : "No agents"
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
      {!agent ? (
        <p className="p-4 text-sm text-muted-foreground">{words}</p>
      ) : small ? (
        <Small agent={agent} />
      ) : (
        <div className="flex min-h-0 flex-1">
          <div className="w-56 shrink-0 border-r">
            <AgentList open={agent.id} />
          </div>
          <ResizablePanelGroup className="min-w-0 flex-1">
            <ResizablePanel defaultSize="62%" minSize="30%">
              <Main agent={agent} />
            </ResizablePanel>
            <ResizableHandle withHandle />
            <ResizablePanel defaultSize="38%" minSize="300px">
              <ChatView key={agent.id} agent={agent} />
            </ResizablePanel>
          </ResizablePanelGroup>
        </div>
      )}
    </div>
  )
}

/** One part at a time, for a small window. */
function Small({ agent }: { agent: Agent }) {
  const [part, setPart] = useState<"agents" | "main" | "chat">("chat")
  const parts = [
    ["agents", "Agents"],
    ["main", dock.kindOf(agent).picture ? "Graph" : "Work"],
    ["chat", "Chat"],
  ] as const
  return (
    <>
      <div
        className="min-h-0 flex-1"
        onClick={(e) => {
          const link = (e.target as Element).closest("nav a[href^='#']")
          if (link) setPart("chat")
        }}
      >
        {part === "agents" && <AgentList open={agent.id} />}
        {part === "main" && <Main agent={agent} />}
        {part === "chat" && <ChatView key={agent.id} agent={agent} />}
      </div>
      <div
        role="group"
        aria-label="Parts of the page"
        className="flex border-t p-1"
      >
        {parts.map(([name, label]) => (
          <Button
            key={name}
            variant={name === part ? "secondary" : "ghost"}
            className="flex-1"
            aria-pressed={name === part}
            onClick={() => setPart(name)}
          >
            {label}
          </Button>
        ))}
      </div>
    </>
  )
}

function Main({ agent }: { agent: Agent }) {
  useWatched(dock)
  const kind = dock.kindOf(agent)
  const look = dock.look(agent.id)
  const inside = look?.inside
  const missing = (inside?.env ?? []).filter((e) => !e.set).map((e) => e.name)
  const old = `/#/a/${encodeURIComponent(agent.id)}`
  return (
    <main className="flex h-full min-h-0 flex-col">
      <header className="flex h-11 shrink-0 items-center gap-3 border-b px-3">
        <h2 className="truncate text-sm font-semibold">{agent.name}</h2>
        <State state={dock.stateOf(agent)} />
        <span className="flex-1" />
        {["Code", "Runs", "Settings"].map((tab) => (
          <a
            key={tab}
            href={`${old}/${tab.toLowerCase()}`}
            className="text-xs text-muted-foreground hover:text-foreground"
          >
            {tab}
          </a>
        ))}
      </header>
      {inside && !inside.ok && (
        <p
          role="alert"
          className="border-b bg-destructive/10 px-3 py-1.5 text-sm text-destructive"
        >
          {inside.problem}{" "}
          {inside.where && (
            <a
              className="underline underline-offset-3"
              href={`${old}/code/${encodeURIComponent(`${inside.where.file}:${Math.round(inside.where.line)}`)}`}
            >
              {inside.where.file}:{Math.round(inside.where.line)}
            </a>
          )}
        </p>
      )}
      {[
        ...(missing.length ? [`Not set: ${missing.join(", ")}`] : []),
        ...(inside?.warnings ?? []),
      ].map((words) => (
        <p
          key={words}
          className="border-b bg-warn/10 px-3 py-1.5 text-sm text-warn"
        >
          {words}
        </p>
      ))}
      <div className="min-h-0 flex-1">
        {kind.picture ? (
          <GraphView agent={agent} />
        ) : (
          <WorkView agent={agent} />
        )}
      </div>
    </main>
  )
}
