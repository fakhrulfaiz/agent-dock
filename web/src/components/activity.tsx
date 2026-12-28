// Everything that runs, for all agents, and what went wrong.
import { SquareIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Problem, Quiet } from "@/components/form"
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
import { clock, duration, tokens, useNow } from "@/lib/format"
import { go, linkTo } from "@/lib/route"
import { lineOf } from "@/lib/objects"
import type { RecentRun, Where } from "@/lib/types"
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

export function Activity() {
  const { runs, questions, tick } = useWatched(dock)
  const [errors, setErrors] = useState<Wrong[]>([])
  const [recent, setRecent] = useState<RecentRun[] | null>(null)
  const [failed, setFailed] = useState(false) // only those that failed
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
    get<{ runs: RecentRun[] }>("/recent").then(
      (found) => current && setRecent(found.runs),
      () => {}
    )
    return () => {
      current = false
    }
  }, [tick])
  const ended = recent?.filter((r) => r.status !== "running")
  const shown = ended?.filter((r) => !failed || r.status === "failed")
  // Those of a run are with the run.
  const others = errors.filter((e) => !e.run)
  return (
    <div className="h-full overflow-y-auto">
      <div className="grid gap-4 p-6">
        <div>
          <h2 className="text-xl font-semibold tracking-tight">Activity</h2>
          <p className="text-sm text-muted-foreground">
            {runs.length
              ? "What your agents do now, and what they did last."
              : "Nothing is running now. This is what your agents did last."}
          </p>
        </div>
        {questions.length > 0 && (
          <section className="overflow-hidden rounded-xl bg-well">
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
                        title={lineOf(q.message)}
                      >
                        {lineOf(q.message)}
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
                          title="Stop"
                          variant="destructive"
                          size="icon-sm"
                          aria-label={`Stop ${name}`}
                          onClick={() => void stop(q.agent, q.task)}
                        >
                          <SquareIcon />
                        </Button>
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </section>
        )}
        <Problem>{problem}</Problem>
        {runs.length > 0 && (
          <section className="overflow-hidden rounded-xl bg-well">
            <h3 className="border-b px-4 py-3 text-sm font-semibold">
              Running
            </h3>
            <Table>
              <Heads
                names={["Agent", "Message", "State", "Step", "Time", ""]}
              />
              <TableBody>
                {runs.map((r) => (
                  <TableRow key={r.task}>
                    <TableCell>
                      <Who id={r.agent} />
                    </TableCell>
                    <TableCell
                      className="w-full max-w-0 min-w-40 truncate"
                      title={lineOf(r.message)}
                    >
                      {lineOf(r.message)}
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
                          title="Stop"
                          variant="destructive"
                          size="icon-sm"
                          aria-label={`Stop ${dock.agent(r.agent)?.name ?? r.agent}`}
                          onClick={() => void stop(r.agent, r.task)}
                        >
                          <SquareIcon />
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </section>
        )}
        <section className="overflow-hidden rounded-xl bg-well">
          <div className="flex items-center gap-1 border-b px-4 py-2">
            <h3 className="flex-1 text-sm font-semibold">Recent messages</h3>
            {(
              [
                [false, "All"],
                [true, "Failed"],
              ] as const
            ).map(([only, label]) => (
              <Button
                key={label}
                size="xs"
                variant={only === failed ? "secondary" : "ghost"}
                aria-pressed={only === failed}
                onClick={() => setFailed(only)}
              >
                {label}
              </Button>
            ))}
          </div>
          {shown?.length ? (
            <Table>
              <Heads
                names={["Time", "Agent", "Message", "Result", "Took", "Tokens"]}
              />
              <TableBody>
                {shown.map((r) => (
                  <TableRow
                    key={r.id}
                    className="cursor-pointer"
                    onClick={() => go(linkTo(r.agent, "runs", r.id))}
                  >
                    <TableCell className="align-top tabular-nums">
                      {clock(r.started)}
                    </TableCell>
                    <TableCell className="align-top">
                      {dock.agent(r.agent)?.name ?? r.agent}
                    </TableCell>
                    <TableCell className="w-full max-w-0 min-w-48">
                      <a
                        href={linkTo(r.agent, "runs", r.id)}
                        title={lineOf(r.message)}
                        className="block truncate hover:underline"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {lineOf(r.message).trim() || "(empty)"}
                      </a>
                      {r.status === "failed" && r.output && (
                        <span
                          className="block truncate text-xs text-destructive"
                          title={r.output}
                        >
                          {r.output}
                        </span>
                      )}
                    </TableCell>
                    <TableCell className="align-top">
                      <State state={r.status} />
                    </TableCell>
                    <TableCell className="align-top tabular-nums">
                      {r.ended ? duration(r.ended - r.started) : "–"}
                    </TableCell>
                    <TableCell className="align-top tabular-nums">
                      {r.usage ? tokens(r.usage).replace(" tokens", "") : "–"}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : (
            <Quiet>
              {!shown
                ? "Loading…"
                : failed && ended?.length
                  ? "None of the recent messages failed"
                  : "No messages yet. Open an agent and write to it."}
            </Quiet>
          )}
        </section>
        {others.length > 0 && (
          <section className="overflow-hidden rounded-xl bg-well">
            <h3 className="border-b px-4 py-3 text-sm font-semibold">
              Other errors
            </h3>
            <Table>
              <Heads names={["Time", "Agent", "Error"]} />
              <TableBody>
                {others.map((e, i) => (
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
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </section>
        )}
      </div>
    </div>
  )
}
