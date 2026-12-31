// A harness as a picture: its model, what it knows on the left and what it can do on the right. The parts light up during a run.
import {
  BookOpenIcon,
  BotIcon,
  BrainIcon,
  FileTextIcon,
  FolderOpenIcon,
  PencilLineIcon,
  SquareTerminalIcon,
  WrenchIcon,
} from "lucide-react"

import { StateIcon } from "@/components/state"
import { wholeTurns } from "@/lib/chat"
import { dock } from "@/lib/dock"
import { STATES } from "@/lib/format"
import { lightsOf, type Part } from "@/lib/harness"
import type { Agent, Step, StepState } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

const ROW = 44 // a part and the space below it
const MOST = 6 // of one group; the rest is one box that leads to the list
const LEFT: Part["group"][] = ["instructions", "memory", "skills"]
const RIGHT: Part["group"][] = ["may", "tools", "subagents"]

type Box = {
  key: string
  name: string
  part?: Part
  state?: StepState
  off?: boolean
}

const LIT: Partial<Record<StepState, string>> = {
  running: "border-primary ring-3 ring-primary/25",
  waiting: "border-warn ring-3 ring-warn/25",
  done: "border-ok",
  failed: "border-destructive",
}

function iconOf({ group, key }: Part) {
  if (group === "instructions") return FileTextIcon
  if (group === "memory") return BrainIcon
  if (group === "skills") return BookOpenIcon
  if (group === "subagents") return BotIcon
  if (key === "read") return FolderOpenIcon
  if (key === "change") return PencilLineIcon
  if (key === "commands") return SquareTerminalIcon
  return WrenchIcon
}

export function HarnessPicture(props: {
  agent: Agent
  parts: Part[]
  onPick: (key: string) => void
  steps?: Step[]
}) {
  const { agent, parts, onPick, steps: givenSteps } = props
  const { runs } = useWatched(dock)
  const chat = useWatched(dock.chat(agent.id))
  const mine = wholeTurns(chat.turns).at(-1)
  const other = runs.find((r) => r.agent === agent.id && r.task !== chat.task)
  const lights = lightsOf(
    givenSteps ?? ((mine?.state !== "running" && other ? other : mine)?.steps ?? []),
    parts
  )
  const side = (groups: Part["group"][]) =>
    groups.flatMap((group): Box[] => {
      const all = parts
        .filter((p) => p.group === group)
        .map((part) => ({
          key: part.key,
          name: part.name,
          part,
          state: lights.get(part.key),
          off: !part.on,
        }))
      if (all.length <= MOST) return all
      const rest = all.slice(MOST - 1)
      const lit =
        rest.find((b) => b.state === "running") ?? rest.find((b) => b.state)
      return [
        ...all.slice(0, MOST - 1),
        { key: rest[0].key, name: `${rest.length} more`, state: lit?.state },
      ]
    })
  const left = side(LEFT)
  const right = side(RIGHT)
  const height = Math.max(left.length, right.length) * ROW
  const model = lights.get("model")
  return (
    <div
      role="group"
      aria-label="Picture of the harness"
      className="grid grid-cols-[minmax(0,1fr)_1.5rem_minmax(0,5rem)_1.5rem_minmax(0,1fr)] items-center rounded-lg bg-well p-3 sm:grid-cols-[minmax(0,1fr)_4rem_minmax(0,11rem)_4rem_minmax(0,1fr)]"
    >
      <Side boxes={left} onPick={onPick} />
      <Lines boxes={left} height={height} />
      <div
        className={cn(
          "grid justify-items-center gap-1 rounded-lg border bg-card px-2 py-3 text-center transition-shadow",
          model && LIT[model]
        )}
      >
        <span className="flex items-center gap-1.5 text-sm font-semibold">
          Model
          {model && <StateIcon state={model} />}
        </span>
        <span
          className="w-full truncate text-xs text-muted-foreground"
          title={agent.model ?? ""}
        >
          {agent.model}
        </span>
      </div>
      <Lines boxes={right} height={height} mirrored />
      <Side boxes={right} onPick={onPick} />
    </div>
  )
}

function Side({
  boxes,
  onPick,
}: {
  boxes: Box[]
  onPick: (key: string) => void
}) {
  return (
    <ul className="grid min-w-0 grid-cols-1 content-center">
      {boxes.map(({ key, name, part, state, off }) => {
        const Icon = part && iconOf(part)
        const said = [name, off && "off", state && STATES[state]?.toLowerCase()]
        return (
          <li key={key} className="flex items-center" style={{ height: ROW }}>
            <button
              type="button"
              title={name}
              aria-label={said.filter(Boolean).join(", ")}
              onClick={() => onPick(key)}
              className={cn(
                "flex h-9 w-full min-w-0 items-center gap-2 rounded-lg border bg-card px-2 text-left text-xs font-medium transition-shadow outline-none hover:border-primary focus-visible:ring-2 focus-visible:ring-ring sm:text-sm",
                off && "border-dashed bg-transparent text-muted-foreground",
                state && LIT[state]
              )}
            >
              {Icon && (
                <Icon
                  aria-hidden
                  className="hidden size-4 shrink-0 text-muted-foreground sm:block"
                />
              )}
              <span className="min-w-0 flex-1 truncate">{name}</span>
              {state && <StateIcon state={state} />}
            </button>
          </li>
        )
      })}
    </ul>
  )
}

/** From each box of a side to the model. */
function Lines(props: { boxes: Box[]; height: number; mirrored?: boolean }) {
  const { boxes, height } = props
  const top = (height - boxes.length * ROW) / 2 + ROW / 2
  const middle = height / 2
  return (
    <svg
      aria-hidden
      viewBox={`0 0 100 ${height}`}
      preserveAspectRatio="none"
      className={cn("w-full", props.mirrored && "-scale-x-100")}
      style={{ height }}
    >
      {boxes.map(({ key, state, off }, i) => {
        const y = top + i * ROW
        return (
          <path
            key={key}
            d={`M0 ${y}C60 ${y} 40 ${middle} 100 ${middle}`}
            fill="none"
            vectorEffect="non-scaling-stroke"
            strokeWidth={state === "running" ? 2 : 1}
            strokeDasharray={off ? "3 4" : undefined}
            className={state === "running" ? "stroke-primary" : "stroke-edge"}
          />
        )
      })}
    </svg>
  )
}
