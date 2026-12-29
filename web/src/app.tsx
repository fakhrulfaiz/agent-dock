import {
  AppWindowIcon,
  CodeXmlIcon,
  DatabaseIcon,
  FlaskConicalIcon,
  GitCommitVerticalIcon,
  HistoryIcon,
  ListChecksIcon,
  MessageSquareIcon,
  RefreshCwIcon,
  Settings2Icon,
  SparklesIcon,
  UploadIcon,
  WorkflowIcon,
} from "lucide-react"
import { useEffect, useRef, useState, useSyncExternalStore } from "react"
import { useDefaultLayout } from "react-resizable-panels"

import { AskPanel } from "@/components/ask-panel"
import { Activity } from "@/components/activity"
import { AgentTile } from "@/components/agent-tile"
import { AgentList } from "@/components/agent-list"
import { Glider } from "@/components/glider"
import { ChatView } from "@/components/chat-view"
import { Connect } from "@/components/connect"
import { CodeTab } from "@/components/code-tab"
import { GraphView } from "@/components/graph-view"
import { KeysPage } from "@/components/keys"
import { NewAgentForm } from "@/components/new-agent-form"
import { Publish } from "@/components/publish"
import { RunsTab } from "@/components/runs-tab"
import { DataTab } from "@/components/data-tab"
import { BigDownloads, SetUp } from "@/components/set-up"
import { SettingsTab } from "@/components/settings-tab"
import { AppTab, BringsApp } from "@/components/web-server"
import { SignIn } from "@/components/sign-in"
import { NotSignedIn } from "@/components/sign-in-button"
import { State } from "@/components/state"
import { Button } from "@/components/ui/button"
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from "@/components/ui/resizable"
import { TestsTab } from "@/components/tests-tab"
import { VersionsTab } from "@/components/versions-tab"
import { WorkView } from "@/components/work-view"
import { PanelEdge, usePanelWidth } from "@/components/panel-edge"
import { cancelTask, messageOf } from "@/lib/api"
import { dock, kept } from "@/lib/dock"
import { clock, STATES } from "@/lib/format"
import { go, linkTo, useRoute, type Tab } from "@/lib/route"
import type { Agent } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

const narrow = matchMedia("(max-width: 860px)")
const onNarrow = (change: () => void) => {
  narrow.addEventListener("change", change)
  return () => narrow.removeEventListener("change", change)
}

const panels = {
  getItem: kept.get,
  setItem: kept.set,
}

const TITLES = {
  new: "New agent",
  activity: "Activity",
  connect: "Connect other apps",
  keys: "Keys and accounts",
}

