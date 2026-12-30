import {
  CheckIcon,
  CopyIcon,
  EllipsisIcon,
  PauseIcon,
  PencilIcon,
  PlayIcon,
  SparklesIcon,
  SplineIcon,
  Trash2Icon,
  XIcon,
} from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { Listing } from "@/components/code"
import { Menu, type MenuItem } from "@/components/menu"
import { State } from "@/components/state"
import { Tries } from "@/components/steps"
import { StepInOut } from "@/components/trace-view"
import { TryNode } from "@/components/try-node"
import { Button } from "@/components/ui/button"
import type { EditAction, SharedField } from "@/lib/edits"
import { duration } from "@/lib/format"
import { linkTo } from "@/lib/route"
import type { Line } from "@/lib/layout"
import type { Agent, Crew, GraphNode, Step, Tool, Where } from "@/lib/types"

const isLines = (a: EditAction) => a.id === "lines"

const KINDS: Record<string, string> = {
  function: "Function",
  tools: "Tools",
  graph: "Graph",
  chain: "Chain",
  person: "Member",
  agent: "Agent",
  task: "Task",
  step: "Step",
  router: "Router",
}

function Text({ label, text }: { label: string; text?: string | null }) {
  if (!text) return null
  return (
    <section>
      <h4 className="mb-1 text-xs font-medium text-muted-foreground">
        {label}
      </h4>
      <p className="text-sm wrap-break-word whitespace-pre-wrap">{text}</p>
    </section>
  )
}

