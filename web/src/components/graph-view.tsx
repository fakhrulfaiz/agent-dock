// The graph or the crew of an agent. It can be moved and zoomed, and its nodes light up during a run.
import {
  Background,
  BaseEdge,
  Controls,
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
  BoxIcon,
  CircleHelpIcon,
  FunctionSquareIcon,
  LinkIcon,
  ListChecksIcon,
  UserIcon,
  WorkflowIcon,
  WrenchIcon,
} from "lucide-react"
import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react"

import { NodeDetails } from "@/components/node-details"
import { State, StateIcon } from "@/components/state"
import { dock } from "@/lib/dock"
import { clock, duration, STATES, useNow } from "@/lib/format"
import {
  about,
  crewPicture,
  graphPicture,
  isEnd,
  type Line,
  type Picture,
  type Placed,
} from "@/lib/layout"
import { progressOf, type Progress } from "@/lib/progress"
import type { Agent, Inside } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

const Lights = createContext<Progress & { used: boolean; now: number }>({
  nodes: new Map(),
  lines: new Set(),
  used: false,
  now: 0,
})

const ICONS: Record<string, typeof BoxIcon> = {
  function: FunctionSquareIcon,
  tools: WrenchIcon,
  graph: WorkflowIcon,
  chain: LinkIcon,
  person: UserIcon,
  task: ListChecksIcon,
}

const HUE: Record<string, string> = {
  function: "hue-0",
  tools: "hue-3",
  graph: "hue-1",
  chain: "hue-2",
  person: "hue-1",
  task: "hue-2",
}

const RING: Record<string, string> = {
  running: "border-primary ring-3 ring-primary/25",
  waiting: "border-warn ring-3 ring-warn/25",
  done: "border-ok/60",
  failed: "border-destructive ring-3 ring-destructive/20",
}

// React Flow draws a line only between nodes that have these; the lines know their own places.
const Ends = () => (
  <>
    <Handle type="target" position={Position.Top} isConnectable={false} />
    <Handle type="source" position={Position.Bottom} isConnectable={false} />
  </>
)

type BoxNode = Node<{ placed: Placed }, "box">
function Box({ data, selected }: NodeProps<BoxNode>) {
  const { node, group, path } = data.placed
  const lights = useContext(Lights)
  if (isEnd(node))
    return (
      <div className="grid size-full place-items-center rounded-full border bg-muted text-xs text-muted-foreground">
        <Ends />
        {node.kind === "start" ? "Start" : "End"}
      </div>
    )
  const lit = lights.nodes.get(path)
  const Icon = node.asks ? CircleHelpIcon : (ICONS[node.kind] ?? BoxIcon)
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
  const words = took ? [took, many].filter(Boolean).join(" · ") : about(node)
  const title = node.title ?? node.id
  return (
    <div
      data-path={path}
      data-state={lit?.state}
      className={cn(
        "flex size-full gap-2 rounded-lg border bg-card px-2 text-card-foreground transition-[border-color,box-shadow,color,background-color] duration-200",
        group ? "h-full items-start bg-card/50 pt-2" : "items-center shadow-sm",
        lit && RING[lit.state],
        lights.used &&
          !lit &&
          "bg-transparent text-muted-foreground shadow-none [&>span]:opacity-60",
        selected && "outline-2 outline-offset-3 outline-ring"
      )}
    >
      <Ends />
      <span
        aria-hidden
        className={cn(
          "grid size-7 shrink-0 place-items-center rounded-md",
          node.asks ? "hue-4" : (HUE[node.kind] ?? "hue-0"),
          group && "-mt-1 size-6"
        )}
      >
        <Icon className="size-4" />
      </span>
      <div className={cn("min-w-0 flex-1", group && "flex gap-2")}>
        <div className="truncate text-[13px] leading-4 font-semibold">
          {title}
        </div>
        <div className="truncate text-xs leading-4 text-muted-foreground tabular-nums">
          {words}
        </div>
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
  const { d, tip, label, maybe, link } = data!.line
  const lights = useContext(Lights)
  const taken = lights.lines.has(id)
  const live = taken && lights.nodes.get(target)?.state === "running"
  return (
    <g data-line={id} data-taken={taken || undefined}>
      <BaseEdge
        path={d}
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
          x={label.x}
          y={label.y + 4}
          textAnchor="middle"
          className="fill-muted-foreground stroke-background stroke-4 text-xs [paint-order:stroke]"
        >
          {label.text}
        </text>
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
  "node.a11yDescription.keyboardDisabled": "Press Enter for details",
}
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

  // The run of this conversation, or one that another client started.
  const mine = chat.last
  const other = dock.runs.find(
    (r) => r.agent === agent.id && r.task !== chat.task
  )
  const pin = dock.pinned.get(agent.id)
  const pinned = pin?.turns === chat.turns.length ? pin : null
  const foreign = !pinned && mine?.state !== "running" && other ? other : null
  const steps = pinned?.steps ?? foreign?.steps ?? mine?.steps ?? []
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

  const flow = useReactFlow()
  const board = useRef<HTMLDivElement>(null)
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
    const place = () => {
      const { clientWidth: w, clientHeight: h } = on
      if (!w || !h) return
      if (!moved) {
        const all = around(picture.nodes)
        const fit = Math.min(
          (w - 2 * EDGE) / all.w,
          (h - 2 * EDGE - 24) / all.h
        )
        const zoom = Math.min(1, Math.max(READABLE, fit))
        void flow.setViewport({
          x: (w - all.w * zoom) / 2 - all.x * zoom,
          y: Math.max(EDGE + 24, (h - all.h * zoom) / 2) - all.y * zoom,
          zoom,
        })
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
      if (on.dataset.placed === size) return
      on.dataset.placed = size
      place()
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
  return (
    <div
      className="relative flex size-full"
      onKeyDown={(e) => {
        if (e.key !== "Escape" || !picked) return
        e.stopPropagation()
        close()
      }}
    >
      <div ref={board} className="relative min-w-0 flex-1 bg-board">
        <Lights value={{ ...progress, used: steps.length > 0, now }}>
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
            nodesConnectable={false}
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
                if (change.type === "select" && change.selected) pick(change.id)
            }}
            onPaneClick={() => pick(null)}
          >
            <Background gap={20} size={1.5} color="var(--dots)" />
            <Controls
              showInteractive={false}
              fitViewOptions={{ padding: "24px", maxZoom: 1 }}
              onZoomIn={() => setMoved(true)}
              onZoomOut={() => setMoved(true)}
              onFitView={() => setMoved(true)}
            />
            {moved && !open && (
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
        {state && (
          <div className="from-below absolute top-3 left-3 flex items-center gap-2 rounded-md border bg-card px-2 py-1 text-xs">
            <State state={state} />
            <span className="text-muted-foreground tabular-nums">
              {duration(
                running
                  ? Math.max(0, now - started)
                  : ((pinned ?? mine)?.seconds ?? 0)
              )}
              {foreign && " · from another client"}
              {pinned && ` · ${clock(pinned.started)}`}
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
      {open && (
        <NodeDetails
          key={open.path}
          agent={agent}
          node={open.node}
          crew={inside.crew}
          path={open.path}
          steps={steps}
          problem={wrong?.problem ?? ""}
          where={wrong?.where ?? null}
          onClose={close}
        />
      )}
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
    <ul className="pointer-events-none absolute bottom-4 left-14 flex gap-4 rounded-md border bg-card px-2 py-1 text-xs text-muted-foreground">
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
