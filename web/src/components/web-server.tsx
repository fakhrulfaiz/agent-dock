import { ExternalLinkIcon, PlayIcon, SquareIcon } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Card, Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { filePath, get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"

type State = {
  command: string | null // what agent.yaml says
  suggested: string | null
  port_variable: string
  state: "stopped" | "starting" | "running" | "ended"
  port: number | null
  problem: string
  log: string[]
}

const WORDS = {
  stopped: "Stopped",
  starting: "Starting…",
  running: "Running",
  ended: "Stopped",
}
/** A link to 127.0.0.1 works only where Agent dock runs, not from another device through a proxy. */
const HERE = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname)

/** The web server of an agent: its command, Start and Stop, the port and the last lines of its log. */
export function WebServer({ id, version }: { id: string; version: string }) {
  const [found, setFound] = useState<State | null>(null)
  const [typed, setTyped] = useState<string | null>(null)
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  const load = useCallback(
    () =>
      get<State>(of(id, "/server")).then(setFound, (error) =>
        setProblem(messageOf(error))
      ),
    [id]
  )
  useEffect(() => {
    void load()
  }, [load, version])
  const goes = found?.state === "starting" || found?.state === "running"
  useEffect(() => {
    if (!goes) return
    const timer = setInterval(() => !document.hidden && void load(), 1000)
    return () => clearInterval(timer)
  }, [goes, load])
  if (!found) return problem ? <Problem>{problem}</Problem> : null
  const command = typed ?? found.command ?? found.suggested ?? ""
  const save = async () => {
    if (command.trim() === (found.command ?? "")) return
    const { version } = await get<{ version: string }>(
      filePath(id, "agent.yaml")
    )
    await send("PUT", of(id, "/settings"), {
      version,
      values: {
        serve: command.trim()
          ? { command: command.trim(), port_variable: found.port_variable }
          : {},
      },
    })
    await dock.refresh()
  }
  const act = async (todo: () => Promise<unknown>) => {
    setBusy(true)
    setProblem("")
    try {
      await todo()
    } catch (error) {
      setProblem(messageOf(error))
    }
    await load()
    setTyped(null)
    setBusy(false)
  }
  return (
    <Card title="Server" folds={!found.command && !goes}>
      <Problem>{problem || found.problem}</Problem>
      <form
        autoComplete="off"
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          void act(async () => {
            await save()
            if (command.trim()) await send("POST", of(id, "/server"), {})
          })
        }}
      >
        <Input
          aria-label="Command that starts the server"
          title="{port} becomes the port. It also gets the port as PORT"
          placeholder="python app.py"
          className="min-w-0 flex-1 basis-60 font-mono text-xs"
          value={command}
          disabled={!dock.canEdit || goes}
          onChange={(e) => setTyped(e.target.value)}
        />
        {dock.canEdit &&
          (goes ? (
            <Button
              variant="outline"
              disabled={busy}
              onClick={() =>
                void act(() => send("DELETE", of(id, "/server"), {}))
              }
            >
              <SquareIcon /> Stop
            </Button>
          ) : (
            <Button type="submit" disabled={busy || !command.trim()}>
              <PlayIcon /> Start
            </Button>
          ))}
        {dock.canEdit && !goes && typed !== null && (
          <Button
            variant="ghost"
            disabled={busy}
            onClick={() => void act(save)}
          >
            Save
          </Button>
        )}
      </form>
      <p role="status" className="flex flex-wrap items-center gap-x-3 text-sm">
        {found.state !== "stopped" && (
          <span className="font-medium">{WORDS[found.state]}</span>
        )}
        {goes && (
          <span className="text-muted-foreground">
            Port {found.port}
            {!HERE && " on the computer where Agent dock runs"}
          </span>
        )}
        {found.state === "running" && HERE && (
          <a
            className="flex items-center gap-1 underline underline-offset-3"
            href={`http://127.0.0.1:${found.port}/`}
            target="_blank"
            rel="noreferrer"
          >
            Open <ExternalLinkIcon aria-hidden className="size-3.5" />
          </a>
        )}
      </p>
      {found.log.length > 0 && (
        <pre
          tabIndex={0}
          aria-label="Log of the server"
          className="max-h-60 overflow-auto rounded-md bg-muted p-2 text-xs wrap-anywhere whitespace-pre-wrap"
        >
          {found.log.slice(-40).join("\n")}
        </pre>
      )}
    </Card>
  )
}
