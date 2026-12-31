// What an agent answers from: where it is from, where it is kept, how much is there, and the button that loads it.
import {
  PlayIcon,
  DownloadIcon,
  FilePlusIcon,
  SquareIcon,
  WrenchIcon,
  XIcon,
} from "lucide-react"
import { useCallback, useEffect, useRef, useState } from "react"

import { Card, Problem } from "@/components/form"
import { NeedPages, type NeedPage } from "@/components/need-pages"
import { Button } from "@/components/ui/button"
import { get, messageOf, of, send } from "@/lib/api"
import { inBase64, sizeOf } from "@/lib/attachments"
import { dock } from "@/lib/dock"
import type { Agent } from "@/lib/types"

type Data = {
  stores: string[]
  sources: string[]
  about: string
  load: string | null
  takes_files: boolean
  kept: { name: string; size: number; at: number }[]
  last: { at: number; said: string } | null
  files: { name: string; size: number }[]
  job: {
    state: "loading" | "done" | "failed" | "stopped"
    problem: string
    log: string[]
  } | null
  inside: {
    name: string
    title: string
    answers: boolean
    asleep?: boolean
    has: { name: string; many: number }[]
  }[]
  pages: NeedPage[]
  memory?: {
    namespace: string
    key: string
    value: unknown
    updated: string | null
  }[]
  has_store?: boolean
}

const WRITE =
  "Give this agent `data` in agent.yaml, as the guide says under What it answers from: a small file that loads its data, which also reads the files a person adds. " +
  "Keep where its data comes from now. The agent itself then only reads."

const day = (at: number) =>
  new Date(at * 1000).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  })