export function App() {
  const { signedIn, loaded, agents, lost, canEdit, updated } = useWatched(dock)
  const route = useRoute()
  const small = useSyncExternalStore(onNarrow, () => narrow.matches)
  const page =
    route.page === "activity" ||
    route.page === "connect" ||
    route.page === "keys" ||
    (route.page === "new" && canEdit)
      ? route.page
      : ""
  const gone =
    route.page === "a" && loaded && !agents.some((a) => a.id === route.id)
  const agent =
    page || gone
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
  const title = agent?.name ?? (page ? TITLES[page] : "Agents")
  useEffect(() => {
    document.title = `${title} - Agent dock`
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
  const inside = agent ? (
    <Main
      key={agent.id}
      agent={agent}
      tab={route.tab}
      rest={route.rest}
      small={small}
    />
  ) : page === "new" ? (
    <NewAgentForm />
  ) : page === "connect" ? (
    <Connect />
  ) : page === "keys" ? (
    <KeysPage />
  ) : page === "activity" ? (
    <Activity />
  ) : (
    <p className="p-4 text-sm text-muted-foreground">
      {gone && agents.length
        ? "This agent is not here."
        : loaded
          ? canEdit
            ? "No agents yet. Make one with New."
            : "No agents yet."
          : lost || "Loading…"}
    </p>
  )
  const main = <main className="h-full min-h-0">{inside}</main>
  return (
    <div className="flex h-svh flex-col">
      {agent && <Spoken key={agent.id} agent={agent} />}
      {lost && loaded && (
        <p
          role="alert"
          className="bg-bad-wash px-3 py-1.5 text-sm text-destructive"
        >
          {lost}
        </p>
      )}
      {updated && loaded && !lost && (
        <p role="status" className="bg-warn-wash px-3 py-1.5 text-sm text-warn">
          agent-dock was updated, but the old one still runs. Stop it, start it
          again, and then reload this page.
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

const PANEL = "overflow-hidden rounded-xl bg-card shadow-panel"

function Wide({ agent, list, main }: Parts) {
  const { chatOpen } = useWatched(dock)
  const asking = !!agent && dock.isAsking(agent) // in the place of the chat, which comes back after it
  const layout = useDefaultLayout({ id: "parts", storage: panels })
  const panel = usePanelWidth()
  const button = useRef<HTMLButtonElement>(null)
  return (
    <div className="flex min-h-0 flex-1 gap-2 p-2">
      <div
        style={{ "--panel": `${panel.width}px` } as React.CSSProperties}
        className="relative w-(--panel) shrink-0"
      >
        {list}
        <PanelEdge
          width={panel.width}
          onChange={panel.change}
          className="-right-2"
        />
      </div>
      {!agent || !(chatOpen || asking) ? (
        <div className={cn(PANEL, "relative min-w-0 flex-1")}>
          {main}
          {agent && (
            <Button
              ref={button}
              variant="outline"
              size="sm"
              className="absolute top-5 right-4 z-20"
              onClick={() => {
                dock.showChat(true)
                requestAnimationFrame(() =>
                  document.querySelector<HTMLElement>("#message")?.focus()
                )
              }}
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
          <ResizablePanel id="main" minSize="50%">
            <div className={cn(PANEL, "h-full")}>{main}</div>
          </ResizablePanel>
          <ResizableHandle
            withHandle
            aria-label="Width of the chat"
            title="Drag to make the chat wider"
            className="w-2 bg-transparent"
          />
          <ResizablePanel
            id="chat"
            defaultSize="400px"
            minSize="280px"
            maxSize="50%"
            groupResizeBehavior="preserve-pixel-size"
          >
            <div className={cn(PANEL, "h-full")}>
              {asking ? (
                <AskPanel key={agent.id} agent={agent} />
              ) : (
                <ChatView
                  key={agent.id}
                  agent={agent}
                  onHide={() => {
                    dock.showChat(false)
                    requestAnimationFrame(() => button.current?.focus())
                  }}
                />
              )}
            </div>
          </ResizablePanel>
        </ResizablePanelGroup>
      )}
    </div>
  )
}

/** Says to a screen reader what a person sees happen in the open agent. */
function Spoken({ agent }: { agent: Agent }) {
  const { last } = useWatched(dock.chat(agent.id))
  const failed = last?.steps.filter((s) => s.state === "failed") ?? []
  return (
    <p role="status" className="sr-only">
      {last &&
        [
          `${agent.name}: ${STATES[last.state]}`,
          ...failed.map((s) => `${s.name} failed`),
        ].join(". ")}
    </p>
  )
}

/** One part at a time, for a small window. */
function Small({ agent, list, main }: Parts) {
  const [part, setPart] = useState<"agents" | "main" | "chat">("main")
  const shown = part === "chat" && !agent ? "main" : part
  const parts = [
    ["agents", "Agents"],
    ["main", agent ? "Agent" : "Page"],
    ["chat", "Chat"],
  ] as const
  return (
    <>
      <div
        className="min-h-0 flex-1 bg-card"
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
        "from-below border-b px-4 py-2 text-sm wrap-anywhere",
        props.bad ? "bg-bad-wash text-destructive" : "bg-warn-wash text-warn"
      )}
    >
      {props.children}
    </p>
  )
}

/** A question in another conversation: until somebody answers, this one may have to wait. */
function Elsewhere({ agent }: { agent: Agent }) {
  const chat = useWatched(dock.chat(agent.id))
  const [problem, setProblem] = useState("")
  const open = dock.questions.find(
    (q) => q.agent === agent.id && q.context !== chat.context
  )
  if (!open) return null
  const held = chat.busy || chat.loading
  return (
    <div className="from-below flex flex-wrap items-center gap-2 border-b bg-warn-wash px-4 py-2 text-sm">
      <span role="status" className="min-w-0 flex-1 text-warn">
        {agent.name} waits for an answer in another conversation: “
        {open.message}”{problem && `. ${problem}`}
      </span>
      <Button
        size="sm"
        disabled={held}
        title={held ? "Stop the message in this chat first" : undefined}
        onClick={() => dock.resume(agent.id, open.context)}
      >
        Open it
      </Button>
      <Button
        variant="outline"
        size="sm"
        onClick={async () => {
          try {
            await cancelTask(agent.id, open.task)
          } catch (error) {
            setProblem(messageOf(error))
          }
          await dock.refresh()
        }}
      >
        Stop it
      </Button>
    </div>
  )
}

/** The chosen tab, when there are more than fit. */
const inView = (shown: HTMLElement | null) =>
  shown?.scrollIntoView({ block: "nearest", inline: "nearest" })

function Main(props: {
  agent: Agent
  tab: string
  rest: string
  small: boolean
}) {
  useWatched(dock)
  const { agent, rest } = props
  const { id } = agent
  const isNew = agent.state === "new"
  // Agents without a picture have their work in its place.
  type Part = [Tab, string, typeof WorkflowIcon]
  const first: Part = dock.hasPicture(agent)
    ? ["graph", "Graph", WorkflowIcon]
    : ["work", "Work", ListChecksIcon]
  const tabs: Part[] = [
    first,
    ["code", "Code", CodeXmlIcon],
    ...(agent.app === "pages"
      ? ([["app", "App", AppWindowIcon]] as Part[])
      : []),
    ...(dock.look(id)?.inside?.data
      ? ([["data", "Data", DatabaseIcon]] as Part[])
      : []),
    ["runs", "Runs", HistoryIcon],
    ...(dock.kindOf(agent).code === false
      ? []
      : ([
          ["tests", "Tests", FlaskConicalIcon],
          ["versions", "Versions", GitCommitVerticalIcon],
        ] as Part[])),
    ["settings", "Settings", Settings2Icon],
  ]
  const publishing = props.tab === "publish" && dock.canEdit
  const tab: Tab = publishing
    ? "publish"
    : (tabs.find(([name]) => name === props.tab)?.[0] ?? first[0])
  const look = dock.look(id)
  const inside = look?.inside
  // Those for which it could not load, or else those it needs for a message.
  const missing = (!look?.busy && (inside?.needs ?? inside?.missing)) || []
  const asks = dock.canEdit && dock.kindOf(agent).code !== false
  const asking = dock.isAsking(agent)
  // Then nothing else can be wrong with it yet: the account is named in agent.yaml, and is not there.
  const signsIn =
    dock.canEdit && !!agent.account?.account && !agent.account.signed_in
  const signedOut = !!agent.account && !agent.account.signed_in
  // There is a sign-in, but the program no longer accepts it. The words are those of the adapter (_dock_acp.py).
  const { last } = useWatched(dock.chat(id))
  const refused = [inside?.problem, last?.problem].some((words) =>
    words?.startsWith("Sign in to ")
  )
  const before = useRef(signedOut)
  useEffect(() => {
    if (before.current && !signedOut) void dock.open(id, true)
    before.current = signedOut
  }, [id, signedOut])
  // Its graph shows before its big downloads are there. A repair has the whole place.
  const job = dock.setUpOf(id)
  const seen =
    isNew &&
    !!inside?.ok &&
    !!inside.waits &&
    job?.doing !== "repairing" &&
    job?.end !== "repaired"
  const place =
    inside?.where && `${inside.where.file}:${Math.round(inside.where.line)}`
  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="shrink-0 border-b px-4 pt-3">
        <div
          className={cn(
            "flex items-center gap-3",
            !dock.chatOpen && !asking && "min-[861px]:pr-20"
          )}
        >
          <AgentTile
            icon={agent.icon}
            live={dock.stateOf(agent) === "running"}
            className="size-10 rounded-xl [&>svg]:size-6"
          />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2.5">
              <h2 className="truncate text-lg leading-6 font-semibold tracking-tight">
                {agent.name}
              </h2>
              <State state={dock.stateOf(agent)} pill />
            </div>
            <p
              className="flex min-w-0 gap-2 text-xs leading-5 text-muted-foreground"
              title={agent.description}
            >
              <span className="shrink-0 font-medium text-foreground">
                {dock.kindOf(agent).name}
              </span>
              {agent.model && (
                <span className="shrink-0 truncate">{agent.model}</span>
              )}
              <span className="truncate">{agent.description}</span>
            </p>
          </div>
          <span
            role="status"
            className="hidden shrink-0 text-xs text-muted-foreground min-[1500px]:block"
          >
            {look?.checked &&
              !look.busy &&
              inside &&
              `${inside.ok ? "Loaded" : "Does not load"} ${clock(look.checked)}`}
          </span>
          {asks && (
            <Button
              variant={asking ? "secondary" : "outline"}
              size="sm"
              title="A coding agent changes a copy of this agent"
              aria-expanded={asking}
              onClick={() => (asking ? dock.stopAsking(id) : dock.ask(id))}
            >
              <SparklesIcon />
              <span className="max-[560px]:sr-only">Ask</span>
            </Button>
          )}
          {dock.canEdit && (
            <Button
              variant={publishing ? "secondary" : "outline"}
              size="sm"
              title="Take this agent to a server"
              aria-expanded={publishing}
              onClick={() => go(linkTo(id, publishing ? undefined : "publish"))}
            >
              <UploadIcon />
              <span className="max-[560px]:sr-only">Publish</span>
            </Button>
          )}
          {!isNew && (
            <Button
              variant="outline"
              size="sm"
              title="Reads its files again and tries to load it"
              onClick={() => void dock.open(id, true)}
            >
              <RefreshCwIcon
                className={cn(
                  look?.busy && "animate-spin motion-reduce:animate-none"
                )}
              />
              <span className="max-[560px]:sr-only">
                {look?.busy ? "Loading…" : "Load again"}
              </span>
            </Button>
          )}
        </div>
        <div className="@container">
          <nav
            aria-label="Agent"
            className="relative mt-2 -mb-px flex gap-1 overflow-x-auto max-[560px]:gap-0"
          >
            <Glider to={tab} className="border-b-2 border-primary" />
            {tabs.map(([name, label, Icon]) => (
              <a
                key={name}
                ref={name === tab ? inView : undefined}
                href={linkTo(id, name)}
                aria-current={name === tab ? "page" : undefined}
                className={cn(
                  "flex h-9 items-center gap-1.5 rounded-md px-2.5 text-sm text-muted-foreground transition-colors outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring @max-2xl:px-1.5",
                  name === tab && "font-medium text-primary hover:text-primary"
                )}
              >
                <Icon aria-hidden className="size-4 @max-2xl:hidden" />
                {label}
                {(name === "code"
                  ? dock.unsaved(id)
                  : name === "settings" && dock.forms.has(id)) && (
                  <span className="text-xs text-warn">unsaved</span>
                )}
              </a>
            ))}
          </nav>
        </div>
      </header>
      {agent.account && dock.canEdit && (signedOut || refused) && (
        <NotSignedIn
          key={agent.account.program + agent.account.account}
          uses={agent.account}
          onAgain={() => void dock.open(id, true)}
        />
      )}
      {look?.problem && <Strip bad>{look.problem}</Strip>}
      {agent.warning && <Strip>{agent.warning}</Strip>}
      {inside && !inside.ok && !isNew && !inside.needs && !signsIn && (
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
          {asks && !asking && (
            <>
              {" "}
              <button
                type="button"
                className="font-medium underline underline-offset-3"
                onClick={() =>
                  dock.ask(
                    id,
                    `This agent does not load: ${inside.problem}${place ? ` (${place})` : ""}. Repair it, or write a small file that wraps the code.`
                  )
                }
              >
                Ask a coding agent to repair it
              </button>
            </>
          )}
        </Strip>
      )}
      {missing.length > 0 && (
        <Strip>
          Needs values: {missing.join(", ")}.{" "}
          {dock.canEdit ? (
            <a
              className="font-medium underline underline-offset-3"
              href={linkTo(id, "settings", "variables")}
            >
              Fill in
            </a>
          ) : (
            "Set them where you start Agent dock, then start it again."
          )}
          {!look?.busy && inside?.detail && (
            <details className="mt-1">
              <summary className="cursor-pointer">What happened</summary>
              {inside.detail}
              {asks && !asking && (
                <>
                  {" "}
                  <button
                    type="button"
                    className="font-medium underline underline-offset-3"
                    onClick={() =>
                      dock.ask(
                        id,
                        `This agent does not load: ${inside.detail}. Repair it, so that it loads without real values.`
                      )
                    }
                  >
                    Ask a coding agent to repair it
                  </button>
                </>
              )}
            </details>
          )}
        </Strip>
      )}
      {(tab === first[0] || tab === "code" || tab === "settings") &&
        inside?.warnings?.map((words) => <Strip key={words}>{words}</Strip>)}
      {dock.justSetUp.has(id) && !isNew && !agent.app && tab === first[0] && (
        <BringsApp key={id} id={id} />
      )}
      {seen && tab === first[0] && (
        <BigDownloads key={id} id={id} waits={inside.waits!} />
      )}
      <Elsewhere agent={agent} />
      <div className="relative flex min-h-0 flex-1">
        <div className="min-w-0 flex-1">
          {isNew &&
          !(seen && tab !== "app") &&
          ["graph", "work", "app"].includes(tab) ? (
            <SetUp agent={agent} />
          ) : (
            <>
              {tab === "graph" && <GraphView agent={agent} />}
              {tab === "work" && <WorkView agent={agent} />}
            </>
          )}
          {tab === "code" && <CodeTab agent={agent} rest={rest} />}
          {tab === "app" && <AppTab key={id} id={id} name={agent.name} />}
          {tab === "data" && <DataTab key={id} agent={agent} />}
          {tab === "runs" && <RunsTab key={id} agent={agent} chosen={rest} />}
          {tab === "tests" && <TestsTab agent={agent} chosen={rest} />}
          {tab === "versions" && <VersionsTab agent={agent} chosen={rest} />}
          {tab === "settings" && <SettingsTab agent={agent} part={rest} />}
          {tab === "publish" && <Publish agent={agent} />}
        </div>
        {asking && props.small && (
          <div className="absolute inset-0 z-10">
            <AskPanel agent={agent} />
          </div>
        )}
      </div>
    </div>
  )
}
