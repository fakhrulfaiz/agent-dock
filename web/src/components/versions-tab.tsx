// The versions of an agent: what changed, and going back.
import { ArrowRightLeftIcon, Undo2Icon } from "lucide-react"
import { useEffect, useState } from "react"

import { Problem, Quiet } from "@/components/form"
import { NewerCode, type Origin } from "@/components/newer-code"
import { Diff } from "@/components/steps"
import { Button } from "@/components/ui/button"
import { get, messageOf, of, send } from "@/lib/api"
import { changeOf } from "@/lib/diff"
import { dock } from "@/lib/dock"
import type { FileChange } from "@/lib/edits"
import { clock } from "@/lib/format"
import { go, linkTo } from "@/lib/route"
import type { Agent } from "@/lib/types"
import { cn } from "@/lib/utils"

type Version = {
  number: number
  made: number
  why: string
  files: string[]
  current: boolean
}

export function VersionsTab(props: { agent: Agent; chosen: string }) {
  const { agent, chosen } = props
  const { id } = agent
  const [versions, setVersions] = useState<Version[] | null>(null)
  const [origin, setOrigin] = useState<Origin | null>(null)
  const [problem, setProblem] = useState("")
  useEffect(() => {
    let current = true
    get<{ versions: Version[]; origin: Origin | null }>(
      of(id, "/versions")
    ).then(
      (found) => {
        if (!current) return
        setVersions(found.versions)
        setOrigin(found.origin)
      },
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [id, agent.version])
  if (!versions) return <Quiet>{problem || "Loading…"}</Quiet>
  if (!versions.length && !origin)
    return (
      <Quiet>
        No versions yet. The first one is kept with the next message or change.
      </Quiet>
    )
  return (
    <div className="h-full overflow-y-auto">
      <div className="grid max-w-4xl gap-4 p-4">
        <p className="max-w-prose text-sm text-muted-foreground">
          The code of {agent.name} after each change. Each run says which
          version it used.
        </p>
        {origin && <NewerCode key={id} agent={agent} origin={origin} />}
        <ol className="overflow-hidden rounded-xl border bg-board empty:hidden">
          {versions.map((v) => {
            const open = String(v.number) === chosen
            return (
              <li key={v.number} className="border-b last:border-b-0">
                <a
                  href={
                    v.current
                      ? undefined
                      : linkTo(id, "versions", open ? "" : String(v.number))
                  }
                  aria-expanded={v.current ? undefined : open}
                  className={cn(
                    "flex min-h-11 flex-wrap items-center gap-x-3 gap-y-0.5 px-4 py-2 text-sm",
                    !v.current && "hover:bg-accent"
                  )}
                >
                  <span className="font-medium tabular-nums">
                    Version {v.number}
                  </span>
                  <span>{v.why}</span>
                  <span className="min-w-0 truncate font-mono text-xs text-muted-foreground">
                    {v.number > 1 && v.files.join(", ")}
                  </span>
                  <span className="ml-auto text-xs text-muted-foreground tabular-nums">
                    {v.current ? "Used now" : clock(v.made)}
                  </span>
                </a>
                {open && !v.current && (
                  <Back key={agent.version} agent={agent} number={v.number} />
                )}
              </li>
            )
          })}
        </ol>
      </div>
    </div>
  )
}

/** What going back would change, and the button that does it. */
function Back({ agent, number }: { agent: Agent; number: number }) {
  const { id } = agent
  const [found, setFound] = useState<{
    now: number
    changes: FileChange[]
  } | null>(null)
  const [problem, setProblem] = useState("")
  useEffect(() => {
    let current = true
    get<{ now: number; changes: FileChange[] }>(
      of(id, `/versions/${number}`)
    ).then(
      (one) => current && setFound(one),
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [id, number])
  const unsaved = dock.unsaved(id)
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-3 px-4 pt-3 pb-4">
      {found && (
        <p className="text-sm text-muted-foreground">
          {found.changes.length
            ? `Going back to version ${number} changes this:`
            : "The agent is like this version now."}
        </p>
      )}
      {found?.changes.map((c) => (
        <div key={c.path} className="grid gap-1">
          {c.after === null && (
            <p className="text-xs text-warn">This file is removed</p>
          )}
          <Diff
            change={changeOf(
              c.path,
              c.before,
              c.after ?? "",
              c.version === null
            )}
          />
        </div>
      ))}
      <Problem>{problem}</Problem>
      {unsaved && (
        <p className="text-sm text-warn">
          Code has text that is not saved. Save it there first.
        </p>
      )}
      {dock.canEdit && found && found.changes.length > 0 && (
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            disabled={unsaved}
            onClick={async () => {
              try {
                await send("POST", of(id, `/versions/${number}/back`), {
                  now: found.now,
                })
                dock.dropFiles(
                  id,
                  found.changes.map((c) => c.path)
                )
                go(linkTo(id, "versions"))
                await dock.refresh()
              } catch (error) {
                setProblem(messageOf(error))
              }
            }}
          >
            <Undo2Icon /> Go back to version {number}
          </Button>
          <Button
            variant="outline"
            onClick={() => go(linkTo(id, "tests", String(number)))}
          >
            <ArrowRightLeftIcon /> Compare with tests
          </Button>
        </div>
      )}
    </div>
  )
}