function Tools({ tools }: { tools: Tool[] }) {
  return tools.map((t) => (
    <section key={t.name}>
      <h4 className="font-mono text-xs font-semibold">{t.name}</h4>
      <p className="text-sm">{t.description}</p>
      <dl className="mt-1 grid gap-0.5 text-xs text-muted-foreground">
        {t.args.map((a) => (
          <div key={a.name}>
            <dt className="inline font-mono text-foreground">{a.name}</dt>{" "}
            <dd className="inline">
              {a.type}
              {a.default !== null && ` = ${a.default}`} {a.description}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  ))
}

/** What this node did in the run that is shown: each time it ran, and why it failed. */
function InRun(props: {
  agent: Agent
  steps: Step[]
  run?: string | null
  problem: string
  where: Where | null
}) {
  const { agent, steps, run, problem, where } = props
  const place = where && `${where.file}:${Math.round(where.line)}`
  const several = steps.length > 1
  return (
    <section>
      <h4 className="mb-1 text-xs font-medium text-muted-foreground">
        This run
      </h4>
      <ul className="grid gap-1.5 text-sm">
        {steps.slice(0, 50).map((s, i) => (
          <li key={s.id} className="grid gap-1">
            <span className="flex items-center gap-3">
              {(several || s.about) && (
                <span className="min-w-0 truncate">{s.about ?? i + 1}</span>
              )}
              <State state={s.state} />
              {s.seconds !== undefined && (
                <span className="text-xs text-muted-foreground tabular-nums">
                  {duration(s.seconds)}
                </span>
              )}
            </span>
            <Tries step={s} />
            {run && i >= Math.min(steps.length, 50) - 3 && (
              <StepInOut
                key={`${run} ${s.state}`}
                agent={agent.id}
                run={run}
                step={s.id}
              />
            )}
          </li>
        ))}
        {!steps.length && (
          <li className="text-muted-foreground">It did not run</li>
        )}
      </ul>
      {problem && steps.some((s) => s.state === "failed") && (
        <p className="mt-2 rounded-md bg-bad-wash p-2 text-sm wrap-anywhere text-destructive">
          {problem}{" "}
          {place && (
            <a
              className="underline underline-offset-3"
              href={linkTo(agent.id, "code", place)}
            >
              {place}
            </a>
          )}
        </p>
      )}
    </section>
  )
}

/** The nodes of a graph inside the graph, with what each did. */
function Inner(props: { node: GraphNode; path: string; steps: Step[] }) {
  const { node, path, steps } = props
  const inner = (node.graph?.nodes ?? []).filter(
    (n) => n.kind !== "start" && n.kind !== "end"
  )
  if (!inner.length) return null
  return (
    <section>
      <h4 className="mb-1 text-xs font-medium text-muted-foreground">
        Its steps
      </h4>
      <ul className="grid gap-1 text-sm">
        {inner.map((n) => {
          const ran = steps.filter((s) => s.path === `${path}:${n.id}`)
          return (
            <li key={n.id} className="flex items-center gap-3">
              {n.title ?? n.id}
              {ran.length > 0 && <State state={ran.at(-1)!.state} />}
              {ran.length > 1 && (
                <span className="text-xs text-muted-foreground">
                  × {ran.length}
                </span>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

export function NodeDetails(props: {
  agent: Agent
  node: GraphNode
  crew?: Crew
  path: string
  steps: Step[] // of the run that is shown
  run?: string | null // that run, or its task
  problem: string
  where: Where | null
  actions: EditAction[]
  onAction: (action: string) => void
  ways: Line[] // out of a router
  onAsk?: () => void // a coding agent, about this node
  pausing?: { before: boolean; after: boolean } // whether runs wait there; without it they cannot
  onPause: (when: "before" | "after") => void
  shared: SharedField[] // of the state
  canTry: boolean // it can run alone
  nameOf: (node: string) => string
  onClose: () => void
}) {
  const { node, crew, path, steps, where } = props
  const [trying, setTrying] = useState(false)
  const panel = useRef<HTMLElement>(null)
  // Whoever opened it with the keyboard goes on from here; Escape leads back.
  useEffect(() => panel.current?.focus({ preventScroll: true }), [])
  const lines = node.source?.replace(/\n$/, "").split("\n").length ?? 0
  const mark =
    where && where.file === node.file && node.line !== undefined
      ? where.line >= node.line && where.line < node.line + lines
        ? where.line
        : undefined
      : undefined
  const at = Number(node.id.split("-")[1])
  const member = node.kind === "person" ? crew?.members[at] : undefined
  const task = node.kind === "task" ? crew?.tasks[at] : undefined
  const place = node.file ? `${node.file}:${node.line}` : ""
  const [first] = props.actions.filter((a) => !a.id.startsWith("remove"))
  const others: MenuItem[] = props.actions
    .filter((a) => a !== first)
    // Drawing a line only adds one; Connections has them all.
    .filter((a, _, all) => a.id !== "connect" || !all.some(isLines))
    .map((a) => ({
      id: a.id,
      label: a.label,
      icon: a.id.startsWith("remove")
        ? Trash2Icon
        : a.id === "connect" || isLines(a)
          ? SplineIcon
          : a.id === "copy"
            ? CopyIcon
            : PencilIcon,
      onPick: () => props.onAction(a.id),
    }))
  if (props.onAsk)
    others.unshift({
      id: "ask",
      label: "Ask a coding agent",
      icon: SparklesIcon,
      onPick: props.onAsk,
    })
  const touched = (how: "reads" | "writes") =>
    props.shared.filter((f) => f[how].includes(path)).map((f) => f.name)
  const own = steps.filter((s) => s.path === path)
  return (
    <aside
      ref={panel}
      tabIndex={-1}
      aria-label={`Details of ${node.title ?? node.id}`}
      className="from-right flex w-[min(24rem,42%)] shrink-0 flex-col border-l bg-card outline-none max-[860px]:absolute max-[860px]:inset-0 max-[860px]:z-10 max-[860px]:w-full"
    >
      <header className="flex items-start gap-2 border-b p-3">
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold wrap-break-word">
            {node.title ?? node.id}
          </h3>
          <p className="text-xs text-muted-foreground">
            {node.chooses ? "Router" : (KINDS[node.kind] ?? node.kind)}
            {node.kind === "agent" && node.sub && ` on ${node.sub}`}
            {place && " in "}
            {place && (
              <a
                className="text-primary hover:underline"
                href={linkTo(props.agent.id, "code", place)}
              >
                {place}
              </a>
            )}
          </p>
        </div>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Close details"
          onClick={props.onClose}
        >
          <XIcon />
        </Button>
      </header>
      {(props.actions.length > 0 ||
        props.onAsk ||
        props.pausing ||
        props.canTry) && (
        <div className="flex flex-wrap items-center gap-1.5 border-b px-3 py-2">
          {first && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => props.onAction(first.id)}
            >
              <PencilIcon /> {first.label}
            </Button>
          )}
          {props.canTry && (
            <Button
              size="sm"
              variant={trying ? "secondary" : "outline"}
              aria-expanded={trying}
              title="Run only this node"
              onClick={() => setTrying(!trying)}
            >
              <PlayIcon /> Try
            </Button>
          )}
          {props.pausing && (
            <Menu
              button={
                <Button
                  size="icon-sm"
                  aria-label="Pause"
                  variant={
                    props.pausing.before || props.pausing.after
                      ? "secondary"
                      : "outline"
                  }
                  title="Pause here, to look at the state and change it"
                />
              }
              className="w-44"
              items={(["before", "after"] as const).map((when) => ({
                id: when,
                label: `Pause ${when}`,
                icon: props.pausing![when] ? CheckIcon : PauseIcon,
                isOn: props.pausing![when],
                onPick: () => props.onPause(when),
              }))}
            >
              <PauseIcon />
            </Menu>
          )}
          {others.length > 0 && (
            <Menu
              button={
                <Button
                  size="icon-sm"
                  variant="ghost"
                  aria-label="More for this node"
                  title="More"
                />
              }
              items={others}
            >
              <EllipsisIcon />
            </Menu>
          )}
        </div>
      )}
      <div className="grid min-h-0 grid-cols-[minmax(0,1fr)] content-start gap-4 overflow-y-auto p-3">
        {trying && (
          <TryNode
            agent={props.agent}
            node={path}
            takes={node.takes ?? []}
            reads={touched("reads")}
            shown={
              props.run && own.length
                ? { run: props.run, step: own.at(-1)!.id }
                : null
            }
            nameOf={props.nameOf}
            onClose={() => setTrying(false)}
          />
        )}
        {steps.length > 0 &&
          !member &&
          (node.kind !== "router" || own.length > 0) && (
            <InRun
              agent={props.agent}
              steps={own}
              run={props.run}
              problem={props.problem}
              where={where}
            />
          )}
        <Text label="What it is for" text={node.about} />
        {props.ways.length > 0 && (
          <section>
            <h4 className="mb-1 text-xs font-medium text-muted-foreground">
              Goes to
            </h4>
            <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm">
              {props.ways.map((l) => (
                <div key={l.id} className="col-span-2 grid grid-cols-subgrid">
                  <dt className="font-mono text-xs leading-5">
                    {l.label?.text ?? props.nameOf(l.to)}
                  </dt>
                  <dd className="text-muted-foreground">
                    {l.label && `→ ${props.nameOf(l.to)}`}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        )}
        <Text label="Reads from the state" text={touched("reads").join(", ")} />
        <Text label="Writes to the state" text={touched("writes").join(", ")} />
        <Inner node={node} path={path} steps={steps} />
        {member && (
          <>
            <Text label="Goal" text={member.goal} />
            <Text label="Backstory" text={member.backstory} />
            <Text label="Model" text={member.model} />
            <Tools tools={member.tools} />
          </>
        )}
        {task && (
          <>
            <Text label="Description" text={task.description} />
            <Text label="Expected output" text={task.expected_output} />
            <Text
              label="Done by"
              text={
                (task.agent !== null && crew?.members[task.agent]?.role) ||
                `chosen by the ${crew?.process} process`
              }
            />
            <Text
              label="Gets the results of"
              text={task.context.map((c) => `Task ${c + 1}`).join(", ")}
            />
            <Tools tools={task.tools} />
          </>
        )}
        {node.prompts?.map((p, i) => (
          <Text
            key={i}
            label={node.kind === "agent" ? p.name : `Prompt ${p.name}`}
            text={p.text}
          />
        ))}
        {node.kind === "tools" && <Tools tools={node.tools ?? []} />}
        {node.source && (
          <section>
            <h4 className="mb-1 text-xs font-medium text-muted-foreground">
              Source
            </h4>
            <Listing
              text={node.source}
              path={node.file ?? ""}
              line={node.line}
              mark={mark}
            />
          </section>
        )}
        <Text label="From" text={node.from} />
      </div>
    </aside>
  )
}
