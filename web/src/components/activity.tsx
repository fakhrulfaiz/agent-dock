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
import { go, linkTo } from "@/lib/route"
import type { Where } from "@/lib/types"
import { useWatched } from "@/lib/watched"

type Wrong = {
  time: number
  agent: string
  message: string
  where: Where | null
  run: string | null
}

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
  const { runs, questions, tick } = useWatched(dock)
  const [errors, setErrors] = useState<Wrong[]>([])
  const [problem, setProblem] = useState("")
  const now = useNow(runs.length + questions.length > 0)
  const stop = async (agent: string, task: string) => {
    try {
      await cancelTask(agent, task)
      setProblem("")
    } catch (error) {
      setProblem(messageOf(error))
    }
    await dock.refresh()
  }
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
      <div className="grid gap-4 p-6">
        <h2 className="text-xl font-semibold tracking-tight">Activity</h2>
        {questions.length > 0 && (
          <section className="overflow-hidden rounded-xl border">
            <h3 className="border-b px-4 py-3 text-sm font-semibold">
              Waiting for you
            </h3>
            <Table>
              <Heads names={["Agent", "Message", "Question", "Time", ""]} />
              <TableBody>
                {questions.map((q) => {
                  const chat = dock.chat(q.agent)
                  const name = dock.agent(q.agent)?.name ?? q.agent
                  return (
                    <TableRow key={q.task}>
                      <TableCell>
                        <Who id={q.agent} />
                      </TableCell>
                      <TableCell
                        className="max-w-40 truncate"
                        title={q.message}
                      >
                        {q.message}
                      </TableCell>
                      <TableCell className="w-full min-w-40 wrap-anywhere whitespace-normal">
                        {q.question.split("\n\n")[0].replaceAll("\n", " ")}
                      </TableCell>
                      <TableCell className="tabular-nums">
                        {duration(Math.max(0, now - q.started))}
                      </TableCell>
                      <TableCell className="flex gap-2">
                        <Button
                          size="sm"
                          aria-label={`Answer ${name}`}
                          disabled={chat.busy && chat.context !== q.context}
                          title={
                            chat.busy && chat.context !== q.context
                              ? "Stop the message in its chat first"
                              : undefined
                          }
                          onClick={() => {
                            if (chat.context !== q.context)
                              dock.resume(q.agent, q.context)
                            else dock.showChat(true)
                            go(linkTo(q.agent))
                          }}
                        >
                          Answer
                        </Button>
                        <Button
                          variant="destructive"
                          size="sm"
                          aria-label={`Stop ${name}`}
                          onClick={() => void stop(q.agent, q.task)}
                        >
                          Stop
                        </Button>
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </section>
        )}
        <section className="overflow-hidden rounded-xl border">
          <h3 className="border-b px-4 py-3 text-sm font-semibold">Running</h3>
          <Table>
            <Heads names={["Agent", "Message", "State", "Step", "Time", ""]} />
            <TableBody>
              {runs.map((r) => (
                <TableRow key={r.task}>
                  <TableCell>
                    <Who id={r.agent} />
                  </TableCell>
                  <TableCell
                    className="w-full max-w-0 min-w-40 truncate"
                    title={r.message}
                  >
                    {r.message}
                  </TableCell>
                  <TableCell>
                    <State state={dock.paceOf(r)} />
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
                        onClick={() => void stop(r.agent, r.task)}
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
        <section className="overflow-hidden rounded-xl border">
          <h3 className="border-b px-4 py-3 text-sm font-semibold">Errors</h3>
          <Table>
            <Heads names={["Time", "Agent", "Error", ""]} />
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
                    {e.message}{" "}
                    {e.where && (
                      <a
                        className="text-primary hover:underline"
                        href={linkTo(
                          e.agent,
                          "code",
                          `${e.where.file}:${Math.round(e.where.line)}`
                        )}
                      >
                        {e.where.file}:{Math.round(e.where.line)}
                      </a>
                    )}
                  </TableCell>
                  <TableCell className="align-top">
                    {e.run && (
                      <a
                        className="text-primary hover:underline"
                        href={linkTo(e.agent, "runs", e.run)}
                      >
                        See the run
                      </a>
                    )}
                  </TableCell>
                </TableRow>
              ))}
              {!errors.length && (
                <Nothing
                  words="No errors since the service started"
                  width={4}
                />
              )}
            </TableBody>
          </Table>
        </section>
      </div>
    </div>
  )
}
