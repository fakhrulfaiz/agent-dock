// Everything that runs, for all agents, and what went wrong.
import { useEffect, useState } from "react"

import { Problem } from "@/components/form"
import { State } from "@/components/state"
import { Button } from "@/components/ui/button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { cancelTask, get, messageOf } from "@/lib/api"
import { dock } from "@/lib/dock"
import { clock, duration, useNow } from "@/lib/format"
import { linkTo } from "@/lib/route"
import { useWatched } from "@/lib/watched"

type Wrong = { time: number; agent: string; message: string }

function Who({ id }: { id: string }) {
  const agent = dock.agent(id)
  if (!agent) return id
  return (
    <a href={linkTo(id)} className="text-primary hover:underline">
      {agent.name}
    </a>
  )
}

const Heads = ({ names }: { names: string[] }) => (
  <TableHeader>
    <TableRow>
      {names.map((name) => (
        <TableHead key={name}>{name}</TableHead>
      ))}
    </TableRow>
  </TableHeader>
)

const Nothing = ({ words, width }: { words: string; width: number }) => (
  <TableRow>
    <TableCell colSpan={width} className="text-muted-foreground">
      {words}
    </TableCell>
  </TableRow>
)

export function Activity() {
  const { runs, tick } = useWatched(dock)
  const [errors, setErrors] = useState<Wrong[]>([])
  const [problem, setProblem] = useState("")
  const now = useNow(runs.length > 0)
  useEffect(() => {
    let current = true
    get<{ errors: Wrong[] }>("/errors").then(
      (found) => current && setErrors(found.errors),
      () => {} // the page already says that the service does not answer
    )
    return () => {
      current = false
    }
  }, [tick])
  return (
    <div className="h-full overflow-y-auto">
      <div className="grid gap-6 p-4">
        <h2 className="text-lg font-semibold">Activity</h2>
        <section>
          <h3 className="mb-2 text-sm font-semibold">Running</h3>
          <Table>
            <Heads names={["Agent", "Message", "State", "Step", "Time", ""]} />
            <TableBody>
              {runs.map((r) => (
                <TableRow key={r.task}>
                  <TableCell>
                    <Who id={r.agent} />
                  </TableCell>
                  <TableCell className="w-full max-w-0 min-w-40 truncate">
                    {r.message}
                  </TableCell>
                  <TableCell>
                    <State state={r.state === "waiting" ? "queued" : r.state} />
                  </TableCell>
                  <TableCell>{r.step ?? "–"}</TableCell>
                  <TableCell className="tabular-nums">
                    {duration(Math.max(0, now - r.started))}
                  </TableCell>
                  <TableCell>
                    {r.state !== "stopping" && (
                      <Button
                        variant="destructive"
                        size="sm"
                        aria-label={`Stop ${dock.agent(r.agent)?.name ?? r.agent}`}
                        onClick={async () => {
                          try {
                            await cancelTask(r.agent, r.task)
                            setProblem("")
                          } catch (error) {
                            setProblem(messageOf(error))
                          }
                          await dock.refresh()
                        }}
                      >
                        Stop
                      </Button>
                    )}
                  </TableCell>
                </TableRow>
              ))}
              {!runs.length && <Nothing words="Nothing is running" width={6} />}
            </TableBody>
          </Table>
          <Problem>{problem}</Problem>
        </section>
        <section>
          <h3 className="mb-2 text-sm font-semibold">Errors</h3>
          <Table>
            <Heads names={["Time", "Agent", "Error"]} />
            <TableBody>
              {errors.map((e, i) => (
                <TableRow key={i}>
                  <TableCell className="align-top tabular-nums">
                    {clock(e.time)}
                  </TableCell>
                  <TableCell className="align-top">
                    <Who id={e.agent} />
                  </TableCell>
                  <TableCell className="w-full min-w-60 wrap-anywhere whitespace-normal">
                    {e.message}
                  </TableCell>
                </TableRow>
              ))}
              {!errors.length && <Nothing words="No errors" width={3} />}
            </TableBody>
          </Table>
        </section>
      </div>
    </div>
  )
}
