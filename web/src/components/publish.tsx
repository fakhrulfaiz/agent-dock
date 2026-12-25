// How an agent gets out of here: an image that runs anywhere, and the addresses it has there.
import { XIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Line } from "@/components/copy-line"
import { Card, Quiet } from "@/components/form"
import { Button } from "@/components/ui/button"
import { get, messageOf, of } from "@/lib/api"
import { linkTo } from "@/lib/route"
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
  if (!plan) return <Quiet>{problem || "Loading…"}</Quiet>
  return (
    <div className="h-full overflow-y-auto">
      <div className="grid max-w-3xl gap-4 p-4">
        <div className="flex items-center gap-2">
          <h3 className="flex-1 text-base font-semibold">Publish {name}</h3>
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
              note="In the agent-dock folder, on a computer with Docker. The first time takes some minutes."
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
                plan.keys.length
                  ? `Set ${plan.keys.join(", ")} in that terminal first. The keys you saved here do not come along.`
                  : undefined
              }
            >
              <Line text={plan.start} />
            </Card>
            <Card
              title="3. Use it"
              note="With the header Authorization: Bearer and DOCK_TOKEN. On a server, put its own address in front."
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
                DOCK_TOKEN opens every agent in the image. Keep it on your
                server, not in a web page.
              </p>
            </Card>
          </>
        )}
        {plan.export && (
          <Card
            title="Or only the code, for LangGraph's own server"
            note="Without agent-dock, so AG-UI and A2A from here do not come along."
          >
            <Line text={plan.export} />
          </Card>
        )}
      </div>
    </div>
  )
}
