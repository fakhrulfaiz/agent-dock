import {
  DownloadIcon,
  ExternalLinkIcon,
  PlayIcon,
  SquareIcon,
  WrenchIcon,
} from "lucide-react"
import { useCallback, useEffect, useRef, useState } from "react"

import { Line } from "@/components/copy-line"
import { Card, Check, Problem, Quiet } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { filePath, get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { linkTo } from "@/lib/route"

type State = {
  command: string | null // what agent.yaml says
  suggested: string | null
  beside: string | null // the folder of its pages, when they are a program of their own
  port_variable: string
  state: "stopped" | "starting" | "running" | "ended"
  port: number | null
  problem: string
  pages: boolean
  guide: string // where an API without pages describes itself
  address: string | null
  public: boolean
  web_port: number | null
  log: string[]
}

/** `ui/` is a folder with pages, everything else a command. */
const serveOf = (typed: string, port_variable: string) =>
  !typed
    ? {}
    : /^\S+\/$/.test(typed)
      ? { folder: typed.replace(/\/+$/, "") }
      : { command: typed, port_variable }

/** Lets the person in once: the app is on another port, which has no sign-in of its own. */
const enter = async (id: string, path = "") => {
  const { url } = await send<{ url: string }>(
    "POST",
    of(id, "/server/open"),
    {}
  )
  if (!path) return url
  const at = new URL(url)
  at.pathname = at.pathname.replace(/\/$/, "") + path
  return at.href
}

/** What a coding agent is told about it, also when it runs and something is wrong. */
const lookAt = (found: State, command: string) =>
  [
    `Look at the web app of this agent. ${
      found.state !== "running"
        ? `It does not run${found.problem && `: ${found.problem}`}.`
        : found.pages
          ? "It runs."
          : "It runs, but there is no page at its address."
    } Its command is: ${command}. The end of its log:`,
    found.log.slice(-30).join("\n"),
    "Say in a few words what is wrong, if anything, and what is harmless. Repair what is wrong. When its pages are elsewhere, such as in another folder of the repository that this code came from, say where, and how they can be added.",
  ].join("\n")

type Place = { path: string; file: string; line: number }
type Has = { made_with: string; pages: Place[]; api: Place[] }

const FEW = 8

/** Pages or addresses of the API, each a link to its line in the code. */
function Places(props: { id: string; title: string; places: Place[] }) {
  const [all, setAll] = useState(false)
  const { id, title, places } = props
  if (!places.length) return null
  return (
    <div className="grid grid-cols-[4rem_1fr] items-baseline gap-2">
      <span className="text-sm text-muted-foreground">{title}</span>
      <ul className="flex min-w-0 flex-wrap gap-1.5">
        {(all ? places : places.slice(0, FEW)).map((one) => (
          <li key={one.path} className="max-w-full">
            <a
              href={linkTo(id, "code", `${one.file}:${one.line}`)}
              title={`${one.file}, line ${one.line}`}
              className="block rounded-md bg-field px-2 py-0.5 font-mono text-xs break-all hover:text-foreground hover:underline"
            >
              {one.path}
            </a>
          </li>
        ))}
        {places.length > FEW && !all && (
          <li>
            <button
              type="button"
              className="rounded-md px-2 py-0.5 text-xs text-muted-foreground hover:text-foreground"
              onClick={() => setAll(true)}
            >
              {places.length - FEW} more
            </button>
          </li>
        )}
      </ul>
    </div>
  )
}

const WORDS = {
  stopped: "Stopped",
  starting: "Starting…",
  running: "Running",
  ended: "Stopped",
}

/** The app of an agent in the page. It is another origin, so it cannot reach this page or its token. */
export function AppTab({ id, name }: { id: string; name: string }) {
  const [url, setUrl] = useState("")
  const [problem, setProblem] = useState("")
  useEffect(() => {
    let current = true
    enter(id).then(
      (found) => current && setUrl(found),
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [id])
  if (problem)
    return (
      <div className="p-4">
        <Problem>{problem}</Problem>
      </div>
    )
  return url ? (
    <iframe
      title={name}
      src={url}
      sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-modals allow-downloads"
      className="size-full border-0 bg-white"
    />
  ) : (
    <Quiet>Loading…</Quiet>
  )
}

/** After Set up: the way to a web app that the code brings, when agent-dock knows how to start it. */
export function BringsApp({ id }: { id: string }) {
  const [found, setFound] = useState<State | null>(null)
  useEffect(() => {
    get<State>(of(id, "/server")).then(setFound, () => {})
  }, [id])
  if (!found || found.state !== "stopped") return null
  if (!found.command && !found.suggested) return null
  return (
    <p className="border-b px-4 py-2 text-sm">
      It also has a web app.{" "}
      <a
        className="font-medium text-primary underline underline-offset-3"
        href={linkTo(id, "settings", "app")}
      >
        Start it
      </a>
    </p>
  )
}

/** The web app that an agent's code brings: its command, Start and Stop, its address, who may open it, and its log. */
export function WebServer(props: {
  id: string
  version: string
  shown?: boolean // somebody came for it
}) {
  const { id, version, shown } = props
  const card = useRef<HTMLDivElement>(null)
  const [found, setFound] = useState<State | null>(null)
  const [has, setHas] = useState<Has | null>(null)
  const [elsewhere, setElsewhere] = useState<string[]>([])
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
    get<Has>(of(id, "/server/has")).then(setHas, () => setHas(null))
  }, [load, id, version])
  const there = !!found
  const alone = found
    ? !found.beside && !!(found.command || found.suggested)
    : false
  useEffect(() => {
    if (!alone) return
    get<{ folders: string[] }>(of(id, "/server/pages")).then(
      (said) => setElsewhere(said.folders),
      () => setElsewhere([]) // offline, or the repository is gone
    )
  }, [id, alone])
  useEffect(() => {
    if (shown && there) card.current?.scrollIntoView({ block: "start" })
  }, [shown, there])
  const goes = found?.state === "starting" || found?.state === "running"
  const running = found?.state === "running"
  useEffect(() => {
    if (running) void dock.refresh()
  }, [running])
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
    const kept = found.beside
      ? { pages: (await get<{ said: object }>(of(id, "/server/said"))).said }
      : {}
    const serve = serveOf(command.trim(), found.port_variable)
    await send("PUT", of(id, "/settings"), {
      version,
      values: { serve: "command" in serve ? { ...serve, ...kept } : serve },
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
    void dock.refresh() // the App tab comes and goes with it
    setTyped(null)
    setBusy(false)
  }
  return (
    <div ref={card} className="scroll-mt-4">
      <Card title="Web app" folds={!found.command && !found.suggested && !goes}>
        <Problem>{problem || found.problem}</Problem>
        {has?.made_with && (
          <>
            <p className="text-sm">
              {has.made_with}
              <span className="text-muted-foreground">
                {" · "}
                {[has.pages.length && "pages", has.api.length && "API"]
                  .filter(Boolean)
                  .join(" and ") || "nothing found to open"}
              </span>
            </p>
            <Places id={id} title="Pages" places={has.pages} />
            <Places id={id} title="API" places={has.api} />
          </>
        )}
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
        {found.beside && (
          <p className="text-sm text-muted-foreground">
            With the pages in {found.beside}
          </p>
        )}
        {(alone ? elsewhere : []).map((folder) => (
          <div key={folder} className="flex flex-wrap items-center gap-2">
            <p className="text-sm">Its pages are in {folder} on GitHub</p>
            <Button
              variant="outline"
              disabled={busy || goes || !dock.canEdit}
              title={goes ? "Stop the web app first" : undefined}
              onClick={() =>
                void act(() =>
                  send("POST", of(id, "/server/pages"), { folder })
                )
              }
            >
              <DownloadIcon /> Bring them
            </Button>
          </div>
        ))}
        {found.state !== "stopped" && (
          <p role="status" className="text-sm font-medium">
            {WORDS[found.state]}
          </p>
        )}
        {found.state === "running" && (
          <>
            {!found.pages && (
              <p className="text-sm text-muted-foreground">
                Only an API: there is no page at its address
              </p>
            )}
            {found.address ? (
              <div className="flex items-center gap-2">
                <div className="min-w-0 flex-1">
                  <Line text={found.address} />
                </div>
                {(found.pages || found.guide) && (
                  <Button
                    variant="outline"
                    onClick={() => {
                      // Opened at once, or the browser takes it for a pop-up.
                      const page = window.open("", "_blank")
                      void act(async () => {
                        try {
                          const url = await enter(id, found.guide)
                          if (page) {
                            page.opener = null
                            page.location.href = url
                          }
                        } catch (error) {
                          page?.close()
                          throw error
                        }
                      })
                    }}
                  >
                    <ExternalLinkIcon /> {found.pages ? "Open" : "Open its API"}
                  </Button>
                )}
              </div>
            ) : (
              <p className="text-sm text-warn">
                Set DOCK_WEB_URL to the address of port {found.web_port}
              </p>
            )}
            <Check
              checked={found.public}
              disabled={!dock.canEdit || busy}
              onChange={(yes) =>
                void act(() =>
                  send("PUT", of(id, "/server/share"), { public: yes })
                )
              }
            >
              Anyone with the address can use it
            </Check>
          </>
        )}
        {found.log.length > 0 && (
          <pre
            tabIndex={0}
            aria-label="Log of the server"
            className="max-h-60 overflow-auto rounded-md bg-muted p-2 text-xs wrap-anywhere whitespace-pre-wrap"
          >
            {found.log.slice(-40).join("\n")}
          </pre>
        )}
        {(found.log.length > 0 || found.problem) &&
          found.state !== "starting" &&
          dock.canEdit && (
            <Button
              variant="outline"
              className="justify-self-start"
              onClick={() => {
                // Another look has a new log, and nothing that a person typed is lost.
                dock.begin(id, lookAt(found, command))
              }}
            >
              <WrenchIcon />{" "}
              {found.problem ? "Repair" : "Check it with a coding agent"}
            </Button>
          )}
      </Card>
    </div>
  )
}
