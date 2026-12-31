import {
  EllipsisIcon,
  LoaderCircleIcon,
  MessageSquareIcon,
  RefreshCwIcon,
  Share2Icon,
  SparklesIcon,
  UploadIcon,
} from "lucide-react"
import { useEffect, useRef, useState, useSyncExternalStore } from "react"
import { useDefaultLayout } from "react-resizable-panels"

import { AskPanel } from "@/components/ask-panel"
import { Activity } from "@/components/activity"
import { BrandIcon } from "@/components/brand-icon"
import { Menu } from "@/components/menu"
import { AgentList } from "@/components/agent-list"
import { Glider } from "@/components/glider"
import { ChatView } from "@/components/chat-view"
import { Connect } from "@/components/connect"
import { CodeTab } from "@/components/code-tab"
import { GraphView } from "@/components/graph-view"
import { KeysPage } from "@/components/keys"
import { FirstStart } from "@/components/first-start"
import { NewAgentForm } from "@/components/new-agent-form"
import { OtherParts } from "@/components/parts"
import { Publish } from "@/components/publish"
import { Share } from "@/components/share"
import { HarnessTab } from "@/components/harness-tab"
import { RunsTab } from "@/components/runs-tab"
import { DataTab } from "@/components/data-tab"
import { BigDownloads, MissingValues, SetUp } from "@/components/set-up"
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
  keys: "Keys & models",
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
  ) : loaded && !gone && !agents.length && canEdit ? (
    <FirstStart />
  ) : (
    <p className="p-4 text-sm text-muted-foreground">
      {gone && agents.length
        ? "This agent is not here."
        : loaded
          ? "No agents yet."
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
        <Small key="small" agent={agent} list={list} main={main} />
      ) : (
        <Wide key="wide" agent={agent} list={list} main={main} />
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
        <div className={cn(PANEL, "relative min-w-0 flex-1")}>{main}</div>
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
                    requestAnimationFrame(() =>
                      document
                        .querySelector<HTMLElement>("[data-open-chat]")
                        ?.focus()
                    )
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
  const { chatAsked } = useWatched(dock)
  const [seen, setSeen] = useState(chatAsked)
  if (chatAsked !== seen) {
    setSeen(chatAsked)
    setPart("chat")
  }
  const shown = part === "chat" && !agent ? "main" : part
  const parts = [
    ["agents", "Agents"],
    ["main", agent ? "Agent" : "Page"],
    ["chat", "Chat"],
  ] as const
  return (
    <>
      <div
        className="min-h-0 flex-1 overflow-hidden bg-card"
        onClick={(e) => {
          if (shown === "agents" && (e.target as Element).closest("a"))
            setPart("main")
        }}
      >
        {shown === "agents" && list}
        <div
          className={cn("h-full min-h-0", shown !== "main" && "hidden")}
          inert={shown !== "main"}
        >
          {main}
        </div>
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
      role={props.bad ? "alert" : "status"}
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
  type Part = [Tab, string]
  const first: Part = dock.kindOf(agent).harness
    ? ["harness", "Harness"]
    : dock.hasPicture(agent)
      ? ["graph", "Graph"]
      : ["work", "Work"]
  const tabs: Part[] = [
    first,
    ["code", "Code"],
    ...(agent.app === "pages" ? ([["app", "App"]] as Part[]) : []),
    ...(dock.look(id)?.inside?.data ? ([["data", "Data"]] as Part[]) : []),
    ["runs", "Runs"],
    ...(dock.kindOf(agent).code === false
      ? []
      : ([
          ["tests", "Tests"],
          ["versions", "Versions"],
        ] as Part[])),
    ["settings", "Settings"],
  ]
  // These two are in the header, not among the tabs.
  const aside =
    dock.canEdit && (["publish", "share"] as const).find((t) => t === props.tab)
  const tab: Tab = aside
    ? aside
    : (tabs.find(([name]) => name === props.tab)?.[0] ?? first[0])
  const state = dock.stateOf(agent)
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
      <header className="@container shrink-0 border-b px-4">
        <div className="flex flex-wrap items-center gap-x-4">
          <div className="flex h-11 min-w-0 flex-1 items-center gap-2.5 @2xl:h-12 @2xl:max-w-44 @2xl:flex-none @4xl:max-w-xs">
            <BrandIcon name={agent.icon} className="size-5" />
            <h1
              className="truncate text-lg font-semibold tracking-tight"
              title={[agent.name, agent.description].filter(Boolean).join(": ")}
            >
              {agent.name}
            </h1>
            {state !== "ready" && (
              <span title={STATES[state]} className="shrink-0">
                <State state={state} />
              </span>
            )}
          </div>
          <nav
            aria-label="Agent"
            className="relative order-last -mb-px flex basis-full gap-1 overflow-x-auto @2xl:order-none @2xl:min-w-0 @2xl:flex-1 @2xl:basis-0"
          >
            <Glider to={tab} className="border-b-2 border-primary" />
            {tabs.map(([name, label]) => (
              <a
                key={name}
                ref={name === tab ? inView : undefined}
                href={linkTo(id, name)}
                aria-current={name === tab ? "page" : undefined}
                className={cn(
                  "flex h-9 shrink-0 items-center gap-1.5 rounded-md px-2 text-sm text-muted-foreground transition-colors outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset @2xl:h-12",
                  name === tab && "font-medium text-foreground"
                )}
              >
                {label}
                {(name === "code"
                  ? dock.unsaved(id)
                  : name === "harness"
                    ? [...dock.typing.keys()].some((k) =>
                        k.startsWith(`${id} harness`)
                      )
                    : name === "data"
                      ? dock.typing.has(`${id} memory`)
                      : name === "tests"
                        ? dock.typing.has(`${id} tests`)
                        : name === "settings" &&
                          (dock.forms.has(id) ||
                            dock.typing.has(`${id} mcp`))) && (
                  <span
                    role="img"
                    aria-label="Unsaved"
                    title="Unsaved"
                    className="size-1.5 rounded-full bg-warn"
                  />
                )}
              </a>
            ))}
          </nav>
          <div className="flex shrink-0 items-center gap-1">
            {asks && (
              <Button
                variant={asking ? "secondary" : "ghost"}
                size="sm"
                title="A coding agent changes a copy of this agent"
                aria-expanded={asking}
                onClick={() => (asking ? dock.stopAsking(id) : dock.ask(id))}
              >
                <SparklesIcon /> Ask
              </Button>
            )}
            {dock.canEdit && !isNew && (
              <Button
                variant={tab === "share" ? "secondary" : "ghost"}
                size="icon-sm"
                aria-label="Share"
                title="Share"
                render={<a href={linkTo(id, "share")} />}
                nativeButton={false}
              >
                <Share2Icon />
              </Button>
            )}
            <Menu
              button={
                <Button
                  variant={tab === "publish" ? "secondary" : "ghost"}
                  size="icon-sm"
                  aria-label={look?.busy ? "Loading, more" : "More"}
                  title={look?.busy ? "Loading…" : "More"}
                />
              }
              about={
                <>
                  <span className="text-foreground">
                    {[dock.kindOf(agent).name, agent.model]
                      .filter(Boolean)
                      .join(", ")}
                  </span>
                  {agent.description && <span>{agent.description}</span>}
                  {look?.checked && !look.busy && inside && (
                    <span>
                      {inside.ok ? "Loaded" : "Does not load"}{" "}
                      {clock(look.checked)}
                    </span>
                  )}
                </>
              }
              items={[
                ...(dock.canEdit
                  ? [
                      {
                        id: "publish",
                        label: "Publish",
                        icon: UploadIcon,
                        isOn: tab === "publish",
                        onPick: () => go(linkTo(id, "publish")),
                      },
                    ]
                  : []),
                ...(isNew
                  ? []
                  : [
                      {
                        id: "load",
                        label: "Load again",
                        icon: RefreshCwIcon,
                        onPick: () => void dock.open(id, true),
                      },
                    ]),
              ]}
            >
              {look?.busy ? (
                <LoaderCircleIcon className="animate-spin motion-reduce:animate-none" />
              ) : (
                <EllipsisIcon />
              )}
            </Menu>
            {!props.small && !dock.chatOpen && !asking && (
              <Button
                data-open-chat=""
                variant="outline"
                size="sm"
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
      {missing.length > 0 && !dock.canEdit && (
        <Strip>
          Needs values: {missing.join(", ")}. Set them where you start Agent
          dock, then start it again.
        </Strip>
      )}
      {!isNew &&
        dock.canEdit &&
        (missing.length > 0 ||
          job?.doing === "repairing" ||
          job?.end === "repaired") && (
          <MissingValues
            key={`values ${id}`}
            agent={agent}
            names={missing}
            detail={look?.busy ? undefined : inside?.detail}
          />
        )}
      {(tab === first[0] || tab === "code" || tab === "settings") &&
        inside?.warnings &&
        inside.warnings.length > 0 &&
        (inside.warnings.length <= 2 ? (
          inside.warnings.map((words) => <Strip key={words}>{words}</Strip>)
        ) : (
          <>
            <Strip>{inside.warnings[0]}</Strip>
            <details className="border-b bg-warn-wash px-4 py-1.5 text-sm text-warn">
              <summary className="cursor-pointer font-medium">
                {inside.warnings.length - 1} more notices
              </summary>
              <ul className="mt-1.5 grid gap-1 text-xs">
                {inside.warnings.slice(1).map((words) => (
                  <li key={words} className="wrap-anywhere">
                    {words}
                  </li>
                ))}
              </ul>
            </details>
          </>
        ))}
      {dock.justSetUp.has(id) && !isNew && !agent.app && tab === first[0] && (
        <BringsApp key={`app ${id}`} id={id} />
      )}
      {!isNew && dock.canEdit && tab === first[0] && (
        <OtherParts key={`parts ${id}`} agent={agent} />
      )}
      {seen && tab === first[0] && (
        <BigDownloads key={`big ${id}`} id={id} waits={inside.waits!} />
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
          {tab === "harness" && <HarnessTab key={id} agent={agent} />}
          {tab === "code" && <CodeTab agent={agent} rest={rest} />}
          {tab === "app" && <AppTab key={id} id={id} name={agent.name} />}
          {tab === "data" && <DataTab key={id} agent={agent} />}
          {tab === "runs" && <RunsTab key={id} agent={agent} chosen={rest} />}
          {tab === "tests" && <TestsTab agent={agent} chosen={rest} />}
          {tab === "versions" && <VersionsTab agent={agent} chosen={rest} />}
          {tab === "settings" && <SettingsTab agent={agent} part={rest} />}
          {tab === "publish" && <Publish agent={agent} />}
          {tab === "share" && <Share key={id} agent={agent} />}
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
