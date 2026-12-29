import { PlayIcon, SquareIcon, Trash2Icon } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Card, Problem } from "@/components/form"
import { NeedPages, type NeedPage } from "@/components/need-pages"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { cn } from "@/lib/utils"

type Going = {
  state: "stopped" | "starting" | "running" | "asleep" | "ended"
  problem: string
  log: string[]
}
type Found = { name: string; title: string; image: string; gives: string[] }
type Needs = {
  needs: (Found & Going & { on: boolean })[]
  docker: boolean
  command: string | null
  setup: Going
  suggested: Found[]
  suggested_setup: string | null
  pages: NeedPage[]
  others: string[] // of its compose file, which nobody here knows
}

const WORDS = {
  stopped: "Stopped",
  starting: "Starting…",
  running: "Running",
  asleep: "Asleep",
  ended: "Failed",
}

/** What runs beside an agent, such as its database. A person starts it; it runs in Docker. */
export function Needs(props: { id: string; name: string; version: string }) {
  const { id, name, version } = props
  const [found, setFound] = useState<Needs | null>(null)
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  const [erasing, setErasing] = useState<string | null>(null) // what was typed to confirm
  const load = useCallback(
    () =>
      get<Needs>(of(id, "/needs")).then(setFound, (error) =>
        setProblem(messageOf(error))
      ),
    [id]
  )
  useEffect(() => {
    void load()
  }, [load, version])
  const goes =
    !!found &&
    [found.setup, ...found.needs].some((one) => one.state === "starting")
  useEffect(() => {
    if (!goes) return
    const timer = setInterval(() => !document.hidden && void load(), 1000)
    return () => {
      clearInterval(timer)
      // The agent was loaded without a database, so that may look different now.
      void dock.refresh().then(() => dock.open(id, true))
    }
  }, [goes, load, id])
  if (!found) return <Problem>{problem}</Problem>
  const listed: (Found & Partial<Going>)[] = found.needs.length
    ? found.needs
    : found.suggested
  if (!listed.length && !found.others.length) return null
  const on = found.needs.some((one) => one.on)
  const command = found.command ?? found.suggested_setup
  const act = async (todo: () => Promise<Needs>) => {
    setBusy(true)
    setProblem("")
    try {
      setFound(await todo())
      setErasing(null)
      await dock.refresh()
    } catch (error) {
      setProblem(messageOf(error))
      await load()
    }
    setBusy(false)
  }
  const asleep = found.needs.some((one) => one.state === "asleep")
  const failed = [...found.needs, found.setup].filter(
    (one) => one.state === "ended"
  )
  const log = [...found.needs, found.setup].flatMap((one) =>
    one.state === "starting" || one.state === "ended" ? one.log : []
  )
  return (
    <Card title="Needs">
      <Problem>{problem}</Problem>
      {[...new Set(failed.map((one) => one.problem || "It stopped"))].map(
        (words) => (
          <Problem key={words}>{words}</Problem>
        )
      )}
      {listed.map((one) => (
        <div key={one.name} className="grid gap-1">
          <p className="flex flex-wrap items-baseline gap-x-2 text-sm">
            <span className="font-medium">{one.title}</span>
            <span className="font-mono text-xs break-all text-muted-foreground">
              {one.image}
            </span>
            <span
              role="status"
              className={cn(
                "ml-auto text-xs",
                one.state === "running"
                  ? "text-ok"
                  : one.state === "ended"
                    ? "text-destructive"
                    : "text-muted-foreground"
              )}
            >
              {WORDS[one.state ?? "stopped"]}
            </span>
          </p>
          {one.gives.length > 0 && (
            <p className="text-xs wrap-anywhere text-muted-foreground">
              Fills in {one.gives.join(", ")}
            </p>
          )}
        </div>
      ))}
      <NeedPages id={id} pages={found.pages} />
      {command && (
        <p className="text-xs wrap-anywhere text-muted-foreground">
          Then runs <code className="font-mono">{command}</code>
        </p>
      )}
      {found.others.length > 0 && (
        <p className="text-sm text-warn">
          Ask the coding agent to set up {found.others.join(", ")}
        </p>
      )}
      {!found.docker && listed.length > 0 && (
        <p className="text-sm text-warn">
          Needs Docker, which is not installed
        </p>
      )}
      {log.length > 0 && (
        <pre className="max-h-40 overflow-auto rounded-md bg-field p-2 font-mono text-xs break-all whitespace-pre-wrap">
          {log.join("\n")}
        </pre>
      )}
      {dock.canEdit && listed.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          {(!on || asleep || failed.length > 0) && (
            <Button
              disabled={busy || goes || !found.docker}
              onClick={() => void act(() => send("POST", of(id, "/needs"), {}))}
            >
              <PlayIcon />{" "}
              {failed.length ? "Try again" : asleep ? "Wake" : "Start"}
            </Button>
          )}
          {on && (
            <Button
              variant="outline"
              disabled={busy}
              onClick={() =>
                void act(() => send("DELETE", of(id, "/needs"), {}))
              }
            >
              <SquareIcon /> Stop
            </Button>
          )}
          {found.needs.length > 0 && erasing === null && (
            <Button
              variant="ghost"
              size="icon"
              className="ml-auto"
              title="Delete its data"
              aria-label="Delete its data"
              disabled={busy}
              onClick={() => setErasing("")}
            >
              <Trash2Icon />
            </Button>
          )}
        </div>
      )}
      {erasing !== null && (
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            void act(() =>
              send("POST", of(id, "/needs/erase"), { confirm: erasing })
            )
          }}
        >
          <label htmlFor="erase" className="basis-full text-sm text-warn">
            Deletes everything in it for good. Type {name} to confirm
          </label>
          <Input
            id="erase"
            autoFocus
            autoComplete="off"
            className="min-w-0 flex-1"
            value={erasing}
            onChange={(e) => setErasing(e.target.value)}
          />
          <Button
            type="submit"
            variant="destructive"
            disabled={busy || erasing !== name}
          >
            Delete data
          </Button>
          <Button variant="ghost" onClick={() => setErasing(null)}>
            Cancel
          </Button>
        </form>
      )}
    </Card>
  )
}
