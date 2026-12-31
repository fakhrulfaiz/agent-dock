// How an agent gets out of here: an image that runs anywhere, and the addresses it has there.
import { XIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Line } from "@/components/copy-line"
import { Card, Quiet } from "@/components/form"
import { Button } from "@/components/ui/button"
import { get, messageOf, of } from "@/lib/api"
import { go, linkTo } from "@/lib/route"
import type { Agent } from "@/lib/types"

type Plan = { export: string | null } & (
  | { problem: string }
  | {
      problem: null
      keys: string[]
      left_out: string[]
      more_left_out: number
      with: string[]
      own_accounts: string[]
      build: string
      start: string
      address: string
      together?: {
        keys: string[]
        needs: string[]
        compose: string
        env: string
        start: string
      }
    }
)

const WAYS = [
  ["AG-UI", "/ag-ui", "A chat on a web page"],
  ["A2A", "/a2a", "Other agents and programs"],
  ["JSON", "/invoke", "Your own app, with one request"],
]

export function Publish({ agent }: { agent: Agent }) {
  const { id, name, version } = agent
  const [plan, setPlan] = useState<Plan | null>(null)
  const [problem, setProblem] = useState("")
  const [own, setOwn] = useState(false) // a database that is there already
  useEffect(() => {
    let current = true
    get<Plan>(of(id, "/publish")).then(
      (found) => {
        if (!current) return
        setPlan(found)
        setProblem("")
      },
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [id, version])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return
      const target = e.target as HTMLElement | null
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      )
        return
      go(linkTo(id))
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [id])
  if (!plan) return <Quiet>{problem || "Loading…"}</Quiet>
  const together = plan.problem === null && !own ? plan.together : undefined
  const keys = plan.problem === null ? (together ?? plan).keys : []
  return (
    <div className="h-full overflow-y-auto">
      <div className="grid max-w-3xl gap-4 p-4">
        <div className="flex items-center gap-2">
          <h2 className="flex-1 text-base font-semibold">Publish {name}</h2>
          <Button
            variant="ghost"
            size="icon-sm"
            title="Close"
            aria-label="Close"
            render={<a href={linkTo(id)} />}
            nativeButton={false}
          >
            <XIcon />
          </Button>
        </div>
        {plan.problem !== null ? (
          <p className="rounded-lg bg-warn-wash px-3 py-2 text-sm text-warn">
            {plan.problem}
          </p>
        ) : (
          <>
            <Card
              title="1. Make the image"
              note="Run in the agent-dock folder. Needs Docker."
            >
              <Line text={plan.build} />
              {plan.with.length > 0 && (
                <p className="text-sm">
                  Comes along, because {name} asks it: {plan.with.join(", ")}
                </p>
              )}
              {plan.left_out.length > 0 && (
                <p className="text-sm wrap-anywhere">
                  Stays out, as it may hold keys, is a link, or is too large:{" "}
                  {plan.left_out.join(", ")}
                  {plan.more_left_out > 0 && ` and ${plan.more_left_out} more`}
                </p>
              )}
              {plan.own_accounts.length > 0 && (
                <p className="text-sm text-warn">
                  The sign-in of {plan.own_accounts.join(", ")} stays on this
                  computer. Give it a key in Settings first.
                </p>
              )}
            </Card>
            <Card
              title="2. Start it"
              note={
                keys.length
                  ? `${together ? "Fill in" : "Set"} ${keys.join(", ")} ${together ? "in .env" : "in that terminal first"}. Saved keys do not come along.`
                  : undefined
              }
            >
              {plan.together && (
                <div
                  role="group"
                  aria-label="Database"
                  className="flex w-fit gap-1 rounded-lg bg-field p-1"
                >
                  {[
                    [false, `With ${plan.together.needs.join(", ")}`],
                    [true, "I have my own"],
                  ].map(([value, label]) => (
                    <Button
                      key={String(label)}
                      size="sm"
                      variant={own === value ? "outline" : "ghost"}
                      aria-pressed={own === value}
                      onClick={() => setOwn(value as boolean)}
                    >
                      {label}
                    </Button>
                  ))}
                </div>
              )}
              {together ? (
                <>
                  <p className="text-sm">Save as compose.yaml</p>
                  <Line text={together.compose} />
                  <p className="text-sm">
                    Make .env beside it, once. It has the passwords
                  </p>
                  <Line text={together.env} />
                  <Line text={together.start} />
                </>
              ) : (
                <Line text={plan.start} />
              )}
            </Card>
            <Card
              title="3. Use it"
              note="Header: Authorization: Bearer DOCK_TOKEN"
            >
              {WAYS.map(([way, path, use]) => (
                <div key={way} className="grid gap-1">
                  <p className="text-xs">
                    <span className="font-medium">{way}</span>{" "}
                    <span className="text-muted-foreground">{use}</span>
                  </p>
                  <Line text={plan.address + path} />
                </div>
              ))}
              <p className="text-sm text-warn">
                DOCK_TOKEN opens every agent. Never put it in a web page.
              </p>
            </Card>
          </>
        )}
        {plan.export && (
          <Card
            title="Or only the code, for LangGraph's own server"
            note="Without AG-UI and A2A"
          >
            <Line text={plan.export} />
          </Card>
        )}
      </div>
    </div>
  )
}