export function DataTab({ agent }: { agent: Agent }) {
  const { id, version } = agent
  const [data, setData] = useState<Data | null>(null)
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  const [clearing, setClearing] = useState(false)
  const picker = useRef<HTMLInputElement>(null)
  const load = useCallback(
    () =>
      get<Data>(of(id, "/data")).then(setData, (error) =>
        setProblem(messageOf(error))
      ),
    [id]
  )
  useEffect(() => void load(), [load, version])
  const loading = data?.job?.state === "loading"
  useEffect(() => {
    if (!loading) return
    const timer = setInterval(() => !document.hidden && void load(), 1000)
    return () => clearInterval(timer)
  }, [loading, load])

  const act = async (todo: () => Promise<Data | void>) => {
    setBusy(true)
    setProblem("")
    try {
      const found = await todo()
      if (found) setData(found)
    } catch (error) {
      setProblem(messageOf(error))
    }
    setBusy(false)
  }
  const add = (list: FileList) =>
    act(async () => {
      let found: Data | undefined
      for (const file of list)
        found = await send<Data>("POST", of(id, "/data/files"), {
          name: file.name,
          data: await inBase64(file),
        })
      return found
    })

  /** Its database stops while nobody uses the agent. This looks into it again. */
  const wake = async () => {
    await send("POST", of(id, "/needs"), {})
    let found = await get<Data>(of(id, "/data"))
    for (let tries = 0; tries < 60; tries++) {
      if (found.inside.every((one) => one.answers)) break
      await new Promise((done) => setTimeout(done, 1000))
      found = await get<Data>(of(id, "/data"))
    }
    return found
  }

  if (!data)
    return (
      <div className="p-4 text-sm text-muted-foreground">
        {problem || "Loading…"}
      </div>
    )
  const { job } = data
  const memories = data.memory ?? []
  const otherStores = data.stores.filter((s) => s !== "Memory store")
  const hasKnowledge = Boolean(
    data.about ||
      data.sources.length ||
      otherStores.length ||
      data.inside.length ||
      data.kept.length ||
      data.last ||
      data.load ||
      data.pages.length
  )
  const hasMemory =
    Boolean(data.has_store) ||
    memories.length > 0 ||
    data.stores.includes("Memory store")
  return (
    <div className="h-full overflow-y-auto">
      <div className="grid max-w-4xl gap-4 p-4">
        <Problem>{problem}</Problem>
        {hasKnowledge && (
          <>
            <Card title="What it answers from">
              {data.about && <p className="text-sm">{data.about}</p>}
              <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
                <Row name="From">{data.sources.join(", ")}</Row>
                <Row name="Kept in">{otherStores.join(", ")}</Row>
                {data.inside.map((one) => (
                  <Row key={one.name} name={`In ${one.title}`}>
                    {one.asleep ? (
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={busy}
                        onClick={() => void act(wake)}
                      >
                        <PlayIcon /> {busy ? "Waking up…" : "Wake"}
                      </Button>
                    ) : !one.answers ? (
                      "It does not answer"
                    ) : (
                      one.has
                        .map((kind) => `${kind.many} ${kind.name}`)
                        .join(", ") || "Nothing yet"
                    )}
                  </Row>
                ))}
                {data.kept.map((one) => (
                  <Row key={one.name} name="File">
                    {one.name}, {sizeOf(one.size)}, {day(one.at)}
                  </Row>
                ))}
                <Row name="Loaded">
                  {data.last && `${day(data.last.at)}. ${data.last.said}`}
                </Row>
              </dl>
              <NeedPages id={id} pages={data.pages} />
            </Card>

            {data.load ? (
              <Card title="Load data">
                {data.takes_files && (
                  <>
                    {data.files.map((one) => (
                      <p key={one.name} className="flex items-center gap-2 text-sm">
                        <span className="min-w-0 truncate">{one.name}</span>
                        <span className="text-xs text-muted-foreground">
                          {sizeOf(one.size)}
                        </span>
                        {dock.canEdit && (
                          <Button
                            variant="ghost"
                            size="icon"
                            className="ml-auto size-7"
                            title="Remove"
                            aria-label={`Remove ${one.name}`}
                            disabled={busy || loading}
                            onClick={() =>
                              void act(() =>
                                send<Data>("DELETE", of(id, "/data/files"), {
                                  name: one.name,
                                })
                              )
                            }
                          >
                            <XIcon />
                          </Button>
                        )}
                      </p>
                    ))}
                    <input
                      ref={picker}
                      type="file"
                      multiple
                      hidden
                      aria-label="Files to load"
                      onChange={(e) => {
                        if (e.target.files?.length) void add(e.target.files)
                        e.target.value = ""
                      }}
                    />
                  </>
                )}
                {job?.state === "failed" && <Problem>{job.problem}</Problem>}
                {job && job.log.length > 0 && job.state !== "done" && (
                  <pre className="max-h-48 overflow-auto rounded-md bg-field p-2 font-mono text-xs break-all whitespace-pre-wrap">
                    {job.log.slice(-40).join("\n")}
                  </pre>
                )}
                {dock.canEdit && (
                  <div className="flex flex-wrap items-center gap-2">
                    {loading ? (
                      <Button
                        variant="outline"
                        disabled={busy}
                        onClick={() =>
                          void act(() => send<Data>("DELETE", of(id, "/data"), {}))
                        }
                      >
                        <SquareIcon /> Stop
                      </Button>
                    ) : (
                      <Button
                        disabled={busy}
                        title={data.load}
                        onClick={() =>
                          void act(() => send<Data>("POST", of(id, "/data"), {}))
                        }
                      >
                        <DownloadIcon /> {data.last ? "Load again" : "Load data"}
                      </Button>
                    )}
                    {data.takes_files && (
                      <Button
                        variant="outline"
                        disabled={busy || loading}
                        onClick={() => picker.current?.click()}
                      >
                        <FilePlusIcon /> Add files
                      </Button>
                    )}
                    {loading && (
                      <span role="status" className="text-sm text-muted-foreground">
                        Loading…
                      </span>
                    )}
                  </div>
                )}
              </Card>
            ) : (
              dock.canEdit && (
                <Card title="Load data">
                  <p className="text-sm text-muted-foreground">
                    This agent has no way to load data by a button yet.
                  </p>
                  <Button
                    className="justify-self-start"
                    variant="outline"
                    onClick={() => dock.begin(id, WRITE)}
                  >
                    <WrenchIcon /> Let a coding agent add it
                  </Button>
                </Card>
              )
            )}
          </>
        )}

        {hasMemory && (
          <Card title="Memory">
            {memories.length === 0 ? (
              <p className="text-sm text-muted-foreground">Nothing yet</p>
            ) : (
              <>
                <ul className="divide-y rounded-lg bg-well">
                  {memories.map((item) => (
                    <li
                      key={`${item.namespace}\0${item.key}`}
                      className="grid gap-1 px-3 py-2.5"
                    >
                      <div className="flex items-center gap-2">
                        <span className="min-w-0 flex-1 font-mono text-xs font-medium wrap-anywhere">
                          {item.namespace ? `${item.namespace} / ` : ""}
                          {item.key}
                        </span>
                        {item.updated && (
                          <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                            {item.updated}
                          </span>
                        )}
                        {dock.canEdit && (
                          <Button
                            variant="ghost"
                            size="icon"
                            className="size-7 shrink-0"
                            title="Remove"
                            aria-label={`Remove ${item.key}`}
                            disabled={busy}
                            onClick={() =>
                              void act(() =>
                                send<Data>("DELETE", of(id, "/data/memory"), {
                                  namespace: item.namespace,
                                  key: item.key,
                                })
                              )
                            }
                          >
                            <XIcon />
                          </Button>
                        )}
                      </div>
                      <pre className="max-h-40 overflow-auto rounded bg-field px-2 py-1 font-mono text-xs break-all whitespace-pre-wrap">
                        {typeof item.value === "string"
                          ? item.value
                          : JSON.stringify(item.value, null, 2)}
                      </pre>
                    </li>
                  ))}
                </ul>
                {dock.canEdit &&
                  (clearing ? (
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <span className="min-w-0 flex-1">
                        Delete all {memories.length} saved memories?
                      </span>
                      <Button
                        variant="destructive"
                        size="sm"
                        disabled={busy}
                        onClick={() => {
                          setClearing(false)
                          void act(() =>
                            send<Data>("DELETE", of(id, "/data/memory"), {})
                          )
                        }}
                      >
                        Delete all
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={busy}
                        onClick={() => setClearing(false)}
                      >
                        Keep
                      </Button>
                    </div>
                  ) : (
                    <Button
                      variant="outline"
                      size="sm"
                      className="justify-self-start"
                      disabled={busy}
                      onClick={() => setClearing(true)}
                    >
                      Clear all
                    </Button>
                  ))}
              </>
            )}
          </Card>
        )}
      </div>
    </div>
  )
}

const Row = (props: { name: string; children: React.ReactNode }) =>
  props.children ? (
    <>
      <dt className="text-muted-foreground">{props.name}</dt>
      <dd className="min-w-0 wrap-anywhere">{props.children}</dd>
    </>
  ) : null
