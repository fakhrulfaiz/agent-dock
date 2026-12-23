// Newer code of an agent that came from a Git address: looked for when a person asks, and taken file by file.
import { DownloadIcon, LoaderCircleIcon } from "lucide-react"
import { useState } from "react"

import { Check, Problem } from "@/components/form"
import { Diff } from "@/components/steps"
import { Button } from "@/components/ui/button"
import { messageOf, of, send } from "@/lib/api"
import { changeOf } from "@/lib/diff"
import { dock } from "@/lib/dock"
import type { FileChange } from "@/lib/edits"
import type { Agent } from "@/lib/types"

export type Origin = {
  address: string
  commit: string
  folder: string
  ref: string
}
type Found = {
  commit: string
  newer: boolean
  changes: (FileChange & { yours: "same" | "merged" | "changed" })[]
  others: string[]
}
const NOTES = {
  same: "",
  merged: "You changed this file too. Both changes fit together.",
  changed:
    "You changed the same lines. Taking this file replaces your change, so it is not chosen.",
}

export function NewerCode({ agent, origin }: { agent: Agent; origin: Origin }) {
  const { id } = agent
  const [found, setFound] = useState<Found | null>(null)
  const [chosen, setChosen] = useState<string[]>([])
  const [busy, setBusy] = useState<"" | "look" | "take">("")
  const [problem, setProblem] = useState("")
  const [done, setDone] = useState("")
  const unsaved = dock.unsaved(id)
  const during = async (what: "look" | "take", work: () => Promise<void>) => {
    setBusy(what)
    setProblem("")
    setDone("")
    try {
      await work()
    } catch (error) {
      setProblem(messageOf(error))
    }
    setBusy("")
  }
  const look = () =>
    during("look", async () => {
      setFound(null)
      const one = await send<Found>("POST", of(id, "/newer"), {})
      setFound(one)
      setChosen(
        one.changes.filter((c) => c.yours !== "changed").map((c) => c.path)
      )
      if (!one.newer) setDone("This is the newest commit.")
    })
  const take = () =>
    during("take", async () => {
      if (!found) return
      const shown = found.changes
        .filter((c) => chosen.includes(c.path))
        .map((c) => [c.path, [c.version, c.becomes]])
      await send("POST", of(id, "/newer/take"), {
        commit: found.commit,
        shown: Object.fromEntries(shown),
      })
      dock.dropFiles(id, [...chosen, "agent.yaml"])
      setFound(null)
      setDone(`The agent has the code of commit ${found.commit.slice(0, 12)}.`)
      await dock.refresh()
    })
  return (
    <section
      aria-label="Where it came from"
      className="grid grid-cols-[minmax(0,1fr)] gap-3 rounded-xl border bg-board p-4"
    >
      <div className="flex flex-wrap items-center gap-3">
        <p className="min-w-0 flex-1 basis-64 text-sm wrap-anywhere">
          From {origin.address.replace(/^https:\/\/|\/?\.git$/g, "")}
          {origin.folder && `, folder ${origin.folder}`}
          <span className="block text-xs text-muted-foreground">
            Commit {origin.commit.slice(0, 12)}
            {origin.ref && `, of ${origin.ref.slice(0, 40)}`}
          </span>
        </p>
        {dock.canEdit && (
          <Button variant="outline" disabled={!!busy} onClick={look}>
            {busy === "look" && (
              <LoaderCircleIcon className="animate-spin motion-reduce:animate-none" />
            )}
            {busy === "look" ? "Looking…" : "Look for newer code"}
          </Button>
        )}
      </div>
      {done && (
        <p role="status" className="text-sm">
          {done}
        </p>
      )}
      <Problem>{problem}</Problem>
      {found?.newer && (
        <>
          <p className="text-sm text-muted-foreground">
            {found.changes.length
              ? `Commit ${found.commit.slice(0, 12)} changes these files. Choose which ones to take. Nothing is installed or run before you do.`
              : `Commit ${found.commit.slice(0, 12)} is newer, but changes nothing that this agent uses.`}
          </p>
          {found.changes.map((c) => (
            <div key={c.path} className="grid gap-1.5">
              <Check
                checked={chosen.includes(c.path)}
                onChange={(on) =>
                  setChosen((now) =>
                    on ? [...now, c.path] : now.filter((p) => p !== c.path)
                  )
                }
              >
                <span className="font-mono text-xs wrap-anywhere">
                  {c.path}
                </span>
              </Check>
              {(NOTES[c.yours] || c.after === null) && (
                <p className="text-xs text-warn">
                  {[c.after === null && "This file is removed.", NOTES[c.yours]]
                    .filter(Boolean)
                    .join(" ")}
                </p>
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
          {found.others.length > 0 && (
            <p className="text-sm text-warn">
              These also changed, but are not text, so they stay as they are:{" "}
              {found.others.join(", ")}
            </p>
          )}
          {unsaved && (
            <p className="text-sm text-warn">
              Code has text that is not saved. Save it there first.
            </p>
          )}
          <Button
            className="justify-self-start"
            disabled={
              !!busy || unsaved || (found.changes.length > 0 && !chosen.length)
            }
            onClick={take}
          >
            <DownloadIcon />{" "}
            {found.changes.length
              ? `Take ${chosen.length} ${chosen.length === 1 ? "file" : "files"}`
              : "Go on from this commit"}
          </Button>
        </>
      )}
    </section>
  )
}
