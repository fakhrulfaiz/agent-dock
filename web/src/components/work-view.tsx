// For agents without a graph: what they did in this conversation, the latest first.
import { State } from "@/components/state"
import { ChangedFiles, Plan, Steps } from "@/components/steps"
import { wholeTurns } from "@/lib/chat"
import { dock } from "@/lib/dock"
import { linkTo } from "@/lib/route"
import { lineOf } from "@/lib/objects"
import type { Agent, PlanEntry, Step } from "@/lib/types"
import { useWatched } from "@/lib/watched"

export function WorkView({ agent }: { agent: Agent }) {
  const { runs } = useWatched(dock)
  const chat = useWatched(dock.chat(agent.id))
  const others = runs.filter(
    (r) => r.agent === agent.id && r.task !== chat.task
  )
  const own = runs.find((r) => r.task === chat.task)
  const real = (steps: Step[]) => steps.filter((s) => s.path !== "plan")
  const turns = wholeTurns(chat.turns)
  const all: {
    id: string
    said: string
    state: string
    steps: Step[]
    plan?: PlanEntry[] | null
  }[] = [
    ...turns.map((t, i) =>
      own && i === turns.length - 1 ? { ...t, state: dock.paceOf(own) } : t
    ),
    ...others.map((r) => ({
      id: r.task,
      said: `${lineOf(r.message) || "(empty)"} (from another client)`,
      state: dock.paceOf(r),
      steps: r.steps,
    })),
  ]
  if (!all.length)
    return (
      <p className="p-4 text-sm text-muted-foreground">
        Nothing in this conversation yet. Earlier work is under{" "}
        <a
          className="text-primary underline underline-offset-3"
          href={linkTo(agent.id, "runs")}
        >
          Runs
        </a>
      </p>
    )
  return (
    <div className="grid h-full content-start gap-6 overflow-y-auto p-4">
      <ChangedFiles steps={all.flatMap((t) => real(t.steps))} />
      {all.reverse().map((t) => (
        <section key={t.id} className="from-below grid gap-2">
          <div className="flex items-baseline gap-3">
            <h3 className="min-w-0 text-sm font-semibold wrap-break-word">
              {lineOf(t.said)}
            </h3>
            <State state={t.state} />
            {t.steps.some((s) => s.state === "refused") && (
              <span className="text-xs whitespace-nowrap text-muted-foreground">
                {t.steps.filter((s) => s.state === "refused").length} refused
              </span>
            )}
          </div>
          {t.plan && t.plan.length > 0 && <Plan entries={t.plan} />}
          {real(t.steps).length ? (
            <Steps steps={real(t.steps)} />
          ) : (
            <p className="text-sm text-muted-foreground">
              {t.state === "running" ? "No steps yet" : "No steps"}
            </p>
          )}
        </section>
      ))}
    </div>
  )
}
