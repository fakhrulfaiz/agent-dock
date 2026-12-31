// The graph or the crew of an agent. It can be moved and zoomed, and its nodes light up during a run.
import {
  Background,
  BackgroundVariant,
  BaseEdge,
  Controls,
  EdgeLabelRenderer,
  Handle,
  MiniMap,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from "@xyflow/react"
import {
  BotIcon,
  BoxIcon,
  BracesIcon,
  CircleHelpIcon,
  FunctionSquareIcon,
  LinkIcon,
  ListChecksIcon,
  PauseIcon,
  PlusIcon,
  SplitIcon,
  Undo2Icon,
  UserIcon,
  WorkflowIcon,
  WrenchIcon,
  XIcon,
} from "lucide-react"
import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react"

import { EditPanel } from "@/components/edit-panel"
import { Problem } from "@/components/form"
import { Menu } from "@/components/menu"
import { NodeDetails } from "@/components/node-details"
import { State, StateIcon } from "@/components/state"
import { StatePanel } from "@/components/state-panel"
import { Button } from "@/components/ui/button"
import { messageOf } from "@/lib/api"
import { dock } from "@/lib/dock"
import { takeBack, type Editing, type Offers } from "@/lib/edits"
import { clock, duration, STATES, useNow } from "@/lib/format"
import {
  about,
  crewPicture,
  graphPicture,
  isEnd,
  isRouter,
  type Line,
  type Picture,
  type Placed,
} from "@/lib/layout"
import { inPicture, progressOf, type Progress } from "@/lib/progress"
import { pauses } from "@/lib/pauses"
import { linkTo } from "@/lib/route"
import type { Agent, GraphNode, Inside } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

const Lights = createContext<
  Progress & { used: boolean; now: number; inside?: Inside }
>({
  nodes: new Map(),
  lines: new Set(),
  used: false,
  now: 0,
})

function answeringModelFor(node: GraphNode, inside?: Inside): string | null {
  if (!inside?.swap) return null
  const isModelNode =
    node.kind === "agent" ||
    node.kind === "person" ||
    Boolean(node.model) ||
    (node.kind === "step" && (node.id === "model" || node.id === "agent"))
  if (!isModelNode) return null
  if (typeof inside.swap.to === "string") {
    return inside.answering_model ?? inside.swap.to
  }
  const raw = node.model ?? (node.kind === "agent" ? node.sub : undefined)
  const name = raw?.replace(/^models\//, "")
  return (name ? inside.swap.to[name] : undefined) ?? inside.swap.to["*"] ?? null
}

/** What can be changed here, and what is new since the picture was drawn before. */
const Tools = createContext<{
  offers: Offers | null
  start: (at: string, action: string) => void
  fresh: Set<string>
  waits: { before: string[]; after: string[] } // where runs wait
}>({
  offers: null,
  start: () => {},
  fresh: new Set(),
  waits: { before: [], after: [] },
})

const ICONS: Record<string, typeof BoxIcon> = {
  function: FunctionSquareIcon,
  tools: WrenchIcon,
  graph: WorkflowIcon,
  chain: LinkIcon,
  person: UserIcon,
  agent: BotIcon,
  task: ListChecksIcon,
  router: SplitIcon,
}

const HUE: Record<string, string> = {
  function: "text-muted-foreground",
  tools: "hue-3",
  graph: "hue-1",
  chain: "hue-2",
  person: "hue-1",
  agent: "hue-0",
  task: "hue-2",
  router: "hue-5",
}

const RING: Record<string, string> = {
  running: "border-primary ring-3 ring-primary/25",
  waiting: "border-warn ring-3 ring-warn/25",
  done: "border-ok/60",
  failed: "border-destructive ring-3 ring-destructive/20",
}

// React Flow draws a line only between nodes that have these; the lines know their own places.
const Ends = ({ path }: { path: string }) => {
  const { offers } = useContext(Tools)
  return (
    <>
      <Handle
        type="target"
        position={Position.Top}
        isConnectableStart={false}
        isConnectable={offers !== null && offers.joins.length > 0}
      />
      <Handle
        type="source"
        position={Position.Bottom}
        isConnectable={offers?.joins.includes(path) ?? false}
      />
    </>
  )
}

type BoxNode = Node<{ placed: Placed }, "box">
function Box({ data, selected }: NodeProps<BoxNode>) {
  const { node, group, path } = data.placed
  const lights = useContext(Lights)
  const { fresh, waits } = useContext(Tools)
  if (isEnd(node))
    return (
      <div className="grid size-full place-items-center rounded-full border border-edge/50 bg-muted text-xs font-medium text-muted-foreground">
        <Ends path={path} />
        {node.kind === "start" ? "Start" : "End"}
      </div>
    )
  const lit = lights.nodes.get(path)
  const Icon = node.asks
    ? CircleHelpIcon
    : node.decides
      ? SplitIcon
      : (ICONS[node.kind] ?? BoxIcon)
  const took =
    lit && !lit.quiet
      ? lit.state === "running"
        ? duration(Math.max(0, lights.now - lit.since))
        : lit.seconds !== undefined && duration(lit.seconds)
      : null
  const many = !lit
    ? null
    : lit.running > 1
      ? `${lit.running} at once`
      : lit.times > 1
        ? `× ${lit.times}`
        : null
  // Where a function is written is in its details.
  const answering = answeringModelFor(node, lights.inside)
  const plain =
    node.kind === "function" &&
    node.sub === undefined &&
    !node.asks &&
    !answering
  const words = took
    ? [took, many].filter(Boolean).join(", ")
    : plain
      ? ""
      : about(node)
  const title = node.title ?? node.id
  const marks = (["before", "after"] as const).map(
    (when) =>
      waits[when].includes(path) && (
        <span
          key={when}
          role="img"
          aria-label={`Runs wait ${when} it`}
          title={`Runs wait ${when} it`}
          className={cn(
            "from-below absolute left-5 z-10 grid size-5 place-items-center rounded-full bg-warn text-background shadow-node",
            isRouter(node) && "-left-2.5",
            when === "before" ? "-top-2.5" : "-bottom-2.5"
          )}
        >
          <PauseIcon className="size-3 fill-current" />
        </span>
      )
  )
  if (isRouter(node))
    return (
      <div
        data-path={path}
        data-state={lit?.state}
        className={cn(
          "hue-5 grid size-full place-items-center rounded-full border border-edge/40 bg-tile! shadow-node transition-[border-color,box-shadow] duration-200 hover:border-primary",
          fresh.has(path) && "arrives",
          lit && RING[lit.state],
          lights.used && !lit && "opacity-60 shadow-none",
          selected && "outline-2 outline-offset-3 outline-ring"
        )}
      >
        <Ends path={path} />
        {marks}
        <SplitIcon aria-hidden className="size-3.5" />
        <span aria-hidden className="named">
          {title}
        </span>
      </div>
    )
  return (
    <div
      data-path={path}
      data-state={lit?.state}
      className={cn(
        "flex size-full gap-2.5 rounded-[10px] border border-edge/30 bg-tile px-3 text-card-foreground transition-[border-color,box-shadow,color,background-color] duration-200",
        fresh.has(path) && "arrives",
        group
          ? "h-full items-start border-dashed bg-tile/40 pt-2"
          : "items-center shadow-node hover:border-primary/60",
        lit && RING[lit.state],
        lights.used &&
          !lit &&
          "bg-transparent text-muted-foreground shadow-none [&>span]:opacity-60",
        selected && "outline-2 outline-offset-3 outline-ring"
      )}
    >
      <Ends path={path} />
      {marks}
      <span
        aria-hidden
        className={cn(
          "grid size-5 shrink-0 place-items-center bg-transparent!",
          node.asks
            ? "hue-4"
            : node.decides
              ? "hue-5"
              : (HUE[node.kind] ?? "hue-0"),
          group && "size-4 [&>svg]:size-3.5"
        )}
      >
        <Icon className="size-4" />
      </span>
      <div className={cn("min-w-0 flex-1", group && "flex gap-2")}>
        <div className="truncate text-[13px] leading-4 font-semibold">
          {title}
        </div>
        {(words || answering) && (
          <div
            title={
              answering && !took
                ? `${words ? `${words} → ` : ""}${answering}`
                : undefined
            }
            className="truncate text-xs leading-4.5 text-muted-foreground tabular-nums"
          >
            {words}
            {!took && answering && (
              <span className="font-medium text-primary">
                {words ? ` → ${answering}` : answering}
              </span>
            )}
          </div>
        )}
      </div>
      {lit && <StateIcon key={lit.state} state={lit.state} pops />}
    </div>
  )
}

const TIPS = {
  down: "l-4.5,-7h9z",
  up: "l-4.5,7h9z",
  left: "l7,-4.5v9z",
}

type DrawnEdge = Edge<{ line: Line }, "drawn">
function Drawn({ id, target, data }: EdgeProps<DrawnEdge>) {
  const { d, tip, label, maybe, link, middle } = data!.line
  const lights = useContext(Lights)
  const { offers, start, fresh } = useContext(Tools)
  const actions = offers?.lines[id]
  const taken = lights.lines.has(id)
  const live = taken && lights.nodes.get(target)?.state === "running"
  return (
    <g
      data-line={id}
      data-taken={taken || undefined}
      className={cn("line", fresh.has(id) && "draws")}
    >
      <BaseEdge
        path={d}
        interactionWidth={0} // it would lie over the points that lines are drawn from
        pathLength={fresh.has(id) ? 1 : undefined}
        className={cn(
          "fill-none! stroke-edge! stroke-[1.5]! transition-[stroke]",
          maybe && "[stroke-dasharray:5_4]",
          link && "stroke-1! [stroke-dasharray:2_4]",
          taken && "stroke-primary! stroke-2!",
          live && "flows [stroke-dasharray:7_4]"
        )}
      />
      {tip && (
        <path
          d={`M${tip.x},${tip.y}${TIPS[tip.to]}`}
          className={cn("fill-edge", taken && "fill-primary")}
        />
      )}
      {label && (
        <text
          // Beside the button on the line, not under it.
          x={label.x}
          y={label.y + 4}
          className="fill-muted-foreground stroke-background stroke-4 text-xs [paint-order:stroke]"
        >
          {label.text}
        </text>
      )}
      {actions && (
        <EdgeLabelRenderer>
          <button
            type="button"
            aria-label={`Change the line from ${id.replace(" → ", " to ")}`}
            title={actions.map((a) => a.label).join(", ")}
            // React Flow lays these out in one place; this puts it on the line.
            style={{
              transform: `translate(-50%, -50%) translate(${middle.x}px, ${middle.y}px)`,
            }}
            className="nodrag nopan plus pointer-events-auto absolute z-2 grid size-5 place-items-center rounded-full border border-edge/60 bg-board text-muted-foreground outline-none hover:border-primary hover:bg-strong hover:text-white focus-visible:border-primary focus-visible:bg-strong focus-visible:text-white focus-visible:ring-2 focus-visible:ring-ring"
            onClick={(e) => {
              e.stopPropagation()
              start(id, actions[0].id)
            }}
          >
            <PlusIcon className="size-3" />
          </button>
        </EdgeLabelRenderer>
      )}
    </g>
  )
}

const nodeTypes = { box: Box }
const edgeTypes = { drawn: Drawn }

const flowNodes = (
  picture: Picture,
  picked: string | null,
  states: Record<string, string>
): BoxNode[] =>
  picture.nodes.map((placed) => ({
    id: placed.path,
    type: "box",
    position: { x: placed.x, y: placed.y },
    width: placed.w,
    height: placed.h,
    zIndex: placed.depth * 2,
    selected: placed.path === picked,
    selectable: !isEnd(placed.node),
    focusable: !isEnd(placed.node),
    ariaRole: isEnd(placed.node) ? "img" : "button",
    ariaLabel: isEnd(placed.node)
      ? placed.node.kind
      : [
          placed.node.title ?? placed.node.id,
          STATES[states[placed.path]]?.toLowerCase(),
        ]
          .filter(Boolean)
          .join(", "),
    data: { placed },
  }))
const flowEdges = (picture: Picture): DrawnEdge[] =>
  picture.lines.map((line) => ({
    id: line.id,
    type: "drawn",
    source: line.from,
    target: line.to,
    zIndex: (line.from.split(":").length - 1) * 2 + 1,
    data: { line },
  }))

export function GraphView({ agent }: { agent: Agent }) {
  useWatched(dock)
  const look = dock.look(agent.id)
  const inside = look?.inside
  if (!inside) return <Words>{look?.problem || "Loading…"}</Words>
  if (!inside.ok || (!inside.graph && !inside.crew))
    return <Words>No graph while the agent does not load</Words>
  return (
    <ReactFlowProvider key={agent.id}>
      <Board agent={agent} inside={inside} />
    </ReactFlowProvider>
  )
}

const Words = ({ children }: { children: string }) => (
  <p className="p-4 text-sm text-muted-foreground">{children}</p>
)

const LABELS = {
  "node.a11yDescription.default": "Press Enter for details",
  "edge.a11yDescription.default": "",
  "node.a11yDescription.keyboardDisabled": "Press Enter for details",
}
const NOWHERE = { before: [], after: [] }
const EDGE = 24 // kept free around the graph
const READABLE = 0.85 // below this the words in the nodes are too small
const calm = matchMedia("(prefers-reduced-motion: reduce)")

/** The rectangle around some nodes. */
function around(nodes: Placed[]) {
  const x = Math.min(...nodes.map((n) => n.x))
  const y = Math.min(...nodes.map((n) => n.y))
  return {
    x,
    y,
    w: Math.max(...nodes.map((n) => n.x + n.w)) - x,
    h: Math.max(...nodes.map((n) => n.y + n.h)) - y,
  }
}

function Board({ agent, inside }: { agent: Agent; inside: Inside }) {
  const chat = useWatched(dock.chat(agent.id))
  const kept = dock.boards.get(agent.id)
  const picked = kept?.picked ?? null
  const pick = (path: string | null) => {
    dock.boards.set(agent.id, { ...dock.boards.get(agent.id), picked: path })
    dock.changed()
  }
  const picture = useMemo(
    () =>
      inside.crew ? crewPicture(inside.crew) : graphPicture(inside.graph!),
    [inside]
  )

  // What is new since the picture before this one: it is drawn as it arrives.
  const [drawn, setDrawn] = useState({
    picture,
    fresh: new Set<string>(),
    moves: false,
  })
  if (drawn.picture !== picture) {
    const old = new Set(
      [...drawn.picture.nodes, ...drawn.picture.lines].map(nameOf)
    )
    const fresh = [...picture.nodes, ...picture.lines]
      .map(nameOf)
      .filter((name) => !old.has(name))
    setDrawn({ picture, fresh: new Set(fresh), moves: true })
  }
  useEffect(() => {
    if (!drawn.moves) return
    const timer = setTimeout(
      () => setDrawn((d) => ({ ...d, moves: false, fresh: new Set() })),
      900
    )
    return () => clearTimeout(timer)
  }, [drawn])

  const board = useRef<HTMLDivElement>(null)

  // What can be changed here.
  const edits = dock.canEdit && Boolean(dock.kindOf(agent).edits)
  const { id, version } = agent
  useEffect(() => {
    if (edits) void dock.offers(id)
  }, [edits, id, version])
  const bench = edits ? dock.bench(id) : undefined
  const offers = bench?.offers ?? null
  const editing = bench?.editing ?? null
  const [sharing, share] = useState(false) // the state is open
  const [wide, setWide] = useState(false) // the details are over the whole graph
  const shared = offers?.state
  const set = (next: Editing | null) => dock.setBench(id, { editing: next })
  const before = useRef<HTMLElement | null>(null) // where the keyboard was
  const stop = () => {
    set(null)
    const back = before.current?.isConnected
      ? before.current
      : board.current?.querySelector<HTMLElement>("button")
    requestAnimationFrame(() => back?.focus({ preventScroll: true }))
  }
  const start = (at: string, action: string, more: Partial<Editing> = {}) => {
    before.current = document.activeElement as HTMLElement | null
    set({ at, action, values: {}, ...more })
    dock.setBench(id, { done: null })
  }
  const actions = editing
    ? editing.at === ""
      ? offers?.board.filter((a) => a.id === editing.action)
      : (offers?.nodes[editing.at] ?? offers?.lines[editing.at])
    : undefined
  const nameAt = (path: string) => {
    if (path.startsWith("state:"))
      return path === "state:" ? "State" : path.slice("state:".length)
    const node = picture.nodes.find((n) => n.path === path)?.node
    if (!node) return path
    return isEnd(node)
      ? node.kind === "start"
        ? "Start"
        : "End"
      : (node.title ?? node.id)
  }

  // The run of this conversation, or one that another client started.
  const mine = chat.last
  const other = dock.runs.find(
    (r) => r.agent === agent.id && r.task !== chat.task
  )
  const pin = dock.pinned.get(agent.id)
  const pinned = pin?.turns === chat.turns.length ? pin : null
  const foreign = !pinned && mine?.state !== "running" && other ? other : null
  const steps = inPicture(
    pinned?.steps ?? foreign?.steps ?? mine?.steps ?? [],
    inside.graph
  )
  const own = dock.runs.find((r) => r.task === chat.task)
  const state = pinned
    ? pinned.state
    : foreign
      ? dock.paceOf(foreign)
      : mine?.state === "running" && own
        ? dock.paceOf(own)
        : mine?.state
  const wrong = pinned ?? (foreign ? null : mine)
  const started = pinned?.started ?? foreign?.started ?? mine?.started ?? 0
  const running = !pinned && (foreign !== null || mine?.state === "running")
  const now = useNow(running)
  const progress = progressOf(
    picture,
    steps,
    state === "completed",
    inside.crew
  )

  const states = JSON.stringify(
    Object.fromEntries([...progress.nodes].map(([k, lit]) => [k, lit.state]))
  )
  const nodes = useMemo(
    () => flowNodes(picture, picked, JSON.parse(states)),
    [picture, picked, states]
  )
  const edges = useMemo(() => flowEdges(picture), [picture])
  const canWait = inside.abilities?.includes("pause") ?? false
  const waits = canWait ? pauses.of(agent.id) : NOWHERE
  const tools = { offers, start, fresh: drawn.fresh, waits }

  const flow = useReactFlow()
  const [moved, setMoved] = useState(Boolean(kept?.view))
  const working = picture.nodes
    .filter((n) => !n.group && progress.nodes.get(n.path)?.state === "running")
    .map((n) => n.path)
    .join("\n")

  // The graph starts at a size that can be read, from its top. It stays where the person moves it.
  useEffect(() => {
    const on = board.current!
    const show = (paths: string[], soft: boolean) => {
      const some = picture.nodes.filter((n) => paths.includes(n.path))
      if (!some.length) return
      const { x, y, zoom } = flow.getViewport()
      const box = around(some)
      const shift = (at: number, size: number, room: number) => {
        const before = EDGE - at
        const after = room - EDGE - (at + size)
        return before > 0 ? before : after < 0 ? Math.max(after, before) : 0
      }
      const dx = shift(box.x * zoom + x, box.w * zoom, on.clientWidth)
      const dy = shift(box.y * zoom + y, box.h * zoom, on.clientHeight)
      if (dx || dy)
        void flow.setViewport(
          { x: x + dx, y: y + dy, zoom },
          { duration: soft && !calm.matches ? 250 : 0 }
        )
    }
    const place = (soft: boolean) => {
      const { clientWidth: w, clientHeight: h } = on
      if (!w || !h) return
      if (!moved) {
        const all = around(picture.nodes)
        const fit = Math.min(
          (w - 2 * EDGE) / all.w,
          (h - 2 * EDGE - 24) / all.h
        )
        const zoom = Math.min(1, Math.max(READABLE, fit))
        void flow.setViewport(
          {
            x: (w - all.w * zoom) / 2 - all.x * zoom,
            y: Math.max(EDGE + 24, (h - all.h * zoom) / 2) - all.y * zoom,
            zoom,
          },
          { duration: soft && !calm.matches ? 420 : 0 }
        )
      }
      if (picked) show([picked], false)
      else if (!moved && working) show(working.split("\n"), false)
    }
    if (!moved && working && on.dataset.placed) {
      show(working.split("\n"), true)
    }
    const watch = new ResizeObserver(() => {
      // Only a new size places it again, not each step of a run.
      const size = `${on.clientWidth} ${on.clientHeight} ${picture.nodes.length}`
      const before = on.dataset.placed
      if (before === size) return
      on.dataset.placed = size
      // Another node: it glides to its new place. Another size of the window: it is just there.
      place(Boolean(before) && before!.split(" ")[2] !== size.split(" ")[2])
    })
    watch.observe(on)
    return () => watch.disconnect()
  }, [flow, picture, moved, picked, working])

  const close = () => {
    const path = picked
    pick(null)
    if (path)
      board.current
        ?.querySelector<HTMLElement>(`[data-id="${CSS.escape(path)}"]`)
        ?.focus({ preventScroll: true })
  }
  const open = picture.nodes.find((n) => n.path === picked)
  const routed = picture.lines.find((l) => l.to === picked)?.from ?? ""
  const closeState = () => {
    share(false)
    board.current
      ?.querySelector<HTMLElement>("[data-state-button]")
      ?.focus({ preventScroll: true })
  }
  return (
    <Tools value={tools}>
      <div
        className="relative flex size-full"
        onKeyDown={(e) => {
          if (e.key !== "Escape" || !(picked || editing || sharing)) return
          e.stopPropagation()
          if (editing) stop()
          else if (picked) close()
          else closeState()
        }}
      >
        <div
          ref={board}
          data-moves={drawn.moves || undefined}
          className="board @container relative min-w-0 flex-1 bg-board"
        >
          <Lights value={{ ...progress, used: steps.length > 0, now, inside }}>
            <ReactFlow
              nodes={nodes}
              edges={edges}
              nodeTypes={nodeTypes}
              edgeTypes={edgeTypes}
              ariaLabelConfig={LABELS}
              defaultViewport={kept?.view}
              minZoom={0.1}
              maxZoom={2}
              nodesDraggable={false}
              nodesConnectable={offers !== null}
              connectionRadius={36}
              connectionLineStyle={{ stroke: "var(--primary)", strokeWidth: 2 }}
              isValidConnection={({ source, target }) =>
                Boolean(
                  offers?.nodes[source]
                    ?.find((a) => a.id === "connect")
                    ?.fields[0].choices.some(([to]) => to === target)
                )
              }
              onConnect={({ source, target }) =>
                start(source, "connect", { values: { to: target }, look: true })
              }
              onConnectEnd={(event, { fromNode, toNode, isValid }) => {
                // Let go over nothing: a new node comes there.
                const over = event.target as HTMLElement | null
                if (
                  fromNode &&
                  !toNode &&
                  !isValid &&
                  over?.classList.contains("react-flow__pane") &&
                  offers?.board.some((a) => a.id === "add")
                ) {
                  pick(null)
                  share(false)
                  start("", "add", { values: { after: fromNode.id } })
                }
              }}
              edgesFocusable={false}
              elevateNodesOnSelect={false}
              deleteKeyCode={null}
              onMoveStart={(event) => {
                if (event) setMoved(true)
              }}
              onMoveEnd={(_, view) => {
                if (moved)
                  dock.boards.set(agent.id, {
                    picked: dock.boards.get(agent.id)?.picked ?? null,
                    view,
                  })
              }}
              onNodesChange={(changes) => {
                for (const change of changes)
                  if (change.type === "select" && change.selected) {
                    pick(change.id)
                    share(false)
                    // A form that is half filled in stays.
                    if (editing && !Object.keys(editing.values).length)
                      set(null)
                  }
              }}
              onPaneClick={() => pick(null)}
            >
              <Background
                variant={BackgroundVariant.Dots}
                gap={24}
                size={1.5}
                color="var(--grid-wide)"
              />
              <Controls
                showInteractive={false}
                fitViewOptions={{ padding: "24px", maxZoom: 1 }}
                onZoomIn={() => setMoved(true)}
                onZoomOut={() => setMoved(true)}
                onFitView={() => setMoved(true)}
              />
              {moved && !open && !editing && !sharing && (
                <MiniMap
                  className="mb-6!"
                  ariaLabel="Small map of the graph"
                  pannable
                  zoomable
                  nodeColor={(n) => {
                    const lit = progress.nodes.get(n.id)?.state
                    return lit === "running"
                      ? "var(--primary)"
                      : lit === "waiting"
                        ? "var(--warn)"
                        : lit === "failed"
                          ? "var(--destructive)"
                          : lit
                            ? "var(--ok)"
                            : "var(--edge)"
                  }}
                />
              )}
            </ReactFlow>
          </Lights>
          <Legend picture={picture} />
          {edits && (
            <Bench
              agent={agent}
              offers={offers}
              problem={bench?.problem ?? ""}
              open={editing?.at === "" ? editing.action : undefined}
              onStart={start}
              sharing={sharing && !editing && !open}
              onShare={() => {
                if (sharing && !editing && !open) return share(false)
                pick(null)
                set(null)
                share(true)
              }}
            />
          )}
          <Saved agent={agent} />
          {state && (
            <div
              className={cn(
                "from-below absolute top-14 left-3 flex h-8 items-center gap-2 text-xs @xl:top-3",
                (picked || editing) && "top-14"
              )}
            >
              <State state={state} />
              <span className="text-muted-foreground tabular-nums">
                {duration(
                  running
                    ? Math.max(0, now - started)
                    : ((pinned ?? mine)?.seconds ?? 0)
                )}
                {foreign && ", from another client"}
                {pinned && `, ${clock(pinned.started)}`}
              </span>
              {pinned && (
                <button
                  type="button"
                  className="min-h-6 font-medium text-primary hover:underline"
                  onClick={() => {
                    dock.pinned.delete(agent.id)
                    dock.changed()
                  }}
                >
                  Clear
                </button>
              )}
            </div>
          )}
        </div>
        {editing && actions?.length ? (
          <EditPanel
            key={`${editing.at} ${editing.look ? "look" : ""}`}
            agent={agent}
            actions={actions}
            editing={editing}
            place={editing.at.split(" → ").map(nameAt).join(" to ")}
            nameOf={nameAt}
            steps={steps}
            run={pinned?.run ?? foreign?.task ?? mine?.task ?? chat.task}
            onChange={set}
            onSaved={(edited, name) => {
              const { label } =
                actions.find((a) => a.id === editing.action) ?? actions[0]
              dock.setBench(id, {
                editing: null,
                done: { edited, words: `${label}: ${name}` },
              })
              pick(null)
            }}
            onClose={stop}
          />
        ) : open ? (
          <NodeDetails
            key={open.path}
            agent={agent}
            node={open.node}
            crew={inside.crew}
            path={open.path}
            steps={steps}
            run={pinned?.run ?? foreign?.task ?? mine?.task ?? chat.task}
            problem={wrong?.problem ?? ""}
            where={wrong?.where ?? null}
            actions={
              // Where the ways of a router go is changed at its node.
              open.node.kind === "router"
                ? (offers?.nodes[routed]?.filter((a) => a.id === "lines") ?? [])
                : (offers?.nodes[open.path] ?? [])
            }
            onAction={(action) =>
              start(open.node.kind === "router" ? routed : open.path, action)
            }
            ways={picture.lines.filter(
              (l) =>
                l.by === open.path ||
                (open.node.chooses && l.from === open.path)
            )}
            pausing={
              canWait && open.node.kind !== "router" && !open.path.includes(":")
                ? {
                    before: waits.before.includes(open.path),
                    after: waits.after.includes(open.path),
                  }
                : undefined
            }
            onPause={(when) => {
              pauses.toggle(agent.id, when, open.path)
              dock.changed()
            }}
            onAsk={
              dock.canEdit
                ? () => {
                    const { file, line, title, id: name } = open.node
                    const place = file ? ` (${file}:${line})` : ""
                    dock.ask(id, `About “${title ?? name}”${place}: `)
                    pick(null)
                  }
                : undefined
            }
            shared={shared?.fields ?? []}
            canTry={
              (inside.abilities?.includes("only") ?? false) &&
              open.node.takes !== undefined &&
              !open.path.includes(":")
            }
            nameOf={nameAt}
            wide={wide}
            onWide={setWide}
            onClose={close}
          />
        ) : sharing && offers && shared ? (
          <StatePanel
            offers={{ ...offers, state: shared }}
            nameOf={nameAt}
            onAction={start}
            onPick={(node) => {
              share(false)
              pick(node)
            }}
            onClose={closeState}
          />
        ) : null}
      </div>
    </Tools>
  )
}

const nameOf = (one: Placed | Line) => ("path" in one ? one.path : one.id)

/** What can be added, or why only the code can change this one. */
function Bench(props: {
  agent: Agent
  offers: Offers | null
  problem: string
  open?: string
  onStart: (at: string, action: string) => void
  sharing: boolean
  onShare: () => void
}) {
  const { offers, problem } = props
  if (offers?.board.length)
    return (
      <div className="absolute top-3 right-3 flex flex-wrap justify-end gap-1.5">
        {offers.board.length > 1 ? (
          <Menu
            button={
              <Button
                size="sm"
                variant={props.open ? "secondary" : "default"}
              />
            }
            className="w-44"
            items={offers.board.map((a) => ({
              id: a.id,
              label: a.label.replace(/^(Add|New) (.)/, (_, __, one) =>
                one.toUpperCase()
              ),
              onPick: () => props.onStart("", a.id),
            }))}
          >
            <PlusIcon /> Add
          </Menu>
        ) : (
          offers.board.map((a) => (
            <Button
              key={a.id}
              size="sm"
              variant={a.id === props.open ? "secondary" : "default"}
              aria-expanded={a.id === props.open}
              onClick={() => props.onStart("", a.id)}
            >
              <PlusIcon /> {a.label}
            </Button>
          ))
        )}
        {offers.state && (
          <Button
            data-state-button
            size="sm"
            variant={props.sharing ? "secondary" : "outline"}
            aria-expanded={props.sharing}
            onClick={props.onShare}
          >
            <BracesIcon /> State
          </Button>
        )}
      </div>
    )
  if (!problem) return null
  return (
    <p className="absolute top-3 right-3 max-w-72 rounded-lg border bg-card px-2.5 py-1.5 text-xs text-muted-foreground shadow-node">
      {problem}.{" "}
      <a
        className="text-primary underline underline-offset-3"
        href={linkTo(props.agent.id, "code")}
      >
        Open the code
      </a>
      {dock.kindOf(props.agent).code !== false &&
        props.agent.framework === "langgraph" && (
          <>
            {" or "}
            <button
              type="button"
              className="text-primary underline underline-offset-3"
              onClick={() =>
                dock.ask(
                  props.agent.id,
                  `Rewrite how this graph is built, with the same nodes and lines, so that it can be changed on its picture: one builder = StateGraph(State), at the top of a file or in one function that returns it, then one builder.add_node, add_edge or add_conditional_edges on each line, with no loops or conditions around them. Now: ${problem}`
                )
              }
            >
              ask a coding agent
            </button>
          </>
        )}
    </p>
  )
}

/** The change that was just saved, and the way back. */
function Saved({ agent }: { agent: Agent }) {
  const done = dock.bench(agent.id)?.done
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  if (!done) return null
  return (
    <div className="from-below absolute bottom-4 left-1/2 z-10 grid max-w-[80%] -translate-x-1/2 gap-1 rounded-lg border bg-popover px-3 py-2 text-sm shadow-lg">
      <div className="flex items-center gap-2">
        <StateIcon state="done" pops />
        <span role="status" className="min-w-0 truncate">
          Saved. {done.words}
        </span>
        <Button
          variant="outline"
          size="sm"
          disabled={busy}
          onClick={async () => {
            setBusy(true)
            try {
              await takeBack(agent.id, done.edited)
              dock.dropFiles(
                agent.id,
                done.edited.changes.map((c) => c.path)
              )
              dock.setBench(agent.id, { done: null })
              setProblem("")
            } catch (error) {
              setProblem(messageOf(error))
            }
            await dock.refresh()
            setBusy(false)
          }}
        >
          <Undo2Icon /> Undo
        </Button>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Close"
          onClick={() => dock.setBench(agent.id, { done: null })}
        >
          <XIcon />
        </Button>
      </div>
      <Problem>{problem}</Problem>
    </div>
  )
}

/** What the lines mean, for those that are there. */
function Legend({ picture }: { picture: Picture }) {
  const kinds = [
    [picture.lines.some((l) => l.maybe), "5 4", "only sometimes"],
    [picture.lines.some((l) => l.link), "2 4", "does this task"],
  ] as const
  if (!kinds.some(([there]) => there)) return null
  return (
    <ul className="pointer-events-none absolute bottom-4 left-14 flex gap-4 text-xs text-muted-foreground">
      {kinds.map(
        ([there, dash, words]) =>
          there && (
            <li key={words} className="flex items-center gap-1.5">
              <svg aria-hidden width="24" height="2" className="stroke-edge">
                <path d="M0,1H24" strokeWidth="2" strokeDasharray={dash} />
              </svg>
              {words}
            </li>
          )
      )}
    </ul>
  )
}
