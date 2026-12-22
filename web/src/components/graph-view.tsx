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
import { clock, duration, useNow } from "@/lib/format"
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
      aria-label={lit ? `${title}, ${lit.state}` : title}
      className={cn(
        "flex size-full gap-2 rounded-lg border bg-card px-2.5 text-card-foreground transition-[border-color,box-shadow,opacity]",
        group ? "h-full items-start bg-card/50 pt-2" : "items-center shadow-xs",
        lit && RING[lit.state],
        lights.used && !lit && "opacity-55",
        selected && "outline-2 outline-offset-2 outline-ring"
      )}
    >
      <Ends />
      <Icon aria-hidden className="size-4 shrink-0 text-muted-foreground" />
      <div className={cn("min-w-0 flex-1", group && "flex gap-2")}>
        <div className="truncate text-[13px] leading-4 font-semibold">
          {title}
        </div>
        <div className="truncate text-xs leading-4 text-muted-foreground tabular-nums">
          {words}
        </div>
      </div>
      {lit && <StateIcon state={lit.state} />}
    </div>
  )
}

const TIPS = {
  down: "l-4.5,-7h9z",
  up: "l-4.5,7h9z",
  left: "l7,-4.5v9z",
}

type DrawnEdge = Edge<{ line: Line }, "drawn">
function Drawn({ id, data }: EdgeProps<DrawnEdge>) {
  const { d, tip, label, maybe, link } = data!.line
  const taken = useContext(Lights).lines.has(id)
  return (
    <g data-line={id} data-taken={taken || undefined}>
      <BaseEdge
        path={d}
        className={cn(
          "fill-none! stroke-edge! stroke-[1.5]! transition-[stroke]",
          maybe && "[stroke-dasharray:5_4]",
          link && "stroke-1! [stroke-dasharray:2_4]",
          taken && "stroke-primary! stroke-2!"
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

const flowNodes = (picture: Picture, picked: string | null): BoxNode[] =>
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

function Board({ agent, inside }: { agent: Agent; inside: Inside }) {
  const chat = useWatched(dock.chat(agent.id))
  const [picked, setPicked] = useState<string | null>(null)
  const picture = useMemo(
    () =>
      inside.crew ? crewPicture(inside.crew) : graphPicture(inside.graph!),
    [inside]
  )
  const nodes = useMemo(() => flowNodes(picture, picked), [picture, picked])
  const edges = useMemo(() => flowEdges(picture), [picture])

  // The run of this conversation, or one that another client started.
  const mine = chat.last
  const other = dock.runs.find(
    (r) => r.agent === agent.id && r.task !== chat.task
  )
  const pin = dock.pinned.get(agent.id)
  const pinned = pin?.turns === chat.turns.length ? pin : null
  const foreign = !pinned && mine?.state !== "running" && other ? other : null
  const steps = pinned?.steps ?? foreign?.steps ?? mine?.steps ?? []
  const state = pinned ? pinned.state : foreign ? "running" : mine?.state
  const started = pinned?.started ?? foreign?.started ?? mine?.started ?? 0
  const running = !pinned && state === "running"
  const now = useNow(running)
  const progress = progressOf(
    picture,
    steps,
    state === "completed",
    inside.crew
  )

  // The whole graph stays in view until the person moves it.
  const { fitView } = useReactFlow()
  const board = useRef<HTMLDivElement>(null)
  const [moved, setMoved] = useState(false)
  useEffect(() => {
    if (moved) return
    const fit = () => void fitView({ padding: "24px", maxZoom: 1 })
    const watch = new ResizeObserver(fit)
    watch.observe(board.current!)
    return () => watch.disconnect()
  }, [fitView, picture, moved])

  const open = picture.nodes.find((n) => n.path === picked)
  return (
    <div ref={board} className="relative size-full">
      <Lights value={{ ...progress, used: steps.length > 0, now }}>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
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
          onNodesChange={(changes) => {
            for (const change of changes)
              if (change.type === "select" && change.selected)
                setPicked(change.id)
          }}
          onPaneClick={() => setPicked(null)}
        >
          <Background />
          <Controls
            showInteractive={false}
            onZoomIn={() => setMoved(true)}
            onZoomOut={() => setMoved(true)}
            onFitView={() => setMoved(false)}
          />
          {moved && !open && (
            <MiniMap
              className="mb-6!"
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
      {state && (
        <div className="absolute top-3 left-3 flex items-center gap-2 rounded-md border bg-card px-2 py-1 text-xs">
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
              className="font-medium text-primary hover:underline"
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
      {open && (
        <NodeDetails
          agent={agent}
          node={open.node}
          crew={inside.crew}
          onClose={() => setPicked(null)}
        />
      )}
    </div>
  )
}
